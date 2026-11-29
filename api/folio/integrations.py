"""Delegated OAuth connections and bounded provider synchronization."""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Literal
from urllib.parse import quote, urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, HTTPException, Response
from pydantic import Field

from .limits import limit
from .recruitment_email import RECRUITMENT_CUE, clean
from .storage import Store
from .workspace import OwnerStore, WorkspaceInput, _mutable, create_once, ingest_email, instant, key, now

router = APIRouter(prefix="/connections")
GOOGLE_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE = "https://oauth2.googleapis.com/revoke"
MICROSOFT_BASE = "https://login.microsoftonline.com/common/oauth2/v2.0/"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
GRAPH = "https://graph.microsoft.com/v1.0/me/"
GOOGLE_EVENTS = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
OAUTH_STATES = "oauth_states"
SECRETS = "integration_secrets"
CAREER_EVENT = re.compile(r"\b(?:interview|recruit(?:er|ing|ment)|hiring (?:manager|team)|coding assessment|screening call)\b", re.I)


@dataclass(frozen=True)
class Provider:
    name: str
    capability: str
    description: str
    external_url: str
    family: str = ""
    scope: str = ""


PROVIDERS = {
    "linkedin": Provider("LinkedIn", "external", "Open your LinkedIn jobs. Candidate-wide application status access requires an authorized integration.", "https://www.linkedin.com/my-items/saved-jobs/"),
    "naukri": Provider("Naukri", "external", "Open your Naukri account and track application updates with email import.", "https://www.naukri.com/mnjuser/homepage"),
    "indeed": Provider("Indeed", "external", "Open My Jobs. Indeed's disposition API serves approved employer and ATS partners.", "https://myjobs.indeed.com/"),
    "glassdoor": Provider("Glassdoor", "external", "Open Glassdoor and bring your application emails to Folio.", "https://www.glassdoor.com/Job/index.htm"),
    "employer_portals": Provider("Employer career portals", "external", "Save an employer's application URL. Folio supports authorized public posting imports and manual application tracking.", ""),
    "gmail": Provider("Gmail", "email", "Read recruitment messages matching a limited search after separate consent.", "https://myaccount.google.com/connections", "google", "https://www.googleapis.com/auth/gmail.readonly"),
    "outlook": Provider("Outlook", "email", "Read relevant recent Inbox messages after separate consent.", "https://account.live.com/consent/Manage", "microsoft", "https://graph.microsoft.com/Mail.Read"),
    "google_calendar": Provider("Google Calendar", "calendar", "Read career appointments from your primary calendar after separate consent.", "https://myaccount.google.com/connections", "google", "https://www.googleapis.com/auth/calendar.events.owned.readonly"),
    "microsoft_calendar": Provider("Microsoft Calendar", "calendar", "Read basic career appointment details from your default calendar after separate consent.", "https://account.live.com/consent/Manage", "microsoft", "https://graph.microsoft.com/Calendars.ReadBasic"),
}
PROFILE_HOSTS = {"linkedin": "linkedin.com", "naukri": "naukri.com", "indeed": "indeed.com", "glassdoor": "glassdoor.com"}


class Consent(WorkspaceInput):
    consent: Literal[True]


class AuthorizationCode(WorkspaceInput):
    code: str = Field(min_length=3, max_length=4096)
    state: str = Field(min_length=30, max_length=150)


class ExternalLink(WorkspaceInput):
    url: str = Field(min_length=10, max_length=2000)


class ProviderError(Exception):
    def __init__(self, message: str, *, reconnect: bool = False, retry: bool = False):
        super().__init__(message)
        self.reconnect = reconnect
        self.retry = retry


def _provider(provider_id: str) -> Provider:
    if provider_id not in PROVIDERS:
        raise HTTPException(404, "This integration is unavailable.")
    return PROVIDERS[provider_id]


def _family_endpoints(provider: Provider) -> tuple[str, str]:
    if provider.family == "google":
        return GOOGLE_AUTHORIZE, GOOGLE_TOKEN
    return MICROSOFT_BASE + "authorize", MICROSOFT_BASE + "token"


