"""Source registry + employer career-page API router.

Exposes honest source coverage (no fake percentages), lets the user view/add sources
and employers, and manually trigger a source refresh."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from ..core.database import get_db
from .. import models, schemas
from .deps import get_current_user
from ..services import registry as reg_svc
from ..services import employers as emp_svc

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("/coverage")
def coverage(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Honest source-coverage summary for the dashboard."""
    return reg_svc.registry_summary(db)


@router.get("")
def list_sources(health: str | None = Query(None),
                 user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(models.JobSource).all()
    if health:
        rows = [s for s in rows if s.health_status == health]
    return {"sources": [reg_svc._source_dict(s) for s in rows]}


@router.post("")
def add_source(body: dict, user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    """Add a new source at runtime (no code change). Body: source_name, connector_type,
    source_type, endpoint, refresh_interval, config."""
    required = ["source_name", "connector_type"]
    for r in required:
        if not body.get(r):
            raise HTTPException(status_code=400, detail=f"Missing field: {r}")
    if body["connector_type"] not in {"greenhouse", "lever", "smartrecruiters", "ashby",
                                       "workday", "icims", "workable", "oracle_recruiting",
                                       "successfactors", "taleo"}:
        raise HTTPException(status_code=400, detail="Unknown connector_type")
    src = reg_svc.add_source(db, source_name=body["source_name"],
                            source_type=body.get("source_type", "ats"),
                            connector_type=body["connector_type"],
                            endpoint=body.get("endpoint"),
                            auth_required=body.get("auth_required", False),
                            refresh_interval=body.get("refresh_interval", 3600),
                            rate_limit_per_hour=body.get("rate_limit_per_hour", 600),
                            config=body.get("config", {}))
    return {"message": "Source added", "source": reg_svc._source_dict(src)}


@router.post("/{source_id}/refresh")
def refresh_source(source_id: int, user: models.User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """Force-refresh a single source now (ignores rate limit). Returns the result."""
    src = db.get(models.JobSource, source_id)
    if not src:
        raise HTTPException(status_code=404, detail="Source not found")
    # reset next_eligible_run so it's eligible immediately, then run
    src.next_eligible_run = None
    db.commit()
    res, records = reg_svc.run_source(db, src)
    # persist recovered records
    from ..services.recovery import recovery_pipeline
    new = 0
    for rec in records:
        try:
            recovery_pipeline(db, rec); new += 1
        except Exception:
            pass
    return {"status": res.status, "jobs_found": res.jobs_found, "persisted": new,
            "error": res.error, "duration_ms": res.duration_ms}


@router.patch("/{source_id}/toggle")
def toggle_source(source_id: int, enabled: bool = True,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    src = db.get(models.JobSource, source_id)
    if not src:
        raise HTTPException(status_code=404, detail="Source not found")
    if enabled and src.auth_required:
        raise HTTPException(status_code=400, detail="Cannot enable a source that requires authorization")
    src.enabled = enabled
    db.commit()
    return {"message": "updated", "source": reg_svc._source_dict(src)}


# ---- Employer career pages ----
@router.get("/employers")
def list_employers(ats: str | None = Query(None),
                   user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = emp_svc.list_employers(db, ats=ats)
    return {"employers": [{"id": e.id, "company_name": e.company_name,
                           "career_url": e.career_url, "detected_ats": e.detected_ats,
                           "fortune_rank": e.fortune_rank, "industry": e.industry,
                           "verified": e.verified, "auto_discovered": e.auto_discovered,
                           "last_checked_at": e.last_checked_at} for e in rows]}


@router.post("/employers")
def add_employer(body: dict, user: models.User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Add a new employer + auto-detect its ATS. If a pollable ATS is found, registers the source."""
    if not body.get("company_name") or not body.get("career_url"):
        raise HTTPException(status_code=400, detail="company_name and career_url required")
    page = emp_svc.add_employer(db, body["company_name"], body["career_url"],
                               industry=body.get("industry"), auto_detect=body.get("auto_detect", True))
    return {"message": "Employer added", "company_name": page.company_name,
            "detected_ats": page.detected_ats, "verified": page.verified,
            "source_registered": page.detected_ats in ("greenhouse", "lever", "smartrecruiters")}


@router.post("/seed")
def reseed(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Re-run the source + employer seeding (idempotent). Useful after config changes."""
    reg_svc.register_default_sources(db)
    emp_svc.seed_employers(db)
    return reg_svc.registry_summary(db)
