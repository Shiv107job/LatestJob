"""Tests: auth, resume, jobs, applications, settings, automation, analytics."""
import io
import pytest


def test_register_and_login(client):
    r = client.post("/api/v1/auth/register",
                    json={"email": "a@b.com", "password": "secret123", "full_name": "A B"})
    assert r.status_code == 201
    assert "access_token" in r.json()
    # login
    r = client.post("/api/v1/auth/login", json={"email": "a@b.com", "password": "secret123"})
    assert r.status_code == 200
    assert "access_token" in r.json()
    # me
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = client.get("/api/v1/auth/me", headers=h)
    assert r.status_code == 200
    assert r.json()["email"] == "a@b.com"


def test_register_duplicate_rejected(client):
    client.post("/api/v1/auth/register", json={"email": "x@y.com", "password": "secret123"})
    r = client.post("/api/v1/auth/register", json={"email": "x@y.com", "password": "secret123"})
    assert r.status_code == 400


def test_protected_endpoint_requires_auth(client):
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401


def test_resume_upload_and_parse(client, auth_token):
    # create a fake resume text file
    resume_text = b"""
    Shiv Acharya
    Senior Backend Engineer
    Skills: Python, Go, PostgreSQL, AWS, Docker, Kubernetes, React, TypeScript, gRPC, Redis
    Experience: 8 years building distributed systems.
    """
    r = client.post("/api/v1/resumes/upload",
                    headers=auth_token["headers"],
                    files={"file": ("resume.txt", io.BytesIO(resume_text), "text/plain")})
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["is_master"] is True
    assert "Python" in data["skills"]
    assert "Kubernetes" in data["skills"]
    assert data["has_parsed"] is True


def test_settings_get_and_update(client, auth_token):
    r = client.get("/api/v1/settings", headers=auth_token["headers"])
    assert r.status_code == 200
    assert r.json()["automation_mode"] == "search"
    r = client.put("/api/v1/settings", headers=auth_token["headers"],
                   json={"target_titles": ["Senior Backend Engineer"],
                         "min_match_score": 80, "automation_mode": "review"})
    assert r.status_code == 200
    assert r.json()["target_titles"] == ["Senior Backend Engineer"]
    assert r.json()["min_match_score"] == 80
    assert r.json()["automation_mode"] == "review"


def test_automation_status_and_mode(client, auth_token):
    r = client.get("/api/v1/automation/status", headers=auth_token["headers"])
    assert r.status_code == 200
    assert r.json()["automation_on"] is False
    r = client.post("/api/v1/automation/mode?mode=auto", headers=auth_token["headers"])
    assert r.status_code == 200
    assert r.json()["mode"] == "auto"
    r = client.post("/api/v1/automation/mode?mode=bogus", headers=auth_token["headers"])
    assert r.status_code == 400


def test_analytics_overview_empty(client, auth_token):
    r = client.get("/api/v1/analytics/overview", headers=auth_token["headers"])
    assert r.status_code == 200
    assert r.json()["new_jobs_today"] == 0
    assert r.json()["applications_submitted"] == 0


def test_applications_duplicate_prevention(client, auth_token):
    """The UNIQUE(user_id, job_id) constraint must prevent duplicate applications.
    Insert the job via the app's own DB session (shared in-memory pool)."""
    from app.core.database import SessionLocal
    from app import models
    db = SessionLocal()
    try:
        job = models.Job(title="Test Engineer", source_name="greenhouse:test", source_job_id="1",
                         job_status="active")
        db.add(job); db.commit(); db.refresh(job)
        job_id = job.id
    finally:
        db.close()
    # queue it once
    r = client.post(f"/api/v1/jobs/{job_id}/queue", headers=auth_token["headers"])
    assert r.status_code == 200, r.text
    # queue again → should be idempotent, not error
    r = client.post(f"/api/v1/jobs/{job_id}/queue", headers=auth_token["headers"])
    assert r.status_code == 200
    assert "Already" in r.json()["message"]
    # list shows one
    r = client.get("/api/v1/applications", headers=auth_token["headers"])
    assert len(r.json()) == 1


def test_application_status_transitions(client, auth_token):
    from app.core.database import SessionLocal
    from app import models
    db = SessionLocal()
    try:
        job = models.Job(title="SWE", source_name="greenhouse:test", source_job_id="2", job_status="active")
        db.add(job); db.commit(); db.refresh(job)
        job_id = job.id
    finally:
        db.close()
    client.post(f"/api/v1/jobs/{job_id}/queue", headers=auth_token["headers"])
    apps = client.get("/api/v1/applications", headers=auth_token["headers"]).json()
    assert len(apps) > 0, "expected at least one application"
    aid = apps[0]["id"]
    # saved → ready → applied
    r = client.post(f"/api/v1/applications/{aid}/approve", headers=auth_token["headers"])
    assert r.json()["application_status"] == "ready"
    r = client.post(f"/api/v1/applications/{aid}/mark-applied", headers=auth_token["headers"])
    assert r.json()["application_status"] == "applied"
    assert r.json()["submission_method"] == "manual"
    # cannot pause an applied app
    r = client.post(f"/api/v1/applications/{aid}/pause", headers=auth_token["headers"])
    assert r.status_code == 400