def _configuration(provider_id: str, provider: Provider):
    origin = os.getenv("WORKSPACE_ORIGIN", "").rstrip("/")
    client_id, client_secret = (os.getenv(provider_id.upper() + "_OAUTH_CLIENT_" + field, "") for field in ("ID", "SECRET"))
    if not client_id and not client_secret:
        client_id, client_secret = (os.getenv(provider.family.upper() + "_OAUTH_CLIENT_" + field, "") for field in ("ID", "SECRET"))
    if not origin or not client_id or not client_secret or not provider.family:
        return None
    try:
        parsed = urlsplit(origin)
        https = parsed.scheme == "https" and parsed.hostname
        local = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if not (https or local) or any((parsed.path, parsed.query, parsed.fragment, parsed.username, parsed.password)):
            return None
        cipher = Fernet(os.getenv("INTEGRATION_ENCRYPTION_KEY", "").encode())
    except (TypeError, ValueError):
        return None
    return origin + "/connections", client_id, client_secret, cipher


def _config_or_error(provider_id: str, provider: Provider):
    config = _configuration(provider_id, provider)
    if not config:
        raise HTTPException(503, "This provider is unavailable. Import a recruitment email manually or add a date to your application.")
    return config


def _seal(cipher: Fernet, owner: str, provider_id: str, purpose: str, value: dict) -> str:
    return cipher.encrypt(json.dumps({"owner": owner, "provider": provider_id, "purpose": purpose, "value": value}).encode()).decode()


def _unseal(cipher: Fernet, owner: str, provider_id: str, purpose: str, value: str, ttl=None) -> dict:
    try:
        packet = json.loads(cipher.decrypt(value.encode(), ttl=ttl))
        if (packet["owner"], packet["provider"], packet["purpose"]) == (owner, provider_id, purpose):
            return packet["value"]
    except (InvalidToken, ValueError, KeyError, TypeError, AttributeError):
        pass
    raise ProviderError("Connection details expired or could not be decrypted. Connect again.", reconnect=True)


def _state_id(store: Store, provider_id: str):
    return key(store.user_id, "integration_state", provider_id)


def _connection_id(store: Store, provider_id: str):
    return key(store.user_id, "integration_credentials", provider_id)


def _upsert(store: Store, kind: str, item_id: str, data: dict):
    record, created = create_once(store, kind, data, item_id)
    if created:
        return record
    try:
        return store.update(kind, item_id, data, expected_updated_at=record["updated_at"])
    except ValueError as exc:
        raise HTTPException(409, "This connection changed. Try again from the Connections page.") from exc


def _public_connection(provider_id: str, provider: Provider, record: dict | None):
    available = bool(_configuration(provider_id, provider))
    status = (record or {}).get("status") or ("available" if available else "unconfigured" if provider.family else "external")
    if record and provider.family and not available:
        status = "unconfigured"
    return {
        "provider": provider_id, "name": provider.name, "capability": provider.capability,
        "description": provider.description, "available": available, "connected": bool(record and provider.family), "status": status,
        "external_url": provider.external_url, "last_sync_at": (record or {}).get("last_sync_at"),
        "latest_error": (record or {}).get("latest_error"), "profile_url": (record or {}).get("profile_url"),
    }


@router.get("")
def connections(store: OwnerStore):
    oauth = {row["id"]: row for row in store.list(SECRETS)}
    links = {row["id"]: row for row in store.list("connections")}
    return [
        _public_connection(provider_id, provider, (oauth if provider.family else links).get(_connection_id(store, provider_id)))
        for provider_id, provider in PROVIDERS.items()
    ]


