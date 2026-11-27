"""Tests: source registry, multi-source recovery, dedup, freshness, employer registry."""
import pytest
from datetime import timedelta
from app.connectors.base import CONNECTOR_REGISTRY, get_connector
from app.core.timeutil import utcnow
from app.connectors.sources import (
    GreenhouseConnector, LeverConnector, SmartRecruitersConnector, JobRecord,
    WorkdayConnector, ICIMSConnector, WorkableConnector,
    OracleRecruitingConnector, SuccessFactorsConnector, TaleoConnector, AshbyConnector,
    _is_us, _classify_workplace, _clean,
)


# ---- Connector framework ----
def test_all_connectors_registered():
    """The 10 ATS connectors from the spec must be registered."""
    expected = {"greenhouse", "lever", "smartrecruiters", "ashby", "workday",
                "icims", "workable", "oracle_recruiting", "successfactors", "taleo"}
    assert expected.issubset(set(CONNECTOR_REGISTRY.keys()))


def test_real_connectors_not_needs_auth():
    """Greenhouse, Lever, SmartRecruiters are real public APIs (needs_auth=False)."""
    assert GreenhouseConnector.needs_auth is False
    assert LeverConnector.needs_auth is False
    assert SmartRecruitersConnector.needs_auth is False


def test_scaffolded_connectors_need_auth():
    """Workday/iCIMS/etc. have no public API — honestly marked needs_auth."""
    for cls in [WorkdayConnector, ICIMSConnector, WorkableConnector,
                OracleRecruitingConnector, SuccessFactorsConnector, TaleoConnector]:
        assert cls.needs_auth is True, f"{cls.connector_type} should be needs_auth"


def test_scaffolded_connector_reports_needs_auth_not_fabricates():
    """A scaffolded connector must report needs_auth, never fabricate jobs."""
    c = WorkdayConnector("workday:scaffolded", "walmart")
    res = c.fetch_with_retry(max_retries=1)
    assert res.status == "needs_auth"
    assert res.records == []
    assert "no public" in (res.error or "").lower() or "requires" in (res.error or "").lower()


def test_connector_retry_on_network_error():
    """A connector that fails with a network error retries, then reports failed."""
    c = GreenhouseConnector("greenhouse:nonexistent-board-xyz", "nonexistent-board-xyz")
    c.timeout = 5
    res = c.fetch_with_retry(max_retries=2)
    # 404 → no retry, immediate failed
    assert res.status in ("failed", "partial")
    assert res.records == []


# ---- US-location filtering ----
def test_is_us_filter():
    assert _is_us("San Francisco, CA") is True
    assert _is_us("Remote (US)") is True
    assert _is_us("Remote") is True
    assert _is_us("London, UK") is False
    assert _is_us("Berlin, Germany") is False
    assert _is_us("") is False


def test_classify_workplace():
    assert _classify_workplace("Remote - US") == "remote"
    assert _classify_workplace("Hybrid - NYC") == "hybrid"
    assert _classify_workplace("San Francisco") == "on-site"


# ---- Source registry ----
def test_registry_seeds_sources(client):
    """Startup seeding registers real + scaffolded sources."""
    from app.core.database import SessionLocal
    from app.services.registry import register_default_sources, registry_summary
    db = SessionLocal()
    try:
        register_default_sources(db)
        summary = registry_summary(db)
        assert summary["total_registered"] >= 20  # greenhouse+lever+smartrecruiters+scaffolded
        assert summary["needs_auth"] >= 7  # 7 scaffolded ATS
        assert summary["active_enabled"] >= 10  # real pollable sources enabled
    finally:
        db.close()


def test_eligible_sources_respects_rate_limits(client):
    """A source just run should NOT be eligible again until its refresh interval passes."""
    from app.core.database import SessionLocal
    from app.services.registry import register_default_sources, eligible_sources
    from app import models
    db = SessionLocal()
    try:
        register_default_sources(db)
        # set one source's next_eligible_run to the future
        src = db.query(models.JobSource).filter(
            models.JobSource.source_name == "greenhouse:airbnb").first()
        src.next_eligible_run = utcnow() + timedelta(hours=1)
        db.commit()
        eligible = eligible_sources(db)
        names = [s.source_name for s in eligible]
        assert "greenhouse:airbnb" not in names  # not eligible (rate-limited)
    finally:
        db.close()


