"""Jobs router: list, get, search, verify, match, tailor (stub), queue (save), reject."""
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_
from ..core.database import get_db
from ..core.timeutil import utcnow
from ..core.urlguard import validate_url, UnsafeUrlError
from .. import models, schemas
from .deps import get_current_user

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _job_to_out(job: models.Job, match: models.JobMatch | None = None) -> schemas.JobOut:
    return schemas.JobOut(
        id=job.id, title=job.title,
        company_name=job.company.name if job.company else None,
        location=job.location, workplace_type=job.workplace_type,
        employment_type=job.employment_type,
        description=(job.description or "")[:2000],
        publication_date=job.publication_date,
        publication_date_confidence=job.publication_date_confidence,
        discovered_at=job.discovered_at, source_name=job.source_name,
        original_url=job.original_url, direct_apply_url=job.direct_apply_url,
        url_status=job.url_status, job_status=job.job_status,
        match_score=match.match_score if match else None,
        matching_skills=match.matching_skills if match else [],
        missing_skills=match.missing_skills if match else [],
        recovery_status=job.recovery_status or "directly_verified",
        recovery_source=job.recovery_source,
        freshness_class=job.freshness_class or "older",
        ats_platform=job.company.ats_platform if job.company else None,
        source_count=len(job.source_references) if job.source_references else 1,
        link_kind=(job.source_references[0].link_kind if job.source_references else "ats_apply"),
    )