@router.patch("/{provider_id}/link")
def save_link(provider_id: str, payload: ExternalLink, store: OwnerStore):
    provider = _provider(provider_id)
    if provider.family:
        raise HTTPException(422, "Use the provider consent flow for this connection.")
    try:
        address = urlsplit(payload.url)
        domain = address.hostname or ""
        required_host = PROFILE_HOSTS.get(provider_id)
        correct_platform = not required_host or domain == required_host or domain.endswith("." + required_host)
        if address.scheme != "https" or not domain or address.username or address.password or not correct_platform:
            raise ValueError
    except ValueError as exc:
        raise HTTPException(422, "Provide a secure link to the selected platform or employer portal.") from exc
    record = _upsert(store, "connections", _connection_id(store, provider_id), {
        "provider": provider_id, "status": "linked", "profile_url": payload.url,
    })
    return _public_connection(provider_id, provider, record)


@router.post("/{provider_id}/start")
def start_connection(provider_id: str, payload: Consent, store: OwnerStore):
    provider = _provider(provider_id)
    redirect, client_id, _, cipher = _config_or_error(provider_id, provider)
    limit(store.user_id, "integration_consent", 10, 60)
    state = provider_id + "." + secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(56)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    _upsert(store, OAUTH_STATES, _state_id(store, provider_id), {"sealed": _seal(cipher, store.user_id, provider_id, "oauth", {
        "state": state, "verifier": verifier, "literal_consent": payload.consent,
    })})
    params = {
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": provider.scope,
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    }
    if provider.family == "google":
        params.update(access_type="offline", prompt="consent")
    else:
        params.update(scope=provider.scope + " offline_access", prompt="consent", response_mode="query")
    return {"authorization_url": _family_endpoints(provider)[0] + "?" + urlencode(params)}


def _request(client: httpx.Client, method: str, url: str, *, token: str = "", params=None, headers=None, data=None):
    headers = {**(headers or {}), **({"Authorization": f"Bearer {token}"} if token else {})}
    attempts = 2 if method == "GET" else 1
    for attempt in range(attempts):
        try:
            with client.stream(method, url, params=params, headers=headers, data=data) as response:
                raw = bytearray()
                for chunk in response.iter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 1_200_000:
                        raise ProviderError("The provider returned a response over the import limit.")
                status = response.status_code
                if status >= 500 or status == 429:
                    raise ProviderError("The provider is temporarily unavailable. Try again shortly.", retry=True)
                if not response.is_success:
                    error = _json(raw).get("error") if raw.strip().startswith(b"{") else None
                    invalid_grant = isinstance(error, str) and error in {"invalid_grant", "invalid_token", "interaction_required"}
                    if status in {401, 403} or invalid_grant:
                        raise ProviderError("Provider access expired or was revoked. Connect again.", reconnect=True)
                    raise ProviderError("The provider could not complete the request.")
                return _json(raw)
        except httpx.RequestError as exc:
            if attempt + 1 == attempts:
                raise ProviderError("The provider did not respond. Try again shortly.", retry=True) from exc
        except ProviderError as exc:
            if not exc.retry or attempt + 1 == attempts:
                raise
        time.sleep(0.2)
    raise ProviderError("The provider did not respond. Try again shortly.", retry=True)


def _json(raw):
    try:
        value = json.loads(raw or b"{}")
    except ValueError as exc:
        raise ProviderError("The provider sent an unexpected response.") from exc
    if not isinstance(value, dict):
        raise ProviderError("The provider sent an unexpected response.")
    return value


def _token_bundle(body: dict, provider: Provider, old_refresh=""):
    token = body.get("access_token")
    refresh = body.get("refresh_token") or old_refresh
    if not isinstance(token, str) or not token or not isinstance(refresh, str) or not refresh:
        raise ProviderError("The provider did not grant offline access. Connect again and allow this permission.", reconnect=True)
    scope = body.get("scope")
    acceptable = {provider.scope, provider.scope.rsplit("/", 1)[-1]} if provider.family == "microsoft" else {provider.scope}
    if isinstance(scope, str) and not (set(scope.split()) & acceptable):
        raise ProviderError("The requested permission was not granted.", reconnect=True)
    return {"access_token": token, "refresh_token": refresh}


def _client():
    return httpx.Client(timeout=httpx.Timeout(10, connect=4), follow_redirects=False, trust_env=False)


