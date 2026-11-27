"""Automation router: status, start, pause, resume, stop, simulate."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from ..core.database import get_db
from .. import models, schemas
from .deps import get_current_user
from ..services import scheduler as sched

router = APIRouter(prefix="/automation", tags=["automation"])

MODES = {"search", "review", "auto"}


def _get_settings(db, user_id):
    s = db.query(models.UserSettings).filter(models.UserSettings.user_id == user_id).first()
    if not s:
        s = models.UserSettings(user_id=user_id, target_titles=[], target_locations=[])
        db.add(s); db.commit(); db.refresh(s)
    return s


@router.get("/status", response_model=schemas.AutomationStatus)
def status(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = _get_settings(db, user.id)
    last = sched.get_last_run() or {}
    total_discovered = db.query(models.Job).count()
    sources = db.query(models.JobSource).all()
    healthy = sum(1 for src in sources if src.health_status == "healthy")
    return schemas.AutomationStatus(
        automation_on=s.automation_on,
        mode=s.automation_mode,
        last_run_at=last.get("last_run_at"),
        next_run_in_seconds=last.get("next_run_in_seconds"),
        jobs_discovered_total=total_discovered,
        sources_healthy=healthy,
        sources_total=len(sources),
    )


@router.post("/start", response_model=schemas.AutomationStatus)
def start(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = _get_settings(db, user.id)
    s.automation_on = True
    db.commit()
    # Kick a discovery cycle in the BACKGROUND so the endpoint returns immediately.
    # Previously this called the synchronous trigger, which blocked the request for the
    # full cycle (minutes on a slow/no network). The frontend can poll /status + the
    # activity feed to see results land.
    try:
        sched.trigger_cycle_now_async()
    except Exception:
        pass
    return status(user, db)


@router.post("/pause", response_model=schemas.AutomationStatus)
def pause(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = _get_settings(db, user.id)
    s.automation_on = False
    db.commit()
    return status(user, db)


@router.post("/resume", response_model=schemas.AutomationStatus)
def resume(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = _get_settings(db, user.id)
    s.automation_on = True
    db.commit()
    try:
        sched.trigger_cycle_now_async()
    except Exception:
        pass
    return status(user, db)


@router.post("/stop", response_model=schemas.AutomationStatus)
def stop(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = _get_settings(db, user.id)
    s.automation_on = False
    db.commit()
    return status(user, db)


@router.post("/simulate", response_model=schemas.MessageOut)
def simulate(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Force an immediate discovery cycle for testing. Runs SYNCHRONOUSLY (this is an
    explicit 'run now and report the result' endpoint) against the real Greenhouse/Lever
    APIs (NOT mock data). Sources are fetched concurrently so it completes in ~seconds."""
    stats = sched.trigger_cycle_now()
    return schemas.MessageOut(message="Discovery cycle completed", detail=stats)


@router.post("/mode", response_model=schemas.AutomationStatus)
def set_mode(mode: str, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    if mode not in MODES:
        raise HTTPException(status_code=400, detail=f"Invalid mode. Allowed: {sorted(MODES)}")
    s = _get_settings(db, user.id)
    s.automation_mode = mode
    db.commit()
    return status(user, db)