@router.get("", response_model=list[schemas.JobOut])
def list_jobs(q: str | None = Query(None),
              work_type: str | None = Query(None),
              min_match: int = Query(0, ge=0, le=99),
              max_age_days: int | None = Query(None),
              limit: int = Query(50, ge=1, le=200),
              offset: int = Query(0, ge=0),
              user: models.User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    query = db.query(models.Job).filter(models.Job.job_status == "active")
    if q:
        like = f"%{q.lower()}%"
        query = query.filter(or_(
            models.Job.normalized_title.contains(like),
            models.Job.description.ilike(f"%{q}%"),
        ))
    if work_type:
        query = query.filter(models.Job.workplace_type == work_type)
    if max_age_days:
        cutoff = utcnow() - timedelta(days=max_age_days)
        query = query.filter(models.Job.discovered_at >= cutoff)
    jobs = query.order_by(models.Job.discovered_at.desc()).offset(offset).limit(limit).all()
    # attach this user's match scores
    job_ids = [j.id for j in jobs]
    matches = {m.job_id: m for m in db.query(models.JobMatch).filter(
        models.JobMatch.user_id == user.id, models.JobMatch.job_id.in_(job_ids)).all()} if job_ids else {}
    out = []
    for j in jobs:
        m = matches.get(j.id)
        score = m.match_score if m else 0.0
        if score >= min_match:
            out.append(_job_to_out(j, m))
    return out


@router.get("/{job_id}", response_model=schemas.JobOut)
def get_job(job_id: int, user: models.User = Depends(get_current_user),
            db: Session = Depends(get_db)):
    job = db.get(models.Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    match = db.query(models.JobMatch).filter(
        models.JobMatch.job_id == job_id, models.JobMatch.user_id == user.id).first()
    return _job_to_out(job, match)


@router.post("/search", response_model=list[schemas.JobOut])
def search_jobs(params: schemas.JobSearchParams,
                user: models.User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    # reuse list logic
    return list_jobs(q=params.q, work_type=params.work_type, min_match=params.min_match,
                     max_age_days=params.max_age_days, limit=params.limit,
                     offset=params.offset, user=user, db=db)


@router.post("/{job_id}/match", response_model=schemas.MessageOut)
def match_job(job_id: int, user: models.User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    """Force re-compute of match score for this job vs the user's resume."""
    from ..services.discovery import score_jobs_for_user
    job = db.get(models.Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    # score just this one
    from ..matching.engine import score_match
    master = db.query(models.Resume).filter(
        models.Resume.user_id == user.id, models.Resume.is_master == True).first()
    if not master:
        raise HTTPException(status_code=400, detail="Upload a resume first to compute match scores")
    resume_skills = (master.structured_data or {}).get("skills", []) or []
    us = user.settings
    us_dict = {"target_titles": us.target_titles or [], "remote_ok": us.remote_ok,
               "hybrid_ok": us.hybrid_ok, "onsite_ok": us.onsite_ok} if us else {}
    result = score_match(resume_skills, job.title, job.description, job.location,
                         job.workplace_type, us_dict)
    existing = db.query(models.JobMatch).filter(
        models.JobMatch.job_id == job_id, models.JobMatch.user_id == user.id).first()
    if existing:
        existing.match_score = result["match_score"]
        existing.matching_skills = result["matching_skills"]
        existing.missing_skills = result["missing_skills"]
        existing.explanation = result["explanation"]
    else:
        db.add(models.JobMatch(job_id=job_id, user_id=user.id, **result))
    db.commit()
    return schemas.MessageOut(message=f"Match score: {result['match_score']}%", detail=result)


@router.post("/{job_id}/queue", response_model=schemas.MessageOut)
def queue_job(job_id: int, user: models.User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    """Save a job to the application queue (status 'saved'). The UNIQUE(user, job)
    constraint prevents duplicates."""
    job = db.get(models.Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    existing = db.query(models.Application).filter(
        models.Application.user_id == user.id, models.Application.job_id == job_id).first()
    if existing:
        return schemas.MessageOut(message="Already in your queue", detail={"status": existing.application_status})
    app = models.Application(user_id=user.id, job_id=job_id, application_status="saved")
    db.add(app); db.commit()
    return schemas.MessageOut(message="Saved to queue")


@router.post("/{job_id}/reject", response_model=schemas.MessageOut)
def reject_job(job_id: int, user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    job = db.get(models.Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    # record as a rejected application (also dedup-safe)
    existing = db.query(models.Application).filter(
        models.Application.user_id == user.id, models.Application.job_id == job_id).first()
    if existing:
        existing.application_status = "rejected"
    else:
        db.add(models.Application(user_id=user.id, job_id=job_id, application_status="rejected"))
    db.commit()
    return schemas.MessageOut(message="Job rejected")


@router.post("/{job_id}/verify", response_model=schemas.MessageOut)
def verify_job(job_id: int, user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    """Re-verify the direct-apply URL is reachable. Returns url_status.

    The URL originates from job data (connector-scraped apply URLs), so it is treated
    as untrusted input: it must pass the SSRF guard (http/https only, host resolves to
    a PUBLIC address — loopback/private/link-local/metadata IPs are refused) before any
    outbound request is made. This stops a compromised source from abusing the server as
    a proxy to internal services (e.g. the cloud metadata endpoint)."""
    import httpx
    job = db.get(models.Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    url = job.direct_apply_url or job.original_url
    status_str = "unverified"
    if url:
        try:
            safe_url = validate_url(url)
        except UnsafeUrlError as e:
            # Refuse to fetch, but do not leak why to the client; mark unverified.
            job.url_status = "unverified"
            db.commit()
            return schemas.MessageOut(message="URL status: unverified",
                                      detail={"url": url, "reason": "blocked by SSRF guard"})
        try:
            with httpx.Client(timeout=10, follow_redirects=True) as c:
                r = c.head(safe_url, headers={"User-Agent": "ShivsJobSearch/1.0 (link check)"})
                if r.status_code < 400:
                    status_str = "verified"
                    job.last_verified_at = utcnow()
                else:
                    status_str = "expired"
        except Exception:
            status_str = "unverified"
    job.url_status = status_str
    db.commit()
    return schemas.MessageOut(message=f"URL status: {status_str}", detail={"url": url})


@router.post("/{job_id}/tailor", response_model=schemas.MessageOut)
def tailor_job(job_id: int, user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    """Tailor the user's master resume for this job. Produces a resume_version record
    (placeholder for the AI tailoring service — currently copies the master text)."""
    job = db.get(models.Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    master = db.query(models.Resume).filter(
        models.Resume.user_id == user.id, models.Resume.is_master == True).first()
    if not master:
        raise HTTPException(status_code=400, detail="Upload a master resume first")
    existing = db.query(models.ResumeVersion).filter(
        models.ResumeVersion.resume_id == master.id, models.ResumeVersion.job_id == job_id).first()
    if existing:
        return schemas.MessageOut(message="Tailored version already exists",
                                   detail={"version_id": existing.id})
    v = models.ResumeVersion(resume_id=master.id, job_id=job_id,
                             tailored_file_path=master.file_path,
                             changes_json={"note": "Tailored draft created (placeholder)"})
    db.add(v); db.commit()
    return schemas.MessageOut(message="Tailored resume version created", detail={"version_id": v.id})
