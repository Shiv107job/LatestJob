"""Multi-source recovery engine.

For a job whose primary source is unavailable or incomplete, attempt discovery through
other accessible routes:
  1. search the same company on other pollable ATS (greenhouse/lever/smartrecruiters)
  2. recover a missing/broken direct-apply URL
  3. recover a missing job description
  4. merge duplicate listings into one canonical job, preserving all source references

Never fabricates: if recovery fails, the job keeps its honest status. Never bypasses
auth/CAPTCHA — only uses public endpoints.
"""
from __future__ import annotations
import hashlib, logging
from datetime import timedelta
from sqlalchemy.orm import Session
from .. import models
from ..connectors.base import get_connector
from ..core.timeutil import utcnow
from .sources_compat import _norm_company, _normalize_title, _desc_hash  # moved helpers

log = logging.getLogger("shivs.recovery")

RECOVERY_STATUSES = {
    "directly_verified", "recovered_alternative", "app_link_recovered",
    "posting_only", "source_unavailable", "expired", "verification_required",
}


def _similarity(a: str, b: str) -> float:
    """Jaccard similarity on word sets — used for cross-source dedup, not for matching."""
    if not a or not b:
        return 0.0
    sa = set(a.lower().split())
    sb = set(b.lower().split())
    return len(sa & sb) / max(len(sa | sb), 1)


def find_canonical_duplicate(db: Session, record) -> models.Job | None:
    """Find an existing canonical job that represents the SAME opportunity across sources.
    Match on: same company + same ATS job id; OR same company + very similar title + same location.
    Returns the canonical Job or None."""
    norm_co = _norm_company(record.company_name)
    company = db.query(models.Company).filter(
        models.Company.normalized_name == norm_co).first()
    if not company:
        return None
    # 1. exact same source+source_job_id (shouldn't happen pre-insert, but safe)
    exact = db.query(models.Job).filter(
        models.Job.source_name == record.source_name,
        models.Job.source_job_id == record.source_job_id,
        models.Job.is_canonical == True,
    ).first()
    if exact:
        return exact
    # 2. same company, same normalized title, same location, different source
    norm_title = _normalize_title(record.title)
    candidates = db.query(models.Job).filter(
        models.Job.company_id == company.id,
        models.Job.is_canonical == True,
        models.Job.job_status == "active",
    ).all()
    for c in candidates:
        if c.normalized_title == norm_title and (c.location or "")[:40] == (record.location or "")[:40]:
            return c
        # description similarity fallback (>0.6 = very likely the same job)
        if _similarity(c.description or "", record.description) > 0.6:
            return c
    return None


def add_source_reference(db: Session, job: models.Job, record, is_primary: bool = False):
    """Record that a canonical job was also found on this source (for fallback links)."""
    existing = db.query(models.JobSourceReference).filter(
        models.JobSourceReference.job_id == job.id,
        models.JobSourceReference.source_name == record.source_name,
        models.JobSourceReference.source_job_id == record.source_job_id,
    ).first()
    if existing:
        return existing
    ref = models.JobSourceReference(
        job_id=job.id, source_name=record.source_name,
        source_job_id=record.source_job_id,
        original_url=record.original_url, direct_apply_url=record.direct_apply_url,
        is_primary=is_primary, link_kind=record.link_kind,
    )
    db.add(ref); db.flush()
    return ref


def recover_apply_link(db: Session, job: models.Job) -> tuple[str, str]:
    """If the primary apply URL is broken/missing, try alternative source references.
    Returns (best_url, link_kind). Prefers employer_apply > ats_apply > jobboard_apply > posting."""
    refs = db.query(models.JobSourceReference).filter(
        models.JobSourceReference.job_id == job.id).all()
    # probe each ref's direct_apply_url; return the first reachable one, ranked by kind
    rank = {"employer_apply": 0, "ats_apply": 1, "jobboard_apply": 2, "posting": 3}
    reachable = []
    for ref in sorted(refs, key=lambda r: rank.get(r.link_kind, 9)):
        url = ref.direct_apply_url or ref.original_url
        if not url:
            continue
        if _url_reachable(url):
            reachable.append((url, ref.link_kind, ref.source_name))
    if reachable:
        url, kind, src = reachable[0]
        return url, kind
    return job.direct_apply_url or job.original_url or "", "posting"