@router.post("/{provider_id}/complete")
def complete_connection(provider_id: str, payload: AuthorizationCode, store: OwnerStore):
    provider = _provider(provider_id)
    redirect, client_id, client_secret, cipher = _config_or_error(provider_id, provider)
    limit(store.user_id, "integration_complete", 10, 60)
    state_row = store.get(OAUTH_STATES, _state_id(store, provider_id))
    if not state_row or not state_row.get("sealed"):
        raise HTTPException(400, "The connection request expired. Start again from Connections.")
    try:
        state = _unseal(cipher, store.user_id, provider_id, "oauth", state_row["sealed"], ttl=600)
    except ProviderError as exc:
        raise HTTPException(400, "The connection request expired. Start again from Connections.") from exc
    if not hmac.compare_digest(state["state"].encode(), payload.state.encode()):
        raise HTTPException(400, "That authorization does not match this request. Start again from Connections.")
    try:
        store.update(OAUTH_STATES, state_row["id"], {"sealed": None}, expected_updated_at=state_row["updated_at"])
    except ValueError as exc:
        raise HTTPException(409, "This connection request has already been used.") from exc
    with _client() as client:
        try:
            body = _request(client, "POST", _family_endpoints(provider)[1], data={
                "grant_type": "authorization_code", "redirect_uri": redirect, "code": payload.code,
                "client_id": client_id, "client_secret": client_secret, "code_verifier": state["verifier"],
            })
            bundle = _token_bundle(body, provider)
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from exc
    record = _upsert(store, SECRETS, _connection_id(store, provider_id), {
        "provider": provider_id, "sealed": _seal(cipher, store.user_id, provider_id, "credentials", bundle),
        "status": "connected", "authorized_at": now(), "last_sync_at": None, "latest_error": None,
    })
    return _public_connection(provider_id, provider, record)


def _as_message(subject, sender, message_id, body, subtype="plain"):
    message = EmailMessage()
    message["Subject"] = clean(subject or "", 250)
    message["From"] = clean(sender or "", 240)
    if message_id:
        message["Message-ID"] = clean(message_id, 250)
    message.set_content(body[:64000], subtype=subtype)
    return message.as_string()


def _gmail_body(payload):
    if payload.get("filename"):
        return None
    value = payload.get("body", {}).get("data")
    mime = payload.get("mimeType")
    if value and mime in {"text/plain", "text/html"}:
        try:
            body = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("utf-8", "replace")
        except (ValueError, TypeError):
            return None
        return mime.removeprefix("text/"), body
    candidates = [candidate for part in payload.get("parts", []) if (candidate := _gmail_body(part))]
    return next((candidate for candidate in candidates if candidate[0] == "plain"), candidates[0] if candidates else None)


def _gmail_messages(client, access_token):
    result = _request(client, "GET", GMAIL, token=access_token, params={
        "q": 'newer_than:30d -in:spam -in:trash {"your application" "thank you for applying" interview shortlisted assessment "job offer"}',
        "maxResults": 25,
    })
    for entry in result.get("messages", []):
        message_id = str(entry["id"])
        message = _request(client, "GET", GMAIL + "/" + quote(message_id, safe=""), token=access_token, params={
            "format": "full", "fields": "internalDate,payload(headers,mimeType,filename,body/data,parts(mimeType,filename,body/data,parts(mimeType,filename,body/data)))",
        })
        payload = message.get("payload", {})
        body = _gmail_body(payload)
        if not body:
            continue
        headers = {line["name"].casefold(): line["value"] for line in payload.get("headers", [])}
        received = datetime.fromtimestamp(int(message["internalDate"]) / 1000, timezone.utc).isoformat() if message.get("internalDate") else None
        yield _as_message(headers.get("subject"), headers.get("from"), headers.get("message-id"), body[1], body[0]), message_id, received


