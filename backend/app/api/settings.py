"""Settings router."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from ..core.database import get_db
from .. import models, schemas
from .deps import get_current_user

router = APIRouter(prefix="/settings", tags=["settings"])


def _get_or_create(db, user_id) -> models.UserSettings:
    s = db.query(models.UserSettings).filter(models.UserSettings.user_id == user_id).first()
    if not s:
        s = models.UserSettings(user_id=user_id, target_titles=[], target_locations=[])
        db.add(s); db.commit(); db.refresh(s)
    return s


def _to_out(s: models.UserSettings) -> schemas.SettingsOut:
    return schemas.SettingsOut(
        target_titles=s.target_titles or [], target_locations=s.target_locations or [],
        remote_ok=s.remote_ok, hybrid_ok=s.hybrid_ok, onsite_ok=s.onsite_ok,
        min_match_score=s.min_match_score, min_salary=s.min_salary,
        max_job_age_days=s.max_job_age_days, employment_type=s.employment_type,
        seniority=s.seniority, automation_mode=s.automation_mode,
        daily_application_limit=s.daily_application_limit,
        max_apps_per_company=s.max_apps_per_company,
        approval_required=s.approval_required, stop_on_uncertain=s.stop_on_uncertain,
        work_authorization=s.work_authorization, auth_expiration=s.auth_expiration,
        sponsorship_required=s.sponsorship_required, relocation=s.relocation,
        automation_on=s.automation_on,
    )


@router.get("", response_model=schemas.SettingsOut)
def get_settings(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _to_out(_get_or_create(db, user.id))


@router.put("", response_model=schemas.SettingsOut)
def update_settings(body: schemas.SettingsUpdate,
                    user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    s = _get_or_create(db, user.id)
    data = body.model_dump(exclude_unset=True)
    for k, v in data.items():
        if hasattr(s, k) and v is not None:
            setattr(s, k, v)
    db.commit(); db.refresh(s)
    return _to_out(s)


@router.get("/search-preferences", response_model=dict)
def get_search_prefs(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = _get_or_create(db, user.id)
    return {"target_titles": s.target_titles, "target_locations": s.target_locations,
            "remote_ok": s.remote_ok, "hybrid_ok": s.hybrid_ok, "onsite_ok": s.onsite_ok,
            "min_match_score": s.min_match_score, "min_salary": s.min_salary,
            "max_job_age_days": s.max_job_age_days, "employment_type": s.employment_type,
            "seniority": s.seniority}


@router.put("/search-preferences", response_model=schemas.SettingsOut)
def update_search_prefs(body: schemas.SettingsUpdate,
                        user: models.User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    return update_settings(body, user, db)


@router.get("/application-preferences", response_model=dict)
def get_app_prefs(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = _get_or_create(db, user.id)
    return {"automation_mode": s.automation_mode,
            "daily_application_limit": s.daily_application_limit,
            "max_apps_per_company": s.max_apps_per_company,
            "approval_required": s.approval_required,
            "stop_on_uncertain": s.stop_on_uncertain}


@router.put("/application-preferences", response_model=schemas.SettingsOut)
def update_app_prefs(body: schemas.SettingsUpdate,
                     user: models.User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    return update_settings(body, user, db)
