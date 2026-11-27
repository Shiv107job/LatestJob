"""Discovery service: pull jobs from connectors, deduplicate, persist, and score matches
against each user's master resume. A single source failure never stops the cycle.

Discovery is driven by the source registry (services.registry), which respects
per-source refresh intervals and retry/backoff. Each record runs through the
multi-source recovery pipeline (services.recovery)."""
from __future__ import annotations
import hashlib, logging
from datetime import timedelta
from sqlalchemy.orm import Session
from .. import models
from ..connectors.sources import discover_all, JobRecord
from ..core.config import GREENHOUSE_BOARDS, LEVER_BOARDS
from ..core.timeutil import utcnow
from ..matching.engine import score_match

log = logging.getLogger("shivs.discovery")


def _desc_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()[:32]


def _norm_company(name: str) -> str:
    return (name or "").strip().lower()


def _get_or_create_company(db: Session, name: str, ats_platform: str, career_url: str | None) -> models.Company:
    norm = _norm_company(name)
    c = db.query(models.Company).filter(models.Company.normalized_name == norm).first()
    if c is None:
        c = models.Company(name=name, normalized_name=norm, ats_platform=ats_platform,
                           career_url=career_url, verification_status="unverified")
        db.add(c); db.flush()
    return c


def _normalize_title(title: str) -> str:
    return (title or "").strip().lower()


def persist_jobs(db: Session, records: list[JobRecord]) -> dict:
    """Insert new jobs, update changed ones. Deduplicate by (source_name, source_job_id).
    Returns {new, updated, skipped}."""
    new = updated = skipped = 0
    for rec in records:
        existing = db.query(models.Job).filter(
            models.Job.source_name == rec.source_name,
            models.Job.source_job_id == rec.source_job_id,
        ).first()
        dhash = _desc_hash(rec.description)
        if existing:
            # update changed fields
            changed = False
            if existing.description_hash != dhash:
                existing.description = rec.description
                existing.description_hash = dhash
                changed = True
            if existing.title != rec.title:
                existing.title = rec.title; existing.normalized_title = _normalize_title(rec.title); changed = True
            if existing.direct_apply_url != rec.direct_apply_url:
                existing.direct_apply_url = rec.direct_apply_url; changed = True
            if changed:
                existing.last_verified_at = utcnow()
                updated += 1
            else:
                skipped += 1
        else:
            company = _get_or_create_company(db, rec.company_name, rec.ats_platform, None)
            job = models.Job(
                company_id=company.id,
                title=rec.title,
                normalized_title=_normalize_title(rec.title),
                description=rec.description,
                location=rec.location,
                workplace_type=rec.workplace_type,
                employment_type=rec.employment_type,
                salary_min=rec.salary_min,
                salary_max=rec.salary_max,
                currency=rec.currency,
                publication_date=rec.publication_date,
                publication_date_confidence=rec.publication_date_confidence,
                discovered_at=utcnow(),
                last_verified_at=utcnow(),
                source_name=rec.source_name,
                source_job_id=rec.source_job_id,
                original_url=rec.original_url,
                direct_apply_url=rec.direct_apply_url,
                url_status="verified" if rec.direct_apply_url else "unverified",
                job_status="active",
                description_hash=dhash,
            )
            db.add(job); db.flush()
            new += 1
    db.commit()
    return {"new": new, "updated": updated, "skipped": skipped}


def score_jobs_for_user(db: Session, user_id: int, limit_per_run: int = 200) -> int:
    """Compute (or refresh) match scores for the most recent active jobs against the
    user's master resume. Returns the number of matches scored."""
    user = db.get(models.User, user_id)
    if not user:
        return 0
    # find master resume
    master = db.query(models.Resume).filter(
        models.Resume.user_id == user_id, models.Resume.is_master == True
    ).first() or db.query(models.Resume).filter(models.Resume.user_id == user_id).first()
    if not master or not master.structured_data:
        return 0
    resume_skills = (master.structured_data or {}).get("skills", []) or []

    settings = user.settings
    us_dict = {}
    if settings:
        us_dict = {
            "target_titles": settings.target_titles or [],
            "remote_ok": settings.remote_ok, "hybrid_ok": settings.hybrid_ok,
            "onsite_ok": settings.onsite_ok,
        }

    # score the most recent N active jobs that aren't already scored for this user
    recent_jobs = db.query(models.Job).filter(
        models.Job.job_status == "active"
    ).order_by(models.Job.discovered_at.desc()).limit(limit_per_run).all()

    scored = 0
    for job in recent_jobs:
        existing_match = db.query(models.JobMatch).filter(
            models.JobMatch.job_id == job.id, models.JobMatch.user_id == user_id
        ).first()
        # re-score if the job changed (description_hash differs) or never scored
        result = score_match(
            resume_skills=resume_skills,
            job_title=job.title,
            job_description=job.description,
            job_location=job.location,
            workplace_type=job.workplace_type,
            user_settings=us_dict,
        )
        if existing_match:
            existing_match.match_score = result["match_score"]
            existing_match.matching_skills = result["matching_skills"]
            existing_match.missing_skills = result["missing_skills"]
            existing_match.explanation = result["explanation"]
        else:
            m = models.JobMatch(
                job_id=job.id, user_id=user_id,
                match_score=result["match_score"],
                matching_skills=result["matching_skills"],
                missing_skills=result["missing_skills"],
                explanation=result["explanation"],
            )
            db.add(m)
        scored += 1
    db.commit()
    return scored