def _outlook_messages(client, access_token):
    recent = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat().replace("+00:00", "Z")
    results = _request(client, "GET", GRAPH + "mailFolders/inbox/messages", token=access_token, params={
        "$select": "id,subject,from,internetMessageId,receivedDateTime", "$top": 80,
        "$filter": "receivedDateTime ge " + recent, "$orderby": "receivedDateTime desc",
    }, headers={"Prefer": 'IdType="ImmutableId"'})
    candidates = [entry for entry in results.get("value", []) if RECRUITMENT_CUE.search(entry.get("subject") or "")]
    for entry in candidates[:25]:
        message_id = str(entry["id"])
        message = _request(client, "GET", GRAPH + "messages/" + quote(message_id, safe=""), token=access_token, params={"$select": "uniqueBody"}, headers={"Prefer": 'outlook.body-content-type="text", IdType="ImmutableId"'})
        body = message.get("uniqueBody") or {}
        sender = (entry.get("from") or {}).get("emailAddress") or {}
        subject = entry.get("subject")
        received = instant(entry["receivedDateTime"]) if entry.get("receivedDateTime") else None
        yield _as_message(subject, sender.get("address"), entry.get("internetMessageId"), body.get("content") or "", "html" if body.get("contentType") == "html" else "plain"), message_id, received


MAILBOXES = {"gmail": _gmail_messages, "outlook": _outlook_messages}


def _calendar_results(client, provider_id, access_token):
    current = datetime.now(timezone.utc)
    first = (current - timedelta(days=2)).isoformat()
    last = (current + timedelta(days=90)).isoformat()
    if provider_id == "google_calendar":
        payload = _request(client, "GET", GOOGLE_EVENTS, token=access_token, params={
            "timeMin": first, "timeMax": last, "singleEvents": "true", "maxResults": 250,
            "fields": "nextPageToken,items(id,summary,start,end,status,visibility)",
        })
        rows = [
            {
                "external_id": row["id"], "title": row.get("summary"),
                "start": row.get("start", {}).get("dateTime"), "end": row.get("end", {}).get("dateTime"),
            }
            for row in payload.get("items", []) if row.get("status") != "cancelled" and row.get("visibility") not in {"private", "confidential"}
        ]
        truncated = bool(payload.get("nextPageToken"))
    else:
        payload = _request(client, "GET", GRAPH + "calendar/calendarView", token=access_token, params={
            "startDateTime": first, "endDateTime": last, "$top": 250,
            "$select": "id,subject,start,end,isCancelled,isAllDay,sensitivity",
        }, headers={"Prefer": 'outlook.timezone="UTC", IdType="ImmutableId"'})
        rows = [
            {
                "external_id": row["id"], "title": row.get("subject"),
                "start": _graph_date(row.get("start")), "end": _graph_date(row.get("end")),
            }
            for row in payload.get("value", []) if not row.get("isCancelled") and not row.get("isAllDay") and row.get("sensitivity") not in {"private", "confidential", "personal"}
        ]
        truncated = bool(payload.get("@odata.nextLink"))
    return rows, truncated, first, last


def _graph_date(field):
    if not field or not field.get("dateTime") or field.get("timeZone", "UTC").upper() != "UTC":
        return None
    value = field["dateTime"]
    if not value.endswith("Z") and not re.search(r"[+-]\d{2}:\d{2}$", value):
        value += "Z"
    return value


def _sync_calendar(client, store, provider_id, access_token):
    rows, truncated, first, last = _calendar_results(client, provider_id, access_token)
    imported = 0
    incoming = set()
    for row in rows:
        if not row.get("start") or not CAREER_EVENT.search(row.get("title") or ""):
            continue
        item_id = key(store.user_id, "calendar", provider_id, str(row["external_id"]))
        incoming.add(item_id)
        data = {
            "title": clean(row["title"], 250), "start": instant(row["start"]), "end": instant(row.get("end")),
            "source": provider_id, "application_id": None, "status": "scheduled",
        }
        item, created = create_once(store, "calendar_events", data, item_id)
        if not created and _mutable(item) != data:
            store.update("calendar_events", item_id, data, expected_updated_at=item["updated_at"])
        imported += int(created)
    if not truncated:
        for item in store.list("calendar_events"):
            if item.get("source") == provider_id and first <= item["start"] <= last and item["id"] not in incoming:
                store.delete("calendar_events", item["id"])
    return imported, len(incoming)


