from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from threading import Barrier
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from folio import integrations, workspace
from folio.storage import Store


@pytest.fixture
def api(monkeypatch, tmp_path, session_headers):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setenv("FOLIO_LOCAL_MODE", "1")
    monkeypatch.setenv("FOLIO_LOCAL_DB", str(tmp_path / "folio.sqlite3"))
    app = FastAPI()
    app.include_router(workspace.router, prefix="/api")
    app.include_router(integrations.router, prefix="/api")
    return TestClient(app, headers=session_headers("a"), base_url="http://testserver/api/")


def email(message_id, body, company="Acme", title="Design Engineer", reference="AC-105"):
    date = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=5))
    return (
        f"From: Recruiting <talent@acme.example>\nSubject: Recruiting update\nDate: {date}\n"
        f"Message-ID: <{message_id}@acme.example>\n\nCompany: {company}\nRole: {title}\n"
        f"Application ID: {reference}\n{body}\n"
    )


def new_application(api, **fields):
    response = api.post("applications", json={"company": "Acme", "title": "Design Engineer", "reference": "AC-105", **fields})
    assert response.status_code == 201, response.text
    return response.json()


def import_email(api, content):
    response = api.post("email-events", json={"content": content, "consent": True})
    assert response.status_code == 200, response.text
    return response.json()


def test_high_confidence_update_is_idempotent_and_owner_scoped(api, session_headers):
    original = new_application(api)
    content = email("one", "We have received your application.")
    first = import_email(api, content)
    second = import_email(api, content)
    assert second["id"] == first["id"]
    assert first["review_state"] == "applied"
    assert first["application_id"] == original["id"]
    assert first["source_message_reference"] == "<one@acme.example>"
    assert api.get("applications").json()[0]["status"] == "applied"
    timeline = api.get(f"applications/{original['id']}/timeline").json()
    assert len(timeline) == 2
    assert timeline[0]["evidence"] == ["We have received your application."]
    assert len(api.get("notifications").json()) == 1
    stranger = session_headers("b")
    assert api.get(f"applications/{original['id']}/timeline", headers=stranger).status_code == 404
    assert api.get("email-events", headers=stranger).json() == []
    assert api.post("applications", json={"company": "ACME", "title": "Design Engineer"}).status_code == 409


def test_mismatched_employers_and_conflicting_statuses_require_review(api):
    original = new_application(api, status="interview_completed")
    mismatch = import_email(api, email("wrong", "Your application is under review.", company="Different Employer"))
    assert mismatch["review_state"] == "pending"
    assert mismatch["candidates"] == []
    event = import_email(api, email("stale", "Your application is under review."))
    assert event["review_state"] == "pending"
    assert event["candidates"] == [original["id"]]
    assert api.get("applications").json()[0]["status"] == "interview_completed"
    resolution = api.post(f"email-events/{event['id']}/resolve", json={"action": "attach", "application_id": original["id"], "apply_status": True})
    assert resolution.status_code == 200, resolution.text
    assert api.get("applications").json()[0]["status"] == "under_review"


def test_concurrent_email_resolutions_update_only_the_claimed_application(api, monkeypatch):
    first = new_application(api)
    second = new_application(api, company="Beta", reference="B-102")
    event = import_email(api, email("unmatched", "We have received your application.", company="Unknown"))
    guard = Barrier(2)
    original_update = Store.update

    def synchronized_claim(store, kind, item_id, data, expected_updated_at=None):
        if kind == "email_events" and data.get("resolution") and data["review_state"] == "pending":
            guard.wait(timeout=5)
        return original_update(store, kind, item_id, data, expected_updated_at)

    monkeypatch.setattr(Store, "update", synchronized_claim)

    def resolve(application):
        return api.post(f"email-events/{event['id']}/resolve", json={
            "action": "attach", "application_id": application["id"], "apply_status": True,
        })

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(resolve, [first, second]))

    assert sorted(response.status_code for response in responses) == [200, 409]
    winner = next(response.json()["application_id"] for response in responses if response.is_success)
    for application in api.get("applications").json():
        assert application["status"] == ("applied" if application["id"] == winner else "saved")
    assert len(api.get("notifications").json()) == 1


def test_manual_email_consent_dates_and_multiple_explicit_statuses(api):
    app = new_application(api)
    content = email("interview", "Your interview is scheduled.\nInterview: 2026-12-15T09:30:00+05:30\nPlease confirm the invitation.")
    assert api.post("email-events", json={"content": content, "consent": False}).status_code == 422
    event = import_email(api, content)
    assert event["interview_at"] == "2026-12-15T04:00:00+00:00"
    assert event["next_steps"].startswith("Please confirm")
    assert api.get("calendar").json()[0]["application_id"] == app["id"]
    conflict = import_email(api, email("conflicted", "Thank you for applying. You were not selected."))
    assert conflict["status"] is None
    assert set(conflict["possible_statuses"]) == {"applied", "rejected"}
    assert conflict["review_state"] == "pending"
    silent = api.post("email-events", json={"content": "We have not heard back about the application yet.", "consent": True})
    assert silent.status_code == 422


def test_notifications_and_saved_external_profile_link(api):
    app = new_application(api, reminder_at="2020-01-01T00:00:00Z")
    first = api.get("notifications").json()
    assert len(first) == 1 and first[0]["application_id"] == app["id"]
    assert api.patch(f"notifications/{first[0]['id']}", json={"read": True}).json()["read"]
    assert len(api.get("notifications").json()) == 1
    assert api.patch("connections/linkedin/link", json={"url": "https://linkedin.com.unrelated.example/me"}).status_code == 422
    link = api.patch("connections/linkedin/link", json={"url": "https://www.linkedin.com/in/my-profile/"})
    assert link.json()["status"] == "linked"
    assert link.json()["profile_url"].endswith("/my-profile/")
    assert api.delete("connections/linkedin").status_code == 204
    assert api.get("connections").json()[0]["profile_url"] is None


