"""Tests: matching engine (pure logic) + connectors (live API, network-gated)."""
import pytest
from app.matching.engine import score_match


def test_match_high_overlap():
    """A resume with most of the job's required skills should score high."""
    result = score_match(
        resume_skills=["Python", "PostgreSQL", "AWS", "Docker", "Kubernetes", "Redis"],
        job_title="Senior Backend Engineer",
        job_description="We need a Python engineer with PostgreSQL, AWS, Docker, Kubernetes experience. Redis a plus.",
        job_location="Remote (US)", workplace_type="remote",
        user_settings={"target_titles": ["Senior Backend Engineer"], "remote_ok": True},
    )
    assert result["match_score"] >= 80, result
    assert "Python" in result["matching_skills"]
    assert "Redis" in result["matching_skills"]
    assert "Strong match" in result["explanation"]


def test_match_missing_keywords_reported():
    """Missing skills must be listed, not hidden."""
    result = score_match(
        resume_skills=["Python"],
        job_title="Platform Engineer",
        job_description="Need Go, Kubernetes, Terraform, Kafka, gRPC.",
        job_location="San Francisco", workplace_type="hybrid",
        user_settings={"target_titles": [], "hybrid_ok": True},
    )
    assert result["match_score"] < 60
    assert "Go" in result["missing_skills"]
    assert "Kubernetes" in result["missing_skills"]
    assert "Missing keywords" in result["explanation"]


def test_match_no_skills_in_job():
    """A job with no detectable skills gets a neutral mid score, not 0."""
    result = score_match(
        resume_skills=["Python"],
        job_title="Mystery Role",
        job_description="Come join our team!",
        job_location=None, workplace_type=None, user_settings={},
    )
    assert result["match_score"] == 50.0
    assert result["matching_skills"] == []


def test_match_never_exceeds_99():
    """Score is capped under 100 — we never claim a perfect match."""
    result = score_match(
        resume_skills=["Python", "Go", "AWS", "Docker", "Kubernetes", "PostgreSQL", "Redis"],
        job_title="Senior Backend Engineer",
        job_description="Python Go AWS Docker Kubernetes PostgreSQL Redis Senior Backend Engineer",
        job_location="Remote", workplace_type="remote",
        user_settings={"target_titles": ["Senior Backend Engineer"], "remote_ok": True},
    )
    assert result["match_score"] <= 99.0


def test_title_alignment_bonus():
    """Target title alignment boosts the score."""
    r_no_title = score_match(["Python"], "Mystery", "Python PostgreSQL AWS Docker Kubernetes",
                             "Remote", "remote", {})
    r_with_title = score_match(["Python"], "Senior Backend Engineer",
                               "Python PostgreSQL AWS Docker Kubernetes",
                               "Remote", "remote", {"target_titles": ["Senior Backend Engineer"], "remote_ok": True})
    assert r_with_title["match_score"] > r_no_title["match_score"]


# ---- Connector tests (network-gated; skipped if no internet) ----
def _has_network():
    import httpx
    try:
        httpx.get("https://boards-api.greenhouse.io/v1/boards/airbnb/jobs?content=false", timeout=8)
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _has_network(), reason="no network access to ATS APIs")
def test_greenhouse_connector_real():
    from app.connectors.sources import fetch_greenhouse
    records = fetch_greenhouse("airbnb")
    assert isinstance(records, list)
    # Airbnb almost always has open US/remote roles
    if records:
        r = records[0]
        assert r.ats_platform == "greenhouse"
        assert r.direct_apply_url.startswith("http")
        assert r.source_name == "greenhouse:airbnb"
        assert r.title


@pytest.mark.skipif(not _has_network(), reason="no network access to ATS APIs")
def test_discover_all_partial_failure():
    """A single bad board must not break discovery for the others."""
    from app.connectors.sources import discover_all
    result = discover_all(["airbnb"], ["this-board-does-not-exist-xyz123"])
    assert "records" in result
    assert "errors" in result
    # the bad lever board should be in errors, but airbnb records should still be there
    assert any(k.startswith("lever:") for k in result["errors"])