def log_activity(db: Session, user_id: int, event_type: str, message: str,
                 entity_type: str | None = None, entity_id: int | None = None,
                 metadata: dict | None = None):
    evt = models.ActivityEvent(
        user_id=user_id, event_type=event_type, entity_type=entity_type,
        entity_id=entity_id, message=message, metadata_json=metadata,
    )
    db.add(evt); db.commit()


def run_discovery_cycle(db: Session, user_id: int | None = None) -> dict:
    """One discovery cycle, driven by the source registry + recovery pipeline.

    Steps:
      1. run only ELIGIBLE sources (rate-limit aware — a 1h source isn't hit every minute)
      2. each record goes through the recovery pipeline (normalize → dedup → recover → save)
      3. detect expired jobs (not seen in N days)
      4. recompute freshness classification
      5. score matches for users

    A failure in one source never stops the others (registry.run_eligible_sources guards this)."""
    from .registry import run_eligible_sources
    from .recovery import recovery_pipeline, classify_freshness

    result = run_eligible_sources(db)
    records = result["records"]
    errors = result["errors"]
    sources_run = result["sources_run"]

    # run each record through the recovery pipeline (dedup + recover + save)
    new = updated = skipped = 0
    canonical_ids = set()
    for record in records:
        try:
            job = recovery_pipeline(db, record)
            if job.id not in canonical_ids:
                if job.last_crawled_at and (utcnow() - job.last_crawled_at).total_seconds() < 30:
                    new += 1
                else:
                    updated += 1
                canonical_ids.add(job.id)
            else:
                skipped += 1
        except Exception as e:
            log.warning("recovery pipeline failed for %s/%s: %s",
                        record.source_name, record.source_job_id, e)

    # detect expired jobs: active jobs not seen in 14 days → expired
    expiry_cutoff = utcnow() - timedelta(days=14)
    stale = db.query(models.Job).filter(
        models.Job.job_status == "active",
        models.Job.last_verified_at < expiry_cutoff,
    ).all()
    expired_count = 0
    for j in stale:
        j.job_status = "expired"
        j.freshness_class = "expired"
        expired_count += 1
    if expired_count:
        db.commit()

    # recompute freshness for active jobs lacking a classification
    unclassified = db.query(models.Job).filter(
        models.Job.job_status == "active",
        models.Job.freshness_class.in_(["older", None]),
    ).limit(500).all()
    for j in unclassified:
        j.freshness_class = classify_freshness(j)
    db.commit()

    stats = {"new": new, "updated": updated, "skipped": skipped,
             "expired": expired_count, "sources_run": sources_run,
             "sources_eligible": result["sources_eligible"]}

    # score matches for users
    user_ids = [user_id] if user_id else [u.id for u in db.query(models.User).all()]
    total_scored = 0
    for uid in user_ids:
        total_scored += score_jobs_for_user(db, uid)

    # log a run per user
    for uid in user_ids:
        settings = db.query(models.UserSettings).filter(models.UserSettings.user_id == uid).first()
        run = models.AutomationRun(
            user_id=uid, run_type="discovery",
            mode=settings.automation_mode if settings else "search",
            status="completed",
            started_at=utcnow() - timedelta(seconds=5),
            completed_at=utcnow(),
            jobs_discovered=new, jobs_qualified=total_scored,
            applications_submitted=0, failures=len(errors),
            error_summary="; ".join(f"{k}: {v[:80]}" for k, v in errors.items()) if errors else None,
        )
        db.add(run)
        if new > 0 or sources_run > 0:
            log_activity(db, uid, "discovery",
                         f"Searched {sources_run} source(s); +{new} new, ~{updated} updated, "
                         f"{expired_count} expired; scored {total_scored} match(es).",
                         metadata=stats)
    db.commit()

    return {**stats, "scored": total_scored, "errors": errors}
