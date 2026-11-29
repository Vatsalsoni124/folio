import json
import logging
import os
import re
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import uuid4

import httpx
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, StringConstraints, field_validator

from .engine import analyze, export_resume, parse_text, revise, role_suggestions
from .jobs import import_job, recommended_openings, safe_url
from .limits import limit
from .parser import parse_document
from .storage import PUBLIC_KINDS, Store, get_store

load_dotenv(Path(__file__).resolve().parents[2] / ".env")
logger = logging.getLogger("folio")
app = FastAPI(title="Folio API", version="1.0", docs_url=None, redoc_url=None, openapi_url=None)
router = APIRouter()
PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
FORMATS = {"pdf": PDF, "docx": DOCX}
MAX_UPLOAD = 8 * 1024 * 1024
MAX_REQUEST = MAX_UPLOAD + 128_000
Format = Literal["pdf", "docx"]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
ProfileTerm = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]


class DraftInput(BaseModel):
    title: Title
    text: str = Field(min_length=15, max_length=100_000)


class AnalysisInput(BaseModel):
    resume_id: str = Field(min_length=1, max_length=128)
    title: str = Field(default="", max_length=180)
    job_description: str = Field(default="", max_length=35_000)
    weights: dict[str, float] | None = None

    @field_validator("weights")
    @classmethod
    def validate_weights(cls, value):
        if value is not None and (not value or len(value) > 6 or
                                  not all(0 <= weight <= 100 for weight in value.values()) or
                                  not any(value.values())):
            raise ValueError("Provide positive scoring weights up to 100.")
        return value


class RevisionInput(BaseModel):
    analysis_id: str
    mode: Literal["light", "tailored", "reposition", "custom"]
    sections: list[str] = Field(default_factory=list, max_length=12)


class VersionInput(DraftInput):
    analysis_id: str | None = None
    format: Format = "docx"


class JobInput(BaseModel):
    title: Title
    company: Title
    description: str = Field(min_length=10, max_length=35_000)
    url: str = Field(default="", max_length=2048)
    source: str = Field(default="Manual", max_length=80)

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        return safe_url(value)


class JobUrl(BaseModel):
    url: str = Field(min_length=10, max_length=2048)


class ProfileInput(BaseModel):
    name: str = Field(default="", max_length=180)
    headline: str = Field(default="", max_length=180)
    location: str = Field(default="", max_length=180)
    target_roles: list[ProfileTerm] = Field(default_factory=list, max_length=40)
    skills: list[ProfileTerm] = Field(default_factory=list, max_length=100)
    locations: list[ProfileTerm] = Field(default_factory=list, max_length=40)
    work_mode: Literal["", "remote", "hybrid", "onsite"] = ""
    links: list[Annotated[str, StringConstraints(max_length=2048)]] = Field(default_factory=list, max_length=30)
    notes: str = Field(default="", max_length=12_000)
    reviewed_at: str | None = Field(default=None, max_length=40)


