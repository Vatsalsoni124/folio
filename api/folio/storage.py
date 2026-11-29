"""Owner-scoped persistence with Supabase RLS and a local development store."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)
LOCAL_SESSION_COOKIE = "folio_session"
IMMUTABLE = {"resumes", "versions", "analyses"}
PUBLIC_KINDS = (
    "resumes", "versions", "analyses", "jobs", "profile", "applications",
    "timeline", "email_events", "connections", "calendar_events", "notifications",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def local_db():
    path = Path(os.environ.get("FOLIO_LOCAL_DB", ".folio/workspace.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute(
                """create table if not exists records (
                owner text not null, kind text not null, id text not null, data text not null,
                created_at text not null, updated_at text not null, primary key (owner, kind, id))"""
            )
            db.execute(
                """create table if not exists files (
                owner text not null, key text not null, data blob not null, mime text not null,
                primary key (owner, key))"""
            )
            db.execute(
                """create table if not exists local_accounts (
                id text primary key, email text not null unique, password_hash text not null)"""
            )
            db.execute(
                """create table if not exists local_sessions (
                digest text primary key, owner text not null, expires_at integer not null)"""
            )
            yield db
    finally:
        db.close()


def unpack(row) -> dict:
    body = row["data"]
    result = json.loads(body) if isinstance(body, str) else body.copy()
    result.update(id=row["id"], created_at=row["created_at"], updated_at=row["updated_at"])
    return result


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def legacy_owner(token: str) -> str | None:
    return token_digest(token) if re.fullmatch(r"local\.[0-9a-f]{64}", token) else None


def local_account(request: Request) -> dict | None:
    token = request.cookies.get(LOCAL_SESSION_COOKIE, "")
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        return None
    with local_db() as db:
        account = db.execute(
            """select a.id, a.email from local_sessions s join local_accounts a on a.id=s.owner
               where s.digest=? and s.expires_at>?""",
            (token_digest(token), int(time.time())),
        ).fetchone()
    return dict(account) if account else None


def require_same_site(request: Request) -> None:
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        raise HTTPException(403, "Open Folio directly to continue.")


@dataclass(frozen=True)
class Store:
    user_id: str
    token: str = ""
    origin: str = ""
    key: str = ""

    def headers(self, **extra) -> dict:
        return {"apikey": self.key, "Authorization": f"Bearer {self.token}", **extra}

    def remote(self, method: str, path: str, **kwargs) -> httpx.Response:
        headers = kwargs.pop("headers", {})
        try:
            return httpx.request(method, self.origin + path, headers=self.headers(**headers), timeout=15, **kwargs)
        except httpx.RequestError as exc:
            raise HTTPException(503, "Workspace storage is temporarily unavailable.") from exc

    def filters(self, kind: str, id: str | None = None) -> dict:
        result = {"owner": f"eq.{self.user_id}", "kind": f"eq.{kind}"}
        if id is not None:
            result["id"] = f"eq.{id}"
        return result

    def list(self, kind: str) -> list[dict]:
        if self.origin:
            rows = []
            for offset in range(0, 10000, 250):
                response = self.remote("GET", "/rest/v1/folio_records", params={
                    **self.filters(kind), "order": "created_at.desc,id.asc", "limit": 250, "offset": offset,
                })
                if not response.is_success:
                    raise HTTPException(503, "Could not read workspace records.")
                page = response.json()
                rows.extend(unpack(row) for row in page)
                if len(page) < 250:
                    return rows
            raise HTTPException(413, "This collection exceeds the workspace record limit.")
        with local_db() as db:
            rows = db.execute(
                "select * from records where owner=? and kind=? order by created_at desc,id",
                (self.user_id, kind),
            ).fetchall()
        return [unpack(row) for row in rows]

    def get(self, kind: str, id: str) -> dict | None:
        if self.origin:
            response = self.remote("GET", "/rest/v1/folio_records", params={**self.filters(kind, id), "limit": 1})
            if not response.is_success:
                raise HTTPException(503, "Could not read this workspace record.")
            rows = response.json()
            return unpack(rows[0]) if rows else None
        with local_db() as db:
            row = db.execute(
                "select * from records where owner=? and kind=? and id=?", (self.user_id, kind, id),
            ).fetchone()
        return unpack(row) if row else None

    def create(self, kind: str, data: dict, id: str | None = None) -> dict:
        id = id or str(uuid4())
        now = utc_now()
        row = dict(owner=self.user_id, kind=kind, id=id, data=data, created_at=now, updated_at=now)
        if self.origin:
            response = self.remote("POST", "/rest/v1/folio_records", json=row,
                                   headers={"Prefer": "return=representation"})
            if response.status_code == 409:
                raise ValueError("Record already exists.")
            if not response.is_success:
                raise HTTPException(503, "Could not save this workspace record.")
            return unpack(response.json()[0])
        try:
            with local_db() as db:
                db.execute("insert into records values (?,?,?,?,?,?)",
                           (self.user_id, kind, id, json.dumps(data), now, now))
        except sqlite3.IntegrityError as exc:
            raise ValueError("Record already exists.") from exc
        return unpack(row)

    def update(self, kind: str, id: str, data: dict, expected_updated_at: str | None = None) -> dict:
        if kind in IMMUTABLE:
            raise ValueError("This record is immutable.")
        now = utc_now()
        if self.origin:
            filters = self.filters(kind, id)
            if expected_updated_at is not None:
                filters["updated_at"] = f"eq.{expected_updated_at}"
            response = self.remote("PATCH", "/rest/v1/folio_records", params=filters,
                                   json={"data": data, "updated_at": now},
                                   headers={"Prefer": "return=representation"})
            if not response.is_success:
                raise HTTPException(503, "Could not update this workspace record.")
            rows = response.json()
            if not rows:
                raise ValueError("The record changed or no longer exists.")
            return unpack(rows[0])
        with local_db() as db:
            condition = "owner=? and kind=? and id=?"
            args = [self.user_id, kind, id]
            if expected_updated_at is not None:
                condition += " and updated_at=?"
                args.append(expected_updated_at)
            result = db.execute(f"update records set data=?,updated_at=? where {condition}",
                                (json.dumps(data), now, *args))
            if not result.rowcount:
                raise ValueError("The record changed or no longer exists.")
            row = db.execute("select * from records where owner=? and kind=? and id=?",
                             (self.user_id, kind, id)).fetchone()
        return unpack(row)

    def delete(self, kind: str, id: str) -> None:
        if self.origin:
            response = self.remote("DELETE", "/rest/v1/folio_records", params=self.filters(kind, id))
            if not response.is_success:
                raise HTTPException(503, "Could not delete this workspace record.")
            return
        with local_db() as db:
            db.execute("delete from records where owner=? and kind=? and id=?", (self.user_id, kind, id))

    def save_file(self, key: str, data: bytes, mime: str) -> None:
        if self.origin:
            result = self.remote("POST", f"/storage/v1/object/resumes/{self.user_id}/{key}",
                                 content=data, headers={"Content-Type": mime})
            if not result.is_success:
                raise HTTPException(503, "Could not save the private document.")
            return
        with local_db() as db:
            db.execute("insert into files values (?,?,?,?)", (self.user_id, key, data, mime))

    def delete_files(self, keys: list[str]) -> None:
        if not keys:
            return
        if self.origin:
            result = self.remote("DELETE", "/storage/v1/object/resumes",
                                 json={"prefixes": [f"{self.user_id}/{key}" for key in keys]})
            if not result.is_success:
                raise HTTPException(503, "Could not delete the private documents.")
            return
        with local_db() as db:
            db.executemany("delete from files where owner=? and key=?", ((self.user_id, key) for key in keys))

    def signed_file(self, key: str, download: bool = True) -> str:
        if not re.fullmatch(r"[0-9a-f-]{36}\.(pdf|docx)", key):
            raise HTTPException(404, "The original document could not be found.")
        result = self.remote("POST", f"/storage/v1/object/sign/resumes/{self.user_id}/{key}", json={"expiresIn": 60})
        if not result.is_success:
            raise HTTPException(404, "The original document could not be found.")
        path = result.json().get("signedURL", "")
        if not isinstance(path, str) or not path.startswith("/object/sign/resumes/"):
            raise HTTPException(503, "Could not create a private download link.")
        url = self.origin + "/storage/v1" + path
        if download:
            url += ("&" if "?" in path else "?") + "download"
        return url

    def read_local_file(self, key: str) -> tuple[bytes, str]:
        with local_db() as db:
            row = db.execute("select data,mime from files where owner=? and key=?", (self.user_id, key)).fetchone()
        if not row:
            raise HTTPException(404, "The original document could not be found.")
        return row["data"], row["mime"]

    def purge_account(self) -> None:
        if not self.origin:
            with local_db() as db:
                db.execute("delete from records where owner=?", (self.user_id,))
                db.execute("delete from files where owner=?", (self.user_id,))
                db.execute("delete from local_sessions where owner=?", (self.user_id,))
                db.execute("delete from local_accounts where id=?", (self.user_id,))
            return
        admin_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
        if not admin_key:
            raise HTTPException(503, "Account deletion requires a configured Supabase admin key.")
        # List bucket contents, including files absent from the records after an interrupted upload.
        while True:
            response = self.remote("POST", "/storage/v1/object/list/resumes",
                                   json={"prefix": self.user_id, "limit": 100, "offset": 0})
            if not response.is_success:
                raise HTTPException(503, "Could not list your private documents for deletion.")
            keys = [file["name"] for file in response.json() if file.get("id")]
            if not keys:
                break
            self.delete_files(keys)
        response = self.remote("DELETE", f"/auth/v1/admin/users/{self.user_id}",
                               headers={"apikey": admin_key, "Authorization": f"Bearer {admin_key}"})
        if not response.is_success:
            raise HTTPException(503, "Could not delete the account. Please try again.")


def get_store(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Store:
    token = credentials.credentials if credentials else ""
    origin = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "")
    if not origin and os.environ.get("FOLIO_LOCAL_MODE") == "1":
        require_same_site(request)
        account = local_account(request)
        if account:
            return Store(account["id"])
        raise HTTPException(401, "Sign in to continue.")
    if not origin or not key:
        raise HTTPException(503, "Workspace authentication is not configured.")
    if not token or len(token) > 8192:
        raise HTTPException(401, "Sign in to continue.")
    store = Store("", token, origin, key)
    response = store.remote("GET", "/auth/v1/user")
    if response.status_code in (401, 403):
        raise HTTPException(401, "Your session has expired. Sign in to continue.")
    if not response.is_success:
        raise HTTPException(503, "Authentication is temporarily unavailable.")
    user_id = response.json().get("id", "")
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", user_id):
        raise HTTPException(401, "Your session is missing an account.")
    return Store(user_id, token, origin, key)
