"""Owner-scoped application tracking and consent-based email review."""

from datetime import datetime, timezone
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from .limits import limit
from .recruitment_email import PLATFORM_DOMAINS, extract_email, normalized, stable_reference
from .storage import Store, get_store

router = APIRouter()
OwnerStore = Annotated[Store, Depends(get_store)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
Status = Literal[
    "saved", "applied", "pending_response", "under_review", "shortlisted",
    "assessment_scheduled", "interview_scheduled", "interview_completed",
    "offer_received", "rejected", "withdrawn",
]
STATUS_ORDER = {status: position for position, status in enumerate(Status.__args__)}
TERMINAL = {"offer_received", "rejected", "withdrawn"}
KNOWN_PLATFORMS = {normalized(name) for name in PLATFORM_DOMAINS.values()}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def instant(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not date.tzinfo:
        raise ValueError("Provide a time zone or an explicit UTC offset.")
    return date.astimezone(timezone.utc).isoformat()


def key(owner: str, *parts: str) -> str:
    return str(uuid5(NAMESPACE_URL, "https://folio.local/" + owner + "\n" + "\n".join(parts)))


def owned(store: Store, kind: str, item_id: str) -> dict:
    item = store.get(kind, item_id)
    if item is None:
        raise HTTPException(404, "This item is unavailable.")
    return item


def create_once(store: Store, kind: str, data: dict, item_id: str) -> tuple[dict, bool]:
    try:
        return store.create(kind, data, item_id), True
    except ValueError:
        item = store.get(kind, item_id)
        if item is None:
            raise
        return item, False


def status_label(value: str) -> str:
    return value.replace("_", " ").capitalize()


class WorkspaceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ApplicationPatch(WorkspaceInput):
    company: Name | None = None
    title: Name | None = None
    source: str | None = Field(default=None, max_length=100)
    url: str | None = Field(default=None, max_length=2000)
    status: Status | None = None
    reference: str | None = Field(default=None, max_length=150)
    notes: str | None = Field(default=None, max_length=12000)
    interview_at: str | None = None
    deadline_at: str | None = None
    reminder_at: str | None = None
    resume_id: str | None = Field(default=None, max_length=100)
    resume_version_id: str | None = Field(default=None, max_length=100)
    analysis_id: str | None = Field(default=None, max_length=100)
    status_locked: bool | None = None

    @field_validator("interview_at", "deadline_at", "reminder_at")
    @classmethod
    def normalized_date(cls, value):
        return instant(value)

    @field_validator("url")
    @classmethod
    def web_url(cls, value):
        if value:
            parsed = urlsplit(value)
            if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("Use an absolute web address without embedded credentials.")
        return value or None


class ApplicationCreate(ApplicationPatch):
    company: Name
    title: Name
    source: str | None = Field(default="Manual", max_length=100)
    status: Status = "saved"


class EmailImport(WorkspaceInput):
    content: str = Field(min_length=12, max_length=150000)
    consent: Literal[True]
    timezone: str | None = Field(default=None, max_length=80)


class EmailResolution(WorkspaceInput):
    action: Literal["attach", "create", "dismiss"]
    application_id: str | None = Field(default=None, max_length=100)
    status: Status | None = None
    apply_status: bool = False
    company: Name | None = None
    title: Name | None = None


class NotificationPatch(WorkspaceInput):
    read: bool


def _score_links(store: Store, data: dict) -> dict:
    resume_id = data.get("resume_id") or None
    version_id = data.get("resume_version_id") or None
    analysis_id = data.get("analysis_id") or None
    version = owned(store, "versions", version_id) if version_id else None
    if version:
        if resume_id and version["resume_id"] != resume_id:
            raise HTTPException(422, "The version belongs to a different resume.")
        resume_id = version["resume_id"]
        analysis_id = analysis_id or version.get("analysis_id")
        if analysis_id and version.get("analysis_id") and analysis_id != version["analysis_id"]:
            raise HTTPException(422, "Choose the analysis used by this resume version.")
    analysis = owned(store, "analyses", analysis_id) if analysis_id else None
    if analysis:
        if resume_id and analysis["resume_id"] != resume_id:
            raise HTTPException(422, "The analysis belongs to a different resume.")
        resume_id = analysis["resume_id"]
    if resume_id:
        owned(store, "resumes", resume_id)
    return {
        **data,
        "resume_id": resume_id,
        "resume_version_id": version_id,
        "analysis_id": analysis_id,
        "original_score": (analysis.get("report") or {}).get("score") if analysis else (version or {}).get("original_score"),
        "optimized_score": ((version or {}).get("analysis") or {}).get("score"),
    }


def _fingerprint(data: dict) -> str:
    return "/".join((normalized(data["company"]), normalized(data["title"]), stable_reference(data.get("reference"))))


def _duplicates(store: Store, data: dict, exclude: str | None = None) -> bool:
    company = normalized(data["company"])
    title = normalized(data["title"])
    reference = stable_reference(data.get("reference"))
    return any(
        app["id"] != exclude and normalized(app["company"]) == company and normalized(app["title"]) == title
        and (not reference or not app.get("reference") or stable_reference(app["reference"]) == reference)
        for app in store.list("applications")
    )


def _mutable(item: dict) -> dict:
    return {name: value for name, value in item.items() if name not in {"id", "created_at", "updated_at", "user_id"}}


def _record_timeline(store: Store, app: dict, previous: str | None, source: str, event: dict | None = None):
    event_id = event["id"] if event else None
    record_id = key(store.user_id, "timeline", app["id"], event_id or app["updated_at"])
    return create_once(store, "timeline", {
        "application_id": app["id"],
        "previous_status": previous,
        "status": app["status"],
        "source": source,
        "email_event_id": event_id,
        "source_message_reference": event.get("source_message_reference") if event else None,
        "evidence": event.get("evidence", []) if event else [],
        "occurred_at": (event or {}).get("received_at") or app["updated_at"],
    }, record_id)


def _new_application(store: Store, data: dict, source: str = "manual", email_event: dict | None = None) -> dict:
    data = _score_links(store, {**data, "source": data.get("source") or "Manual"})
    if _duplicates(store, data):
        raise HTTPException(409, "An application with this company, role and reference already exists.")
    status_occurred_at = email_event.get("received_at") if email_event else None
    record, created = create_once(store, "applications", {
        **data, "status_source": source, "status_occurred_at": status_occurred_at or now(),
        "status_locked": bool(data.get("status_locked")),
    }, key(store.user_id, "application", _fingerprint(data)))
    if not created:
        raise HTTPException(409, "An application with this company, role and reference already exists.")
    _record_timeline(store, record, None, source, email_event)
    return record


@router.get("/applications")
def list_applications(store: OwnerStore, q: str = "", status: Status | None = None, source: str = ""):
    query = normalized(q)
    return [
        row for row in store.list("applications")
        if (not status or status == row["status"])
        and (not source or normalized(source) == normalized(row.get("source")))
        and (not query or query in normalized(" ".join(row.get(field) or "" for field in ("company", "title", "reference", "notes"))))
    ]


@router.post("/applications", status_code=201)
def create_application(payload: ApplicationCreate, store: OwnerStore):
    return _new_application(store, payload.model_dump())


@router.patch("/applications/{application_id}")
def patch_application(application_id: str, payload: ApplicationPatch, store: OwnerStore):
    app = owned(store, "applications", application_id)
    changes = payload.model_dump(exclude_unset=True)
    for field in ("company", "title", "status", "status_locked"):
        if field in changes and changes[field] is None:
            raise HTTPException(422, f"{field} requires a value.")
    data = {**_mutable(app), **changes}
    if changes.keys() & {"resume_id", "resume_version_id", "analysis_id"}:
        if "resume_id" in changes and changes["resume_id"] != app.get("resume_id"):
            data["resume_version_id"] = changes.get("resume_version_id")
            data["analysis_id"] = changes.get("analysis_id")
        if "resume_version_id" in changes and "analysis_id" not in changes:
            data["analysis_id"] = None
        data = _score_links(store, data)
    data["source"] = data.get("source") or "Manual"
    if _fingerprint(data) != _fingerprint(app) and _duplicates(store, data, application_id):
        raise HTTPException(409, "An application with this company, role and reference already exists.")
    status_changed = "status" in changes and app["status"] != changes["status"]
    if status_changed:
        data.update(status_source="manual", status_occurred_at=now(), status_locked=changes.get("status_locked", True))
    try:
        updated = store.update("applications", application_id, data, expected_updated_at=app["updated_at"])
    except ValueError as exc:
        raise HTTPException(409, "The application changed. Reload it and try again.") from exc
    if status_changed:
        _record_timeline(store, updated, app["status"], "manual")
    return updated


@router.delete("/applications/{application_id}", status_code=204)
def delete_application(application_id: str, store: OwnerStore):
    owned(store, "applications", application_id)
    for kind in ("timeline", "notifications"):
        for record in store.list(kind):
            if record.get("application_id") == application_id:
                store.delete(kind, record["id"])
    for event in store.list("email_events"):
        if event.get("application_id") == application_id:
            store.update("email_events", event["id"], {
                **_mutable(event), "application_id": None, "review_state": "dismissed", "reason": "The linked application was deleted.",
            })
    store.delete("applications", application_id)
    return Response(status_code=204)


@router.get("/applications/{application_id}/timeline")
def application_timeline(application_id: str, store: OwnerStore):
    owned(store, "applications", application_id)
    return sorted(
        (row for row in store.list("timeline") if row["application_id"] == application_id),
        key=lambda row: row["occurred_at"], reverse=True,
    )


def _matches(app: dict, event: dict) -> int:
    reference = stable_reference(event.get("reference"))
    company = bool(event.get("company") and normalized(event["company"]) == normalized(app["company"]))
    title = bool(event.get("title") and normalized(event["title"]) == normalized(app["title"]))
    if (event.get("company") and not company) or (event.get("title") and not title):
        return 0
    platform = normalized(event.get("platform"))
    application_source = normalized(app.get("source"))
    if platform and application_source in KNOWN_PLATFORMS and platform != application_source:
        return 0
    stored_reference = stable_reference(app.get("reference"))
    if reference and stored_reference and reference != stored_reference:
        return 0
    if reference and reference == stored_reference and (company or title):
        return 3
    if company and title:
        return 2
    return 1 if company or title or (reference and reference == stored_reference) else 0


def _auto_review(app: dict, event: dict) -> str | None:
    old, new = app["status"], event.get("status")
    if not new:
        return "The message contains more than one possible status."
    for field, label in (("interview_at", "interview time"), ("deadline_at", "deadline")):
        if event.get(field) and app.get(field) and event[field] != app[field]:
            return f"The message proposes a different {label}."
    if new == old:
        return None
    if app.get("status_locked"):
        return "The current status was locked by you."
    if not event.get("received_at"):
        return "The original message time is unknown."
    prior = app.get("status_occurred_at")
    if prior and event["received_at"] < prior and old != "saved":
        return "This message is older than the current application status."
    if old in TERMINAL or new == "withdrawn" or STATUS_ORDER[new] < STATUS_ORDER[old]:
        return "The proposed status conflicts with the current application status."
    return None


def _public_event(event: dict) -> dict:
    return {name: value for name, value in event.items() if name not in {"content_digest", "message_key", "resolution"}}


def _claim_email(store: Store, event: dict, application_id: str, apply_status: bool, status: str | None = None) -> dict:
    selected_status = (status or event.get("status")) if apply_status else None
    if apply_status and selected_status not in event["possible_statuses"]:
        raise HTTPException(422, "Select a status supported by the email evidence.")
    resolution = {"application_id": application_id, "status": selected_status}
    existing = event.get("resolution")
    if existing == resolution:
        return event
    if existing is not None:
        raise HTTPException(409, "Another update was selected for this email. Reload its review.")
    # Reserve the application and status before writing any application-side effects.
    try:
        return store.update("email_events", event["id"], {
            **_mutable(event), "resolution": resolution,
        }, expected_updated_at=event["updated_at"])
    except ValueError as exc:
        raise HTTPException(409, "The message changed. Reload its review.") from exc


def _attach_event(store: Store, app: dict, event: dict, explicit: bool = False) -> dict:
    new_status = event["resolution"]["status"]
    apply_status = new_status is not None
    data = _mutable(app)
    if data.get("last_email_event_id") != event["id"]:
        if apply_status:
            data.update(status=new_status, status_source=event["source"], status_occurred_at=now() if explicit else event.get("received_at") or data.get("status_occurred_at"))
        for field in ("interview_at", "deadline_at", "reference"):
            if event.get(field) and (not data.get(field) or (explicit and apply_status and field != "reference")):
                data[field] = event[field]
        data["last_email_event_id"] = event["id"]
        data["last_email_previous_status"] = app["status"]
        try:
            after = store.update("applications", app["id"], data, expected_updated_at=app["updated_at"])
        except ValueError as exc:
            raise HTTPException(409, "The application changed. Review this message again.") from exc
    else:
        after = app
    _record_timeline(store, after, after.get("last_email_previous_status", app["status"]), event["source"], event)
    if apply_status and new_status != after.get("last_email_previous_status"):
        create_once(store, "notifications", {
            "application_id": app["id"], "title": status_label(new_status),
            "message": f"{app['title']} at {app['company']} · {event['source']} update", "read": False,
        }, key(store.user_id, "notification", event["id"]))
    try:
        return store.update("email_events", event["id"], {
            **_mutable(event), "application_id": app["id"], "review_state": "applied", "reason": None,
        }, expected_updated_at=event["updated_at"])
    except ValueError as exc:
        raise HTTPException(409, "The message changed. Reload its review.") from exc


def ingest_email(store: Store, content: str, source: str, tz_name: str | None = None, provider_id: str | None = None, received_at: str | None = None):
    event = extract_email(content, source, tz_name, provider_id, received_at)
    if not event:
        return None, False
    duplicate = next((item for item in store.list("email_events") if item["content_digest"] == event["content_digest"]), None)
    if duplicate:
        return _public_event(duplicate), False
    matches = [(score, app) for app in store.list("applications") if (score := _matches(app, event))]
    best = max((score for score, _ in matches), default=0)
    strongest = [app for score, app in matches if score == best]
    app = strongest[0] if best >= 2 and len(strongest) == 1 else None
    reason = _auto_review(app, event) if app else "Choose the matching application or create one."
    record, created = create_once(store, "email_events", {
        **event,
        "review_state": "pending", "reason": reason or "Confirm the message update.",
        "application_id": None, "candidates": [app["id"] for _, app in matches],
    }, key(store.user_id, "email", event["message_key"]))
    if created and app and reason is None:
        try:
            record = _claim_email(store, record, app["id"], apply_status=app["status"] != event["status"])
            record = _attach_event(store, app, record)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
    return _public_event(record), created


@router.get("/email-events")
def list_email_events(store: OwnerStore):
    return [_public_event(row) for row in store.list("email_events")]


@router.post("/email-events")
def import_email(payload: EmailImport, store: OwnerStore):
    limit(store.user_id, "manual_email_import", 30, 60)
    email_event, _ = ingest_email(store, payload.content, "manual", payload.timezone)
    if not email_event:
        raise HTTPException(422, "Folio could not find an explicit application update in that message.")
    return email_event


@router.post("/email-events/{event_id}/resolve")
def resolve_email(event_id: str, payload: EmailResolution, store: OwnerStore):
    event = owned(store, "email_events", event_id)
    if event["review_state"] != "pending":
        return _public_event(event)
    if payload.action == "dismiss":
        if event.get("resolution"):
            raise HTTPException(409, "An application update is already selected for this message.")
        try:
            return _public_event(store.update("email_events", event_id, {
                **_mutable(event), "review_state": "dismissed", "reason": "Dismissed by you.",
            }, expected_updated_at=event["updated_at"]))
        except ValueError as exc:
            raise HTTPException(409, "The message changed. Reload its review.") from exc
    if payload.action == "create":
        company, title = payload.company or event.get("company"), payload.title or event.get("title")
        if not company or not title:
            raise HTTPException(422, "Provide the company and job title before creating an application.")
        chosen_status = payload.status or event.get("status")
        if payload.apply_status and chosen_status not in event["possible_statuses"]:
            raise HTTPException(422, "Choose a status supported by the message.")
        data = ApplicationCreate(company=company, title=title, source=event.get("platform") or "Email").model_dump()
        data["reference"] = event.get("reference") or None
        application_id = key(store.user_id, "application", _fingerprint(data))
        app = store.get("applications", application_id)
        if (app and app.get("created_from_email_id") != event_id) or (not app and _duplicates(store, data)):
            raise HTTPException(409, "This application already exists. Attach the message to it instead.")
        event = _claim_email(store, event, application_id, payload.apply_status, payload.status)
        if not app:
            app = _new_application(store, {**data, "created_from_email_id": event_id})
    else:
        if not payload.application_id:
            raise HTTPException(422, "Choose the application to attach.")
        app = owned(store, "applications", payload.application_id)
        event = _claim_email(store, event, app["id"], payload.apply_status, payload.status)
    return _public_event(_attach_event(store, app, event, explicit=True))


@router.get("/calendar")
def list_calendar(store: OwnerStore):
    events = list(store.list("calendar_events"))
    for app in store.list("applications"):
        for field, label in (("interview_at", "Interview"), ("deadline_at", "Deadline"), ("reminder_at", "Follow-up")):
            if app.get(field):
                events.append({
                    "id": key(store.user_id, "calendar", app["id"], field),
                    "title": f"{label} · {app['title']} at {app['company']}",
                    "start": app[field], "end": None, "source": app["status_source"],
                    "application_id": app["id"], "status": app["status"],
                })
    return sorted(events, key=lambda event: event["start"])


@router.get("/notifications")
def list_notifications(store: OwnerStore):
    current = now()
    for app in store.list("applications"):
        for field, title in (("reminder_at", "Follow-up reminder"), ("deadline_at", "Application deadline")):
            due = app.get(field)
            if due and due <= current and app["status"] not in TERMINAL:
                create_once(store, "notifications", {
                    "application_id": app["id"], "title": title,
                    "message": f"{app['title']} at {app['company']}", "read": False,
                }, key(store.user_id, "notification", app["id"], field, due))
    return store.list("notifications")


@router.patch("/notifications/{notification_id}")
def patch_notification(notification_id: str, payload: NotificationPatch, store: OwnerStore):
    notification = owned(store, "notifications", notification_id)
    try:
        return store.update("notifications", notification_id, {
            **_mutable(notification), "read": payload.read,
        }, expected_updated_at=notification["updated_at"])
    except ValueError as exc:
        raise HTTPException(409, "The notification changed. Reload and try again.") from exc
