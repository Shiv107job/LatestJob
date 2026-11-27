"""Analytics + Activity routers. All metrics computed from real records — never fabricated."""
from datetime import timedelta
from collections import Counter
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import func
from ..core.database import get_db
from ..core.timeutil import utcnow
from .. import models, schemas
from .deps import get_current_user

analytics_router = APIRouter(prefix="/analytics", tags=["analytics"])
activity_router = APIRouter(prefix="/activity", tags=["activity"])


@analytics_router.get("/overview", response_model=schemas.AnalyticsOverview)
def overview(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    today_start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    new_today = db.query(models.Job).filter(models.Job.discovered_at >= today_start).count()
    # matching jobs = jobs with match_score >= user's min, for this user
    min_score = 70
    if user.settings:
        min_score = user.settings.min_match_score
    matching = db.query(models.JobMatch).filter(
        models.JobMatch.user_id == user.id, models.JobMatch.match_score >= min_score).count()
    apps = db.query(models.Application).filter(models.Application.user_id == user.id)
    submitted = apps.filter(models.Application.application_status.in_(["applied", "interview"])).count()
    interviews = apps.filter(models.Application.application_status == "interview").count()
    # funnel
    statuses = ["saved", "ready", "applied", "interview", "rejected"]
    funnel = {}
    for st in statuses:
        funnel[st] = apps.filter(models.Application.application_status == st).count()
    # source performance
    src_rows = db.query(models.JobSource).all()
    source_perf = []
    for src in src_rows:
        count = db.query(models.Job).filter(models.Job.source_name == src.source_name).count()
        source_perf.append({"source": src.source_name, "jobs": count,
                            "health": src.health_status, "enabled": src.enabled,
                            "last_run": src.last_successful_run})
    return schemas.AnalyticsOverview(
        new_jobs_today=new_today, matching_jobs=matching,
        applications_submitted=submitted, interviews=interviews,
        funnel=funnel, source_performance=source_perf)


@analytics_router.get("/application-funnel")
def funnel(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    apps = db.query(models.Application).filter(models.Application.user_id == user.id).all()
    c = Counter(a.application_status for a in apps)
    return {"funnel": dict(c), "total": len(apps)}


@analytics_router.get("/job-discovery")
def job_discovery(days: int = Query(7, ge=1, le=90),
                  user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    cutoff = utcnow() - timedelta(days=days)
    rows = db.query(models.Job.discovered_at, func.count(models.Job.id))\
        .filter(models.Job.discovered_at >= cutoff)\
        .group_by(func.date(models.Job.discovered_at)).all()
    return {"by_day": [{"date": str(r[0].date()), "count": r[1]} for r in rows], "days": days}


@analytics_router.get("/application-velocity")
def velocity(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    apps = db.query(models.Application).filter(models.Application.user_id == user.id).all()
    return {"total": len(apps),
            "submitted": sum(1 for a in apps if a.application_status == "applied"),
            "interviews": sum(1 for a in apps if a.application_status == "interview"),
            "rejected": sum(1 for a in apps if a.application_status == "rejected")}


@analytics_router.get("/source-performance")
def source_perf(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(models.JobSource).all()
    out = []
    for src in rows:
        count = db.query(models.Job).filter(models.Job.source_name == src.source_name).count()
        out.append({"source": src.source_name, "jobs": count, "health": src.health_status,
                    "enabled": src.enabled, "last_run": src.last_successful_run,
                    "last_error": src.last_error})
    return {"sources": out}


@activity_router.get("", response_model=list[schemas.ActivityOut])
def list_activity(limit: int = Query(20, ge=1, le=100),
                  user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(models.ActivityEvent).filter(models.ActivityEvent.user_id == user.id)\
        .order_by(models.ActivityEvent.created_at.desc()).limit(limit).all()
    return [schemas.ActivityOut(id=e.id, event_type=e.event_type, message=e.message,
                                created_at=e.created_at) for e in rows]


@activity_router.get("/stream")
def stream(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Simplified stream endpoint: returns the latest events as a JSON array.
    (A full SSE stream is available via the /activity/sse route added in main.py.)"""
    rows = db.query(models.ActivityEvent).filter(models.ActivityEvent.user_id == user.id)\
        .order_by(models.ActivityEvent.created_at.desc()).limit(10).all()
    return {"events": [{"id": e.id, "event_type": e.event_type, "message": e.message,
                        "created_at": e.created_at.isoformat()} for e in rows]}