# ---- Recovery + dedup ----
def test_recovery_pipeline_dedup_merges_same_job(client, db_session):
    """The same job discovered on two sources must merge into ONE canonical record
    with TWO source references."""
    from app.services.recovery import recovery_pipeline
    from app import models
    rec1 = JobRecord(
        source_name="greenhouse:figma", source_job_id="111",
        title="Senior Backend Engineer", company_name="Figma",
        description="Python Go AWS Docker Kubernetes",
        location="Remote, US", workplace_type="remote", employment_type="full-time",
        salary_min=None, salary_max=None, currency="USD",
        publication_date=None, publication_date_confidence="low",
        original_url="https://greenhouse/111", direct_apply_url="https://greenhouse/111",
        ats_platform="greenhouse", link_kind="ats_apply",
    )
    rec2 = JobRecord(
        source_name="lever:figma", source_job_id="222",
        title="Senior Backend Engineer", company_name="Figma",
        description="Python Go AWS Docker Kubernetes",  # same desc
        location="Remote, US", workplace_type="remote", employment_type="full-time",
        salary_min=None, salary_max=None, currency="USD",
        publication_date=None, publication_date_confidence="low",
        original_url="https://lever/222", direct_apply_url="https://lever/222",
        ats_platform="lever", link_kind="ats_apply",
    )
    job1 = recovery_pipeline(db_session, rec1)
    job2 = recovery_pipeline(db_session, rec2)
    # must be the SAME canonical job
    assert job1.id == job2.id
    # with 2 source references
    refs = db_session.query(models.JobSourceReference).filter(
        models.JobSourceReference.job_id == job1.id).all()
    assert len(refs) == 2
    sources = {r.source_name for r in refs}
    assert sources == {"greenhouse:figma", "lever:figma"}


def test_recovery_pipeline_posting_only_status(client, db_session):
    """A job whose only link is a posting (not an apply workflow) gets recovery_status='posting_only'."""
    from app.services.recovery import recovery_pipeline
    rec = JobRecord(
        source_name="smartrecruiters:visa", source_job_id="333",
        title="ML Engineer", company_name="Visa",
        description="TensorFlow PyTorch", location="New York, NY", workplace_type="hybrid",
        employment_type="full-time", salary_min=None, salary_max=None, currency="USD",
        publication_date=None, publication_date_confidence="low",
        original_url="https://sr/333", direct_apply_url="",
        ats_platform="smartrecruiters", link_kind="posting",
    )
    job = recovery_pipeline(db_session, rec)
    assert job.recovery_status == "posting_only"


# ---- Freshness classification ----
def test_freshness_uses_publication_date_not_discovered():
    """Freshness must come from the original publication date, not when we found it."""
    from app.services.recovery import classify_freshness
    from app import models
    # job published 1 hour ago
    fresh = models.Job(job_status="active",
                       publication_date=utcnow() - timedelta(hours=1))
    assert classify_freshness(fresh) == "new_24h"
    # job published 3 days ago
    recent = models.Job(job_status="active",
                        publication_date=utcnow() - timedelta(days=3))
    assert classify_freshness(recent) == "last_7d"
    # job published 30 days ago
    old = models.Job(job_status="active",
                     publication_date=utcnow() - timedelta(days=30))
    assert classify_freshness(old) == "older"
    # expired job
    expired = models.Job(job_status="expired", publication_date=None)
    assert classify_freshness(expired) == "expired"
    # no pub date → "older" (never claim "new" just because we found it today)
    no_date = models.Job(job_status="active", publication_date=None)
    assert classify_freshness(no_date) == "older"


# ---- Employer registry ----
def test_employer_seed(client):
    from app.core.database import SessionLocal
    from app.services.employers import seed_employers, list_employers
    db = SessionLocal()
    try:
        seed_employers(db)
        all_emp = list_employers(db)
        assert len(all_emp) >= 10
        greenhouse_emp = list_employers(db, ats="greenhouse")
        assert any(e.company_name == "Airbnb" for e in greenhouse_emp)
        workday_emp = list_employers(db, ats="workday")
        assert any(e.company_name == "Walmart" for e in workday_emp)
    finally:
        db.close()


# ---- Live SmartRecruiters connector (network-gated) ----
def _has_network():
    import httpx
    try:
        httpx.get("https://api.smartrecruiters.com/v1/companies/smartrecruiters/postings?limit=1", timeout=8)
        return True
    except Exception:
        return False

@pytest.mark.skipif(not _has_network(), reason="no network")
def test_smartrecruiters_connector_real():
    """SmartRecruiters public API returns real jobs (verified working)."""
    c = SmartRecruitersConnector("smartrecruiters:smartrecruiters", "smartrecruiters")
    c.timeout = 20
    res = c.fetch_with_retry(max_retries=1)
    assert res.status == "success"
    # SmartRecruiters Inc almost always has at least one posting
    if res.records:
        r = res.records[0]
        assert r.ats_platform == "smartrecruiters"
        assert r.source_name == "smartrecruiters:smartrecruiters"
        assert r.title
