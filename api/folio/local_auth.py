"""Local email accounts. Hosted accounts continue to use Supabase Auth."""

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from .limits import limit
from .storage import LOCAL_SESSION_COOKIE, legacy_owner, local_account, local_db, require_same_site, token_digest

router = APIRouter(prefix="/auth")
SESSION_AGE = 30 * 24 * 60 * 60


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        value = value.strip().casefold()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address.")
        return value


def local_only(request: Request) -> None:
    if os.environ.get("FOLIO_LOCAL_MODE") != "1" or os.environ.get("SUPABASE_URL"):
        raise HTTPException(404, "Local accounts are unavailable.")
    require_same_site(request)


def password_digest(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=3,
                          maxmem=64 * 1024 * 1024).hex()


def issue_session(db, owner: str, request: Request, response: Response) -> None:
    token = secrets.token_hex(32)
    now = int(time.time())
    db.execute("delete from local_sessions where expires_at<=?", (now,))
    previous = request.cookies.get(LOCAL_SESSION_COOKIE, "")
    if previous:
        db.execute("delete from local_sessions where digest=?", (token_digest(previous),))
    db.execute("insert into local_sessions values (?,?,?)", (token_digest(token), owner, now + SESSION_AGE))
    response.set_cookie(LOCAL_SESSION_COOKIE, token, max_age=SESSION_AGE, httponly=True,
                        samesite="lax", secure=request.url.scheme == "https", path="/api")


def limit_auth(request: Request, email: str) -> None:
    client = request.client.host if request.client else "local"
    limit(client, "local_auth", 40, 60)
    limit(token_digest(email), "local_auth_email", 8, 300)


@router.get("/session")
def session(request: Request):
    local_only(request)
    return {"account": local_account(request)}


@router.post("/signup", status_code=201)
def signup(body: Credentials, request: Request, response: Response):
    local_only(request)
    limit_auth(request, body.email)
    if len(body.password) < 10:
        raise HTTPException(422, "Use at least 10 characters for your password.")
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    owner = legacy_owner(token) or str(uuid4())
    salt = secrets.token_hex(16)
    password_hash = f"{salt}:{password_digest(body.password, salt)}"
    try:
        with local_db() as db:
            db.execute("insert into local_accounts values (?,?,?)", (owner, body.email, password_hash))
            issue_session(db, owner, request, response)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "An account already exists. Try signing in.") from exc
    return {"account": {"id": owner, "email": body.email}}


@router.post("/signin")
def signin(body: Credentials, request: Request, response: Response):
    local_only(request)
    limit_auth(request, body.email)
    with local_db() as db:
        account = db.execute("select * from local_accounts where email=?", (body.email,)).fetchone()
        salt, expected = account["password_hash"].split(":", 1) if account else ("0" * 32, "0" * 128)
        matches = hmac.compare_digest(password_digest(body.password, salt), expected)
        if not account or not matches:
            raise HTTPException(401, "Email or password is incorrect.")
        issue_session(db, account["id"], request, response)
    return {"account": {"id": account["id"], "email": account["email"]}}


@router.post("/signout", status_code=204)
def signout(request: Request, response: Response):
    local_only(request)
    token = request.cookies.get(LOCAL_SESSION_COOKIE, "")
    if token:
        with local_db() as db:
            db.execute("delete from local_sessions where digest=?", (token_digest(token),))
    response.delete_cookie(LOCAL_SESSION_COOKIE, path="/api")