@app.middleware("http")
async def privacy_headers(request: Request, call_next):
    size = request.headers.get("content-length")
    if size and (not size.isdecimal() or int(size) > MAX_REQUEST):
        return JSONResponse({"detail": "The request is too large."}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    request_id = str(uuid4())
    response.headers["X-Request-ID"] = request_id
    if response.status_code >= 500:
        route = request.scope.get("route")
        logger.warning(json.dumps({"event": "api_request_failed", "route": getattr(route, "path", None),
                                   "status": response.status_code, "request_id": request_id}))
    return response


class RequestBodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        received = 0
        oversized = False

        async def bounded_receive():
            nonlocal received, oversized
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_REQUEST:
                    oversized = True
                    raise HTTPException(413, "The request is too large.")
            return message

        async def bounded_send(message):
            if oversized:
                if message["type"] == "http.response.start":
                    response = JSONResponse({"detail": "The request is too large."}, status_code=413)
                    await response(scope, receive, send)
                return
            await send(message)

        await self.app(scope, bounded_receive, bounded_send)


app.add_middleware(RequestBodyLimit)


@app.exception_handler(ValueError)
async def value_error(_request: Request, _error: ValueError):
    return JSONResponse({"detail": "The requested operation could not be completed."}, status_code=422)


def owned(store: Store, kind: str, id: str) -> dict:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", id):
        raise HTTPException(404, "This record could not be found.")
    record = store.get(kind, id)
    if record is None:
        raise HTTPException(404, "This record could not be found.")
    return record


def checked(function, *args):
    try:
        return function(*args)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def attachment(data: bytes, title: str, kind: Format) -> Response:
    filename = title[:120].rsplit(".", 1)[0] if title.lower().endswith((".pdf", ".docx")) else title[:120]
    return Response(data, media_type=FORMATS[kind], headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename + '.' + kind, safe='')}",
    })


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/resumes")
def resumes(store: Store = Depends(get_store)):
    return store.list("resumes")


@router.post("/resumes", status_code=201)
def upload(file: UploadFile = File(...), store: Store = Depends(get_store)):
    limit(store.user_id, "upload", 5)
    if len(store.list("resumes")) >= 100:
        raise HTTPException(429, "Your resume library is full. Remove a resume before uploading another.")
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    kind = filename.rsplit(".", 1)[-1].lower()
    if kind not in FORMATS or len(filename) > 240 or any(ord(c) < 32 for c in filename):
        raise HTTPException(422, "Choose a PDF or DOCX resume.")
    data = file.file.read(MAX_UPLOAD + 1)
    return save_original(store, filename, kind, data)


def save_original(store: Store, filename: str, kind: str, data: bytes) -> dict:
    parsed = checked(parse_document, data, f"resume.{kind}")
    id = str(uuid4())
    file_key = f"{id}.{kind}"
    store.save_file(file_key, data, FORMATS[kind])
    try:
        return store.create("resumes", {"filename": filename, "file_key": file_key, "parsed": parsed}, id)
    except Exception:
        store.delete_files([file_key])
        raise


@router.post("/resumes/build", status_code=201)
def build_resume(body: DraftInput, store: Store = Depends(get_store)):
    limit(store.user_id, "upload", 5)
    if len(store.list("resumes")) >= 100:
        raise HTTPException(429, "Your resume library is full.")
    material = checked(export_resume, body.text, "docx")
    return save_original(store, body.title, "docx", material)


@router.get("/resumes/{id}")
def resume(id: str, store: Store = Depends(get_store)):
    return owned(store, "resumes", id)


@router.get("/resumes/{id}/preview")
def preview_original(id: str, store: Store = Depends(get_store)):
    limit(store.user_id, "preview", 24)
    original = owned(store, "resumes", id)
    key = original.get("file_key", "")
    if not key.endswith(".pdf"):
        raise HTTPException(422, "Upload a PDF to preview its exact original layout.")
    if store.origin:
        return {"signed_url": store.signed_file(key, download=False)}
    data, _mime = store.read_local_file(key)
    return Response(data, media_type=PDF, headers={"Content-Disposition": "inline; filename=original.pdf"})


@router.get("/resumes/{id}/opportunities")
def resume_opportunities(id: str, openings: bool = False, store: Store = Depends(get_store)):
    limit(store.user_id, "resume_opportunities", 18)
    original = owned(store, "resumes", id)
    roles = role_suggestions(original["parsed"], store.get("profile", "self") or {})
    return {"roles": roles, "openings": recommended_openings(roles) if openings else []}