def _sync_mail(client, store, provider_id, access_token):
    total = imported = 0
    for content, provider_ref, received_at in MAILBOXES[provider_id](client, access_token):
        event, created = ingest_email(store, content, provider_id, provider_id=provider_ref, received_at=received_at)
        total += int(event is not None)
        imported += int(created)
    return imported, total


@router.post("/{provider_id}/sync")
def synchronize(provider_id: str, store: OwnerStore):
    provider = _provider(provider_id)
    _, client_id, client_secret, cipher = _config_or_error(provider_id, provider)
    limit(store.user_id, "integration_sync", 6, 60)
    item_id = _connection_id(store, provider_id)
    record = store.get(SECRETS, item_id)
    if not record:
        raise HTTPException(404, "Connect this provider first.")
    if record.get("sync_until", "") > now():
        raise HTTPException(409, "A sync is already running for this connection.")
    sync_until = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    try:
        record = store.update(SECRETS, item_id, {**_mutable(record), "sync_until": sync_until}, expected_updated_at=record["updated_at"])
    except ValueError as exc:
        raise HTTPException(409, "A sync is already running for this connection.") from exc
    data = _mutable(record)
    data.pop("sync_until", None)
    pending_error = None
    imported = total = 0
    try:
        tokens = _unseal(cipher, store.user_id, provider_id, "credentials", record["sealed"])
        with _client() as client:
            body = _request(client, "POST", _family_endpoints(provider)[1], data={
                "grant_type": "refresh_token", "client_id": client_id, "client_secret": client_secret,
                "refresh_token": tokens["refresh_token"],
            })
            tokens = _token_bundle(body, provider, tokens["refresh_token"])
            data["sealed"] = _seal(cipher, store.user_id, provider_id, "credentials", tokens)
            sync = _sync_mail if provider.capability == "email" else _sync_calendar
            imported, total = sync(client, store, provider_id, tokens["access_token"])
        data.update(status="connected", last_sync_at=now(), latest_error=None)
    except ProviderError as exc:
        pending_error = HTTPException(502, str(exc))
        data.update(status="reconnect" if exc.reconnect else "error", latest_error=str(exc))
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        pending_error = HTTPException(502, "The provider returned an unsupported response.")
        data.update(status="error", latest_error=pending_error.detail)
    finally:
        try:
            store.update(SECRETS, item_id, data, expected_updated_at=record["updated_at"])
        except ValueError as exc:
            raise HTTPException(409, "The connection changed during synchronization.") from exc
    if pending_error:
        raise pending_error
    return {"imported": imported, "total": total}


@router.delete("/{provider_id}", status_code=204)
def disconnect(provider_id: str, store: OwnerStore):
    provider = _provider(provider_id)
    item_id = _connection_id(store, provider_id)
    if not provider.family:
        store.delete("connections", item_id)
        return Response(status_code=204)
    record = store.get(SECRETS, item_id)
    if record and record.get("sync_until", "") > now():
        raise HTTPException(409, "Wait until the current synchronization finishes.")
    config = _configuration(provider_id, provider)
    if record and provider.family == "google" and config:
        try:
            token = _unseal(config[3], store.user_id, provider_id, "credentials", record["sealed"])["refresh_token"]
            with _client() as client:
                _request(client, "POST", GOOGLE_REVOKE, data={"token": token})
        except ProviderError as exc:
            if exc.retry:
                raise HTTPException(502, "Google could not revoke the grant yet. Try again or revoke it directly from your Google account.") from exc
    store.delete(OAUTH_STATES, _state_id(store, provider_id))
    store.delete(SECRETS, item_id)
    for item in store.list("calendar_events"):
        if item.get("source") == provider_id:
            store.delete("calendar_events", item["id"])
    return Response(status_code=204)