def test_oauth_state_scope_tokens_revocation_and_provider_errors(api, monkeypatch, session_headers):
    monkeypatch.setenv("WORKSPACE_ORIGIN", "http://localhost:3000")
    monkeypatch.setenv("INTEGRATION_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("GMAIL_OAUTH_CLIENT_ID", "unit-client")
    monkeypatch.setenv("GMAIL_OAUTH_CLIENT_SECRET", "unit-secret")
    requests = []
    failed_refresh = False

    def provider(request):
        requests.append(request)
        if request.url.path == "/token":
            body = parse_qs(request.content.decode())
            if body["grant_type"] == ["authorization_code"]:
                assert body["code_verifier"] and body["client_secret"] == ["unit-secret"]
            elif failed_refresh:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={
                "access_token": "unit-test-access-token", "refresh_token": "unit-test-refresh-token",
                "scope": "https://www.googleapis.com/auth/gmail.readonly",
            })
        if request.url.path == "/revoke":
            assert parse_qs(request.content.decode())["token"] == ["unit-test-refresh-token"]
            return httpx.Response(200, json={})
        assert request.headers["Authorization"] == "Bearer unit-test-access-token"
        return httpx.Response(200, json={"messages": []})

    monkeypatch.setattr(integrations, "_client", lambda: httpx.Client(transport=httpx.MockTransport(provider)))
    assert api.post("connections/gmail/start", json={"consent": False}).status_code == 422
    auth = api.post("connections/gmail/start", json={"consent": True}).json()["authorization_url"]
    args = parse_qs(urlsplit(auth).query)
    assert args["scope"] == ["https://www.googleapis.com/auth/gmail.readonly"]
    assert args["redirect_uri"] == ["http://localhost:3000/connections"]
    assert args["code_challenge_method"] == ["S256"]
    state = args["state"][0]
    payload = {"state": state, "code": "authorization-code"}
    stranger = session_headers("b")
    assert api.post("connections/gmail/complete", json=payload, headers=stranger).status_code == 400
    assert api.post("connections/gmail/complete", json={**payload, "state": state + "abc"}).status_code == 400
    assert not requests
    completed = api.post("connections/gmail/complete", json=payload)
    assert completed.status_code == 200, completed.text
    assert completed.json()["connected"]
    assert "unit-test-access-token" not in completed.text
    assert "unit-test-refresh-token" not in api.get("connections").text
    assert api.post("connections/gmail/complete", json=payload).status_code == 400
    assert api.post("connections/gmail/sync").json() == {"imported": 0, "total": 0}
    failed_refresh = True
    assert api.post("connections/gmail/sync").status_code == 502
    gmail = next(item for item in api.get("connections").json() if item["provider"] == "gmail")
    assert gmail["status"] == "reconnect" and gmail["last_sync_at"]
    assert api.delete("connections/gmail").status_code == 204
    assert any(request.url.path == "/revoke" for request in requests)


def test_calendar_sync_skips_private_events_and_removes_cancelled_events(api, monkeypatch):
    monkeypatch.setenv("WORKSPACE_ORIGIN", "http://localhost:3000")
    monkeypatch.setenv("INTEGRATION_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("GOOGLE_CALENDAR_OAUTH_CLIENT_ID", "calendar-client")
    monkeypatch.setenv("GOOGLE_CALENDAR_OAUTH_CLIENT_SECRET", "calendar-secret")
    starts = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    ends = (datetime.now(timezone.utc) + timedelta(days=2, minutes=45)).isoformat()
    cancelled = False

    def provider(request):
        if request.url.path == "/token":
            return httpx.Response(200, json={
                "access_token": "calendar-access", "refresh_token": "calendar-refresh",
                "scope": "https://www.googleapis.com/auth/calendar.events.owned.readonly",
            })
        assert request.headers["Authorization"] == "Bearer calendar-access"
        return httpx.Response(200, json={"items": [
            {"id": "1", "summary": "Acme interview", "start": {"dateTime": starts}, "end": {"dateTime": ends}, "status": "cancelled" if cancelled else "confirmed"},
            {"id": "2", "summary": "Confidential interview", "start": {"dateTime": starts}, "end": {"dateTime": ends}, "visibility": "private"},
            {"id": "3", "summary": "Dentist", "start": {"dateTime": starts}, "end": {"dateTime": ends}},
        ]})

    monkeypatch.setattr(integrations, "_client", lambda: httpx.Client(transport=httpx.MockTransport(provider)))
    auth = api.post("connections/google_calendar/start", json={"consent": True}).json()["authorization_url"]
    state = parse_qs(urlsplit(auth).query)["state"][0]
    assert api.post("connections/google_calendar/complete", json={"state": state, "code": "auth-code"}).status_code == 200
    assert api.post("connections/google_calendar/sync").json() == {"imported": 1, "total": 1}
    assert api.post("connections/google_calendar/sync").json() == {"imported": 0, "total": 1}
    assert [event["title"] for event in api.get("calendar").json()] == ["Acme interview"]
    cancelled = True
    assert api.post("connections/google_calendar/sync").json() == {"imported": 0, "total": 0}
    assert api.get("calendar").json() == []