@router.delete("/resumes/{id}", status_code=204)
def delete_resume(id: str, store: Store = Depends(get_store)):
    original = owned(store, "resumes", id)
    link_fields = ("resume_id", "resume_version_id", "analysis_id", "original_score", "optimized_score")
    for application in store.list("applications"):
        if application.get("resume_id") != id:
            continue
        data = {key: value for key, value in application.items() if key not in {"id", "created_at", "updated_at"}}
        data.update(dict.fromkeys(link_fields))
        try:
            store.update("applications", application["id"], data, expected_updated_at=application["updated_at"])
        except ValueError as exc:
            raise HTTPException(409, "An application changed during this removal. Please try again.") from exc
    revisions = [item for item in store.list("versions") if item.get("resume_id") == id]
    reports = [item for item in store.list("analyses") if item.get("resume_id") == id]
    store.delete_files([item["file_key"] for item in [original, *revisions] if item.get("file_key")])
    for row in revisions:
        store.delete("versions", row["id"])
    for row in reports:
        store.delete("analyses", row["id"])
    store.delete("resumes", id)


@router.get("/resumes/{id}/export")
def download_resume(id: str, format: Format = "docx", store: Store = Depends(get_store)):
    limit(store.user_id, "export", 15)
    original = owned(store, "resumes", id)
    return download_document(store, original.get("file_key", ""), original["parsed"]["text"],
                             original["filename"], format)


def download_document(store: Store, key: str, text: str, title: str, format: Format):
    if key.endswith(f".{format}"):
        if store.origin:
            return {"signed_url": store.signed_file(key)}
        data, _mime = store.read_local_file(key)
    else:
        data = checked(export_resume, text, format)
    return attachment(data, title, format)


@router.get("/analyses")
def analyses(store: Store = Depends(get_store)):
    return store.list("analyses")


@router.post("/analyses", status_code=201)
def analyze_resume(body: AnalysisInput, store: Store = Depends(get_store)):
    limit(store.user_id, "analysis", 15)
    if len(store.list("analyses")) >= 500:
        raise HTTPException(429, "Your workspace has reached the saved analysis limit.")
    original = owned(store, "resumes", body.resume_id)
    report = checked(analyze, original["parsed"], body.job_description, body.weights)
    return store.create("analyses", {**body.model_dump(), "report": report})


@router.get("/analyses/{id}")
def analysis(id: str, store: Store = Depends(get_store)):
    return owned(store, "analyses", id)


@router.post("/resumes/{id}/revise")
def revision(id: str, body: RevisionInput, store: Store = Depends(get_store)):
    limit(store.user_id, "revise", 6)
    original = owned(store, "resumes", id)
    target = owned(store, "analyses", body.analysis_id)
    if target["resume_id"] != id:
        raise HTTPException(422, "Choose an analysis for this resume.")
    if not target["job_description"].strip():
        raise HTTPException(422, "Add a target job description before generating a tailored draft.")
    return checked(revise, original["parsed"], target["job_description"], body.mode, body.sections)


@router.get("/resumes/{id}/versions")
def versions(id: str, store: Store = Depends(get_store)):
    owned(store, "resumes", id)
    return [row for row in store.list("versions") if row["resume_id"] == id]


@router.post("/resumes/{id}/preview")
def preview_resume(id: str, body: DraftInput, store: Store = Depends(get_store)):
    limit(store.user_id, "preview", 24)
    owned(store, "resumes", id)
    output = checked(export_resume, body.text, "pdf")
    return Response(output, media_type=PDF, headers={"Content-Disposition": "inline; filename=folio-draft.pdf"})


def evaluate_version(id: str, body: VersionInput, store: Store) -> tuple[dict, bytes]:
    original = owned(store, "resumes", id)
    target = owned(store, "analyses", body.analysis_id) if body.analysis_id else None
    if target and target["resume_id"] != id:
        raise HTTPException(422, "Choose an analysis for this resume.")
    description = target["job_description"] if target else ""
    weights = target.get("weights") if target else None
    # Evaluate the actual final-format bytes using the same parser as the source upload.
    output = checked(export_resume, body.text, body.format)
    reparsed = checked(parse_document, output, f"revision.{body.format}")
    optimized = checked(analyze, reparsed, description, weights)
    baseline = checked(analyze, original["parsed"], description, weights)
    return {
        "resume_id": id, "text": body.text, "label": body.title.strip(), "format": body.format,
        "analysis_id": body.analysis_id, "analysis": optimized, "original_analysis": baseline,
        "original_score": baseline["score"], "delta": optimized["score"] - baseline["score"],
    }, output


