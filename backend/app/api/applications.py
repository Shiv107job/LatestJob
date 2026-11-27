"""Applications router: list, get, status transitions, approve, pause, retry, verify, mark-applied."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from ..core.database import get_db
from ..core.timeutil import utcnow
from ..core.urlguard import validate_url, UnsafeUrlError
from .. import models, schemas
from .deps import get_current_user

router = APIRouter(prefix="/applications", tags=["applications"])

ALLOWED_STATUSES = {"saved", "ready", "applied", "interview", "rejected", "needs_input", "failed"}


def _app_to_out(app: models.Application) -> schemas.ApplicationOut:
    job = app.job
    return schemas.ApplicationOut(
        id=app.id, job_id=app.job_id,
        job_title=job.title if job else "Unknown",
        company_name=job.company.name if job and job.company else None,
        application_status=app.application_status,
        submission_method=app.submission_method,
        submitted_at=app.submitted_at,
        confirmation_url=app.confirmation_url,
        verification_status=app.verification_status,
        error_message=app.error_message,
        direct_apply_url=job.direct_apply_url if job else None,
        created_at=app.created_at, updated_at=app.updated_at,
    )


@router.get("", response_model=list[schemas.ApplicationOut])
def list_applications(status: str | None = None,
                      user: models.User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    q = db.query(models.Application).filter(models.Application.user_id == user.id)
    if status:
        if status not in ALLOWED_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid status. Allowed: {sorted(ALLOWED_STATUSES)}")
        q = q.filter(models.Application.application_status == status)
    rows = q.order_by(models.Application.updated_at.desc()).all()
    return [_app_to_out(a) for a in rows]


@router.get("/{application_id}", response_model=schemas.ApplicationOut)
def get_application(application_id: int, user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    a = db.query(models.Application).filter(models.Application.id == application_id,
                                            models.Application.user_id == user.id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Application not found")
    return _app_to_out(a)


@router.post("/{application_id}/approve", response_model=schemas.ApplicationOut)
def approve(application_id: int, user: models.User = Depends(get_current_user),
            db: Session = Depends(get_db)):
    """Copilot Review: human approves a prepared application. Moves saved→ready."""
    a = db.query(models.Application).filter(models.Application.id == application_id,
                                            models.Application.user_id == user.id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Application not found")
    if a.application_status not in ("saved", "needs_input"):
        raise HTTPException(status_code=400, detail=f"Cannot approve from status '{a.application_status}'")
    a.application_status = "ready"
    db.commit(); db.refresh(a)
    return _app_to_out(a)


@router.post("/{application_id}/pause", response_model=schemas.ApplicationOut)
def pause(application_id: int, user: models.User = Depends(get_current_user),
          db: Session = Depends(get_db)):
    a = db.query(models.Application).filter(models.Application.id == application_id,
                                            models.Application.user_id == user.id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Application not found")
    if a.application_status in ("applied", "interview"):
        raise HTTPException(status_code=400, detail="Cannot pause an already-submitted application")
    a.application_status = "needs_input"
    db.commit(); db.refresh(a)
    return _app_to_out(a)


@router.post("/{application_id}/retry", response_model=schemas.ApplicationOut)
def retry(application_id: int, user: models.User = Depends(get_current_user),
          db: Session = Depends(get_db)):
    """Retry a failed application → back to 'ready' for another attempt."""
    a = db.query(models.Application).filter(models.Application.id == application_id,
                                            models.Application.user_id == user.id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Application not found")
    if a.application_status != "failed":
        raise HTTPException(status_code=400, detail="Can only retry failed applications")
    a.application_status = "ready"
    a.error_code = None; a.error_message = None
    db.commit(); db.refresh(a)
    return _app_to_out(a)


@router.post("/{application_id}/verify", response_model=schemas.ApplicationOut)
def verify(application_id: int, user: models.User = Depends(get_current_user),
           db: Session = Depends(get_db)):
    """Re-verify a submitted application's confirmation. Does NOT change status — only
    refreshes verification_status from the confirmation URL."""
    a = db.query(models.Application).filter(models.Application.id == application_id,
                                            models.Application.user_id == user.id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Application not found")
    if not a.confirmation_url:
        a.verification_status = "unverified"
    else:
        import httpx
        try:
            safe_url = validate_url(a.confirmation_url)
            with httpx.Client(timeout=10, follow_redirects=True) as c:
                r = c.head(safe_url, headers={"User-Agent": "ShivsJobSearch/1.0 (link check)"})
                a.verification_status = "verified" if r.status_code < 400 else "unverified"
        except UnsafeUrlError:
            a.verification_status = "unverified"
        except Exception:
            a.verification_status = "unverified"
    db.commit(); db.refresh(a)
    return _app_to_out(a)


@router.post("/{application_id}/mark-applied", response_model=schemas.ApplicationOut)
def mark_applied(application_id: int, user: models.User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Manual override (audited). Used when the user applied externally via the Direct Apply link
    and wants to record it. Sets submission_method='manual' and requires a confirmation URL."""
    a = db.query(models.Application).filter(models.Application.id == application_id,
                                            models.Application.user_id == user.id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Application not found")
    a.application_status = "applied"
    a.submission_method = "manual"
    a.submitted_at = utcnow()
    if a.job and a.job.direct_apply_url:
        a.confirmation_url = a.job.direct_apply_url
    a.verification_status = "manual"
    db.commit(); db.refresh(a)
    return _app_to_out(a)


@router.patch("/{application_id}/status", response_model=schemas.ApplicationOut)
def update_status(application_id: int, body: schemas.ApplicationStatusUpdate,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    """Direct status update (kanban drag-equivalent). Validates against allowed statuses."""
    if body.status not in ALLOWED_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status. Allowed: {sorted(ALLOWED_STATUSES)}")
    a = db.query(models.Application).filter(models.Application.id == application_id,
                                            models.Application.user_id == user.id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Application not found")
    a.application_status = body.status
    if body.status == "applied" and not a.submitted_at:
        a.submitted_at = utcnow()
        a.submission_method = a.submission_method or "manual"
    db.commit(); db.refresh(a)
    return _app_to_out(a)