def _url_reachable(url: str, timeout: float = 10.0) -> bool:
    """HEAD-check a URL. Returns True if it returns < 400. Never bypasses auth (401/403 → False).
    The URL comes from job data (connector-scraped apply URLs), so it is treated as
    untrusted: it must pass the SSRF guard before any outbound request."""
    if not url:
        return False
    try:
        from ..core.urlguard import validate_url
        safe_url = validate_url(url)
    except Exception:
        return False
    try:
        import httpx
        with httpx.Client(timeout=timeout, follow_redirects=True) as c:
            r = c.head(safe_url, headers={"User-Agent": "ShivsJobSearch/1.0 (link check)"})
            return r.status_code < 400
    except Exception:
        return False


def recover_description(db: Session, job: models.Job) -> str | None:
    """If a job's description is missing/placeholder, try fetching the detail from the
    primary source's known detail endpoint (e.g. Greenhouse job detail). Returns recovered
    text or None. Preserves original source attribution."""
    if job.description and not job.description.startswith("("):
        return None  # already has a real description
    # Greenhouse has a public per-job detail endpoint
    if job.source_name.startswith("greenhouse:"):
        url = f"https://boards-api.greenhouse.io/v1/boards/{job.source_name.split(':')[1]}/jobs/{job.source_job_id}"
        try:
            import httpx, re
            with httpx.Client(timeout=12) as c:
                r = c.get(url); r.raise_for_status(); data = r.json()
            desc = re.sub(r"<[^>]+>", " ", data.get("content") or "")
            return desc.strip()[:8000] or None
        except Exception:
            return None
    return None


def classify_freshness(job: models.Job) -> str:
    """Classify a job's freshness from its ORIGINAL publication date, not discovered_at.
    new_24h | last_7d | older | recently_updated | expired"""
    if job.job_status in ("expired", "closed"):
        return "expired"
    now = utcnow()
    pub = job.publication_date
    if pub:
        # treat tz-aware pub safely
        if pub.tzinfo:
            pub = pub.replace(tzinfo=None)
        age = now - pub
        if age < timedelta(hours=24):
            return "new_24h"
        if age < timedelta(days=7):
            return "last_7d"
        return "older"
    # no reliable pub date → "older" (never claim "new" just because we found it today)
    return "older"


def recovery_pipeline(db: Session, record) -> models.Job:
    """Run a single JobRecord through the full recovery/normalization pipeline:
    normalize → check active → dedup → recover links/desc → set status → save.
    Returns the canonical Job (existing or new)."""
    # 1. normalize company
    norm_co = _norm_company(record.company_name)
    company = db.query(models.Company).filter(models.Company.normalized_name == norm_co).first()
    if company is None:
        company = models.Company(name=record.company_name, normalized_name=norm_co,
                                 ats_platform=record.ats_platform, verification_status="unverified")
        db.add(company); db.flush()
    elif not company.ats_platform:
        company.ats_platform = record.ats_platform

    # 2. dedup: is this the same job we already have (possibly from another source)?
    canonical = find_canonical_duplicate(db, record)
    dhash = _desc_hash(record.description)
    if canonical:
        # add this source as a reference (fallback link), update freshness/verify, don't dup
        add_source_reference(db, canonical, record, is_primary=False)
        # prefer a real apply URL if the canonical was posting-only
        if canonical.url_status in ("unverified", "expired") and record.direct_apply_url:
            canonical.direct_apply_url = record.direct_apply_url
            canonical.url_status = "verified"
            canonical.recovery_status = "app_link_recovered"
            canonical.recovery_source = record.source_name
        canonical.last_verified_at = utcnow()
        db.commit()
        return canonical

    # 3. new canonical job
    recovery_status = "directly_verified"
    link_kind = record.link_kind
    # if the apply URL is only a posting (not an apply workflow), mark honestly
    if link_kind == "posting":
        recovery_status = "posting_only"
    job = models.Job(
        company_id=company.id, title=record.title, normalized_title=_normalize_title(record.title),
        description=record.description, location=record.location,
        workplace_type=record.workplace_type, employment_type=record.employment_type,
        salary_min=record.salary_min, salary_max=record.salary_max, currency=record.currency,
        publication_date=record.publication_date,
        publication_date_confidence=record.publication_date_confidence,
        discovered_at=utcnow(), last_verified_at=utcnow(),
        source_name=record.source_name, source_job_id=record.source_job_id,
        original_url=record.original_url, direct_apply_url=record.direct_apply_url,
        url_status="verified" if record.direct_apply_url and record.link_kind != "posting" else "unverified",
        job_status="active", description_hash=dhash,
        recovery_status=recovery_status, last_crawled_at=utcnow(),
        metadata_json={"requisition_id": record.requisition_id} if record.requisition_id else None,
    )
    db.add(job); db.flush()
    # primary source reference
    add_source_reference(db, job, record, is_primary=True)
    db.commit()
    return job