@router.post("/resumes/{id}/compare")
def compare(id: str, body: VersionInput, store: Store = Depends(get_store)):
    limit(store.user_id, "comparison", 12)
    result, _output = evaluate_version(id, body, store)
    return result


@router.post("/resumes/{id}/versions", status_code=201)
def save_version(id: str, body: VersionInput, store: Store = Depends(get_store)):
    limit(store.user_id, "comparison", 12)
    if len(store.list("versions")) >= 500:
        raise HTTPException(429, "Your workspace has reached the saved version limit.")
    result, output = evaluate_version(id, body, store)
    version_id = str(uuid4())
    file_key = f"{version_id}.{body.format}"
    store.save_file(file_key, output, FORMATS[body.format])
    try:
        return store.create("versions", {**result, "file_key": file_key}, version_id)
    except Exception:
        store.delete_files([file_key])
        raise


@router.get("/versions/{id}/export")
def download_version(id: str, format: Format = "docx", store: Store = Depends(get_store)):
    limit(store.user_id, "export", 15)
    version = owned(store, "versions", id)
    return download_document(store, version.get("file_key", ""), version["text"], version["label"], format)


@router.get("/jobs")
def jobs(store: Store = Depends(get_store)):
    return store.list("jobs")


@router.post("/jobs", status_code=201)
def save_job(body: JobInput, store: Store = Depends(get_store)):
    limit(store.user_id, "jobs", 25)
    return store.create("jobs", body.model_dump())


@router.post("/jobs/import")
def job_import(body: JobUrl, store: Store = Depends(get_store)):
    limit(store.user_id, "job_import", 10)
    try:
        return checked(import_job, body.url)
    except httpx.HTTPError as exc:
        raise HTTPException(502, "The posting provider is unavailable. You can paste the description instead.") from exc


@router.get("/jobs/{id}")
def job(id: str, store: Store = Depends(get_store)):
    return owned(store, "jobs", id)


@router.delete("/jobs/{id}", status_code=204)
def delete_job(id: str, store: Store = Depends(get_store)):
    owned(store, "jobs", id)
    store.delete("jobs", id)


@router.get("/profile")
def profile(store: Store = Depends(get_store)):
    return store.get("profile", "self") or {}


@router.put("/profile")
def update_profile(body: ProfileInput, store: Store = Depends(get_store)):
    data = body.model_dump()
    if len(json.dumps(data)) > 40_000:
        raise HTTPException(413, "The career profile is too large.")
    if store.get("profile", "self"):
        return store.update("profile", "self", data)
    try:
        return store.create("profile", data, "self")
    except ValueError:
        return store.update("profile", "self", data)


@router.get("/account/export")
def export_account(store: Store = Depends(get_store)):
    limit(store.user_id, "account_export", 2, 300)
    return {kind: store.list(kind) for kind in PUBLIC_KINDS}


@router.delete("/account", status_code=204)
def delete_account(confirm: str = Query(default=""), store: Store = Depends(get_store)):
    if confirm != "delete":
        raise HTTPException(422, "Confirm permanent deletion to continue.")
    store.purge_account()


app.include_router(router, prefix="/api")

# The career workspace shares this API's owner-scoped store.
from . import integrations, local_auth, workspace  # noqa: E402

app.include_router(workspace.router, prefix="/api")
app.include_router(integrations.router, prefix="/api")
app.include_router(local_auth.router, prefix="/api")
