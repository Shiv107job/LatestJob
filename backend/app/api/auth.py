"""Auth router: register, login, me."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from ..core.database import get_db
from ..core.security import hash_password, verify_password, create_access_token
from ..core.ratelimit import rate_limit
from .. import models, schemas
from .deps import get_current_user

router = APIRouter(prefix="/auth", tags=["auth"])

# Brute-force / credential-stuffing protection: 5 registrations and 10 login
# attempts per minute per client IP. In-memory sliding window (see core/ratelimit.py).
# For multi-instance deployments, back this with Redis.
_router_dep = Depends(rate_limit(max_calls=5, window_seconds=60, prefix="authreg"))
_login_dep = Depends(rate_limit(max_calls=10, window_seconds=60, prefix="authlogin"))


@router.post("/register", response_model=schemas.TokenOut, status_code=201,
             dependencies=[_router_dep])
def register(body: schemas.UserCreate, db: Session = Depends(get_db)):
    exists = db.query(models.User).filter(models.User.email == body.email.lower()).first()
    if exists:
        raise HTTPException(status_code=400, detail="Email already registered")
    user = models.User(email=body.email.lower(), password_hash=hash_password(body.password))
    db.add(user); db.flush()
    # create empty profile + default settings
    profile = models.CandidateProfile(user_id=user.id, full_name=body.full_name, email=body.email.lower())
    settings = models.UserSettings(user_id=user.id, target_titles=[], target_locations=[])
    db.add(profile); db.add(settings); db.commit()
    db.refresh(user)
    token = create_access_token(sub=str(user.id))
    return schemas.TokenOut(access_token=token, user=schemas.UserOut(
        id=user.id, email=user.email, full_name=(profile.full_name if profile else None),
        is_active=user.is_active))


@router.post("/login", response_model=schemas.TokenOut, dependencies=[_login_dep])
def login(body: schemas.UserLogin, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == body.email.lower()).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = create_access_token(sub=str(user.id))
    full_name = user.profile.full_name if user.profile else None
    return schemas.TokenOut(access_token=token, user=schemas.UserOut(
        id=user.id, email=user.email, full_name=full_name, is_active=user.is_active))


@router.get("/me", response_model=schemas.UserOut)
def me(user: models.User = Depends(get_current_user)):
    full_name = user.profile.full_name if user.profile else None
    return schemas.UserOut(id=user.id, email=user.email, full_name=full_name, is_active=user.is_active)
