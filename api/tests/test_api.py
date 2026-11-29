from fastapi.testclient import TestClient

from folio.engine import export_resume, parse_text, role_suggestions
from folio.jobs import public_board, recommended_openings
from folio.main import app
from folio.storage import Store, token_digest

TEXT = """Test Candidate
candidate@example.com

EXPERIENCE
Developer, Example
• Built Python reporting tools for 10 customers.

SKILLS
Python, SQL
"""


def client_for(monkeypatch, tmp_path):
    monkeypatch.setenv("FOLIO_LOCAL_DB", str(tmp_path / "workspace.db"))
    monkeypatch.setenv("FOLIO_LOCAL_MODE", "1")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    return TestClient(app)


def test_private_records_and_account_deletion(monkeypatch, tmp_path, session_headers):
    with client_for(monkeypatch, tmp_path) as client:
        owner, other = session_headers("a"), session_headers("b")
        assert client.get("/api/profile").status_code == 401
        assert client.put("/api/profile", headers=owner, json={"name": "Private"}).status_code == 200
        assert client.get("/api/profile", headers=other).json() == {}
        assert client.get("/api/account/export", headers=owner).json()["profile"][0]["name"] == "Private"
        assert client.delete("/api/account", headers=owner).status_code == 422
        assert client.delete("/api/account?confirm=delete", headers=owner).status_code == 204
        assert client.get("/api/profile", headers=owner).status_code == 401


def test_request_size_limit_with_streamed_body(monkeypatch, tmp_path, session_headers):
    monkeypatch.setattr("folio.main.MAX_REQUEST", 50)
    with client_for(monkeypatch, tmp_path) as client:
        payload = iter([b'{"name":"', b"x" * 60, b'"}'])
        response = client.put("/api/profile", headers={**session_headers("a"), "Content-Type": "application/json"}, content=payload)
        assert response.status_code == 413


def test_email_account_claims_existing_workspace_and_revokes_session(monkeypatch, tmp_path):
    credentials = {"email": "reviewer@example.net", "password": "A local test passphrase 42"}
    token = "local." + "a" * 64
    legacy = {"Authorization": f"Bearer {token}"}
    with client_for(monkeypatch, tmp_path) as client:
        Store(token_digest(token)).create("profile", {"name": "Existing profile"}, "self")
        assert client.get("/api/profile", headers=legacy).status_code == 401
        registration = client.post("/api/auth/signup", headers=legacy, json=credentials)
        assert registration.status_code == 201, registration.text
        assert "HttpOnly" in registration.headers["set-cookie"]
        assert client.get("/api/profile").json()["name"] == "Existing profile"
        assert client.put("/api/profile", headers={"Sec-Fetch-Site": "cross-site"}, json={"name": "Other"}).status_code == 403
        assert client.post("/api/auth/signout").status_code == 204
        assert client.get("/api/profile", headers=legacy).status_code == 401
        assert client.get("/api/auth/session").json() == {"account": None}
        invalid = {**credentials, "password": "incorrect passphrase"}
        assert client.post("/api/auth/signin", json=invalid).status_code == 401
        assert client.post("/api/auth/signin", json=credentials).status_code == 200
        assert client.get("/api/profile").json()["name"] == "Existing profile"


def test_role_suggestions_and_public_job_matching(monkeypatch):
    parsed = parse_text("Test Candidate\n\nEXPERIENCE\nData Analyst, Example\n\nSKILLS\nSQL, Excel, Tableau")
    roles = role_suggestions(parsed)
    assert roles[0]["title"] == "Data Analyst"
    assert "Excel" in roles[0]["skills"]
    assert role_suggestions(parse_text("Candidate Name\n\nSUMMARY\nLearning Figma. No design systems experience.")) == []

    def public_jobs(endpoint, params):
        assert endpoint.startswith("https://boards-api.greenhouse.io/v1/boards/")
        assert not params
        return {"jobs": [
            {"id": 42, "title": "Senior Data Analyst", "location": {"name": "Remote"}},
            {"id": 43, "title": "Mechanical Engineer", "location": None},
        ]}

    public_board.cache_clear()
    monkeypatch.setattr("folio.jobs.job_json", public_jobs)
    try:
        matches = recommended_openings(roles)
        assert len(matches) == 3
        assert all(match["title"] == "Senior Data Analyst" and match["url"].endswith("/jobs/42") for match in matches)
    finally:
        public_board.cache_clear()


def test_upload_analysis_revision_and_final_format_score(monkeypatch, tmp_path, session_headers):
    with client_for(monkeypatch, tmp_path) as client:
        owner, other = session_headers("a"), session_headers("b")
        invalid = client.post("/api/resumes", headers=owner, files={"file": ("invalid.pdf", b"not a pdf")})
        assert invalid.status_code == 422
        document = export_resume(TEXT, "docx")
        upload = client.post("/api/resumes", headers=owner, files={"file": ("resume.docx", document)})
        assert upload.status_code == 201, upload.text
        resume_id = upload.json()["id"]
        assert client.get(f"/api/resumes/{resume_id}", headers=other).status_code == 404
        body = {"resume_id": resume_id, "job_description": "Required skills: Python, SQL, AWS."}
        first = client.post("/api/analyses", headers=owner, json=body)
        assert first.status_code == 201, first.text
        assert client.post("/api/analyses", headers=owner, json=body).json()["report"] == first.json()["report"]
        analysis_id = first.json()["id"]
        revision = client.post(f"/api/resumes/{resume_id}/revise", headers=owner,
                               json={"analysis_id": analysis_id, "mode": "tailored"})
        assert revision.status_code == 200, revision.text
        version = client.post(f"/api/resumes/{resume_id}/versions", headers=owner, json={
            "analysis_id": analysis_id, "title": "Targeted", "text": revision.json()["text"], "format": "pdf",
        })
        assert version.status_code == 201, version.text
        prepared = version.json()
        assert prepared["delta"] == prepared["analysis"]["score"] - prepared["original_score"]
        result = client.get(f"/api/versions/{prepared['id']}/export?format=pdf", headers=owner)
        assert result.content.startswith(b"%PDF")
        assert client.get(f"/api/versions/{prepared['id']}/export?format=pdf", headers=other).status_code == 404
        assert client.get(f"/api/resumes/{resume_id}/export?format=docx", headers=owner).content == document

        application = client.post("/api/applications", headers=owner, json={
            "title": "Data engineer", "company": "Test Co", "resume_version_id": prepared["id"],
        })
        assert application.status_code == 201, application.text
        assert client.delete(f"/api/resumes/{resume_id}", headers=owner).status_code == 204
        unlinked = client.get("/api/applications", headers=owner).json()[0]
        assert unlinked["resume_id"] is unlinked["resume_version_id"] is unlinked["original_score"] is None
