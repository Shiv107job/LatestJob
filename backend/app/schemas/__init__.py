"""Pydantic request/response schemas."""
from datetime import datetime
from typing import Optional, List, Any
from pydantic import BaseModel, EmailStr, Field, ConfigDict


# ---- Auth ----
class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6)
    full_name: Optional[str] = None

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class UserOut(BaseModel):
    id: int
    email: str
    full_name: Optional[str] = None
    is_active: bool
    model_config = ConfigDict(from_attributes=True)

class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---- Resume ----
class ResumeOut(BaseModel):
    id: int
    file_name: str
    file_type: Optional[str]
    is_master: bool
    created_at: datetime
    skills: List[str] = []
    has_parsed: bool
    model_config = ConfigDict(from_attributes=True)


# ---- Job ----
class JobOut(BaseModel):
    id: int
    title: str
    company_name: Optional[str]
    location: Optional[str]
    workplace_type: Optional[str]
    employment_type: Optional[str]
    description: Optional[str]
    publication_date: Optional[datetime]
    publication_date_confidence: Optional[str]
    discovered_at: datetime
    source_name: str
    original_url: Optional[str]
    direct_apply_url: Optional[str]
    url_status: str
    job_status: str
    match_score: Optional[float] = None
    matching_skills: List[str] = []
    missing_skills: List[str] = []
    # recovery + freshness
    recovery_status: str = "directly_verified"
    recovery_source: Optional[str] = None
    freshness_class: str = "older"
    ats_platform: Optional[str] = None
    source_count: int = 1
    link_kind: str = "ats_apply"
    model_config = ConfigDict(from_attributes=True)

class JobSearchParams(BaseModel):
    q: Optional[str] = None
    work_type: Optional[str] = None   # remote|hybrid|on-site
    min_match: int = 0
    max_age_days: Optional[int] = None
    limit: int = 50
    offset: int = 0


# ---- Application ----
class ApplicationOut(BaseModel):
    id: int
    job_id: int
    job_title: str
    company_name: Optional[str]
    application_status: str
    submission_method: Optional[str]
    submitted_at: Optional[datetime]
    confirmation_url: Optional[str]
    verification_status: str
    error_message: Optional[str]
    direct_apply_url: Optional[str]
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)

class ApplicationStatusUpdate(BaseModel):
    status: str   # saved | ready | applied | interview | rejected | needs_input | failed


# ---- Settings ----
class SettingsUpdate(BaseModel):
    target_titles: Optional[List[str]] = None
    target_locations: Optional[List[str]] = None
    remote_ok: Optional[bool] = None
    hybrid_ok: Optional[bool] = None
    onsite_ok: Optional[bool] = None
    min_match_score: Optional[int] = None
    min_salary: Optional[int] = None
    max_job_age_days: Optional[int] = None
    employment_type: Optional[str] = None
    seniority: Optional[str] = None
    automation_mode: Optional[str] = None  # search | review | auto
    daily_application_limit: Optional[int] = None
    max_apps_per_company: Optional[int] = None
    approval_required: Optional[bool] = None
    stop_on_uncertain: Optional[bool] = None
    work_authorization: Optional[str] = None
    auth_expiration: Optional[str] = None
    sponsorship_required: Optional[bool] = None
    relocation: Optional[str] = None

class SettingsOut(BaseModel):
    target_titles: List[str]
    target_locations: List[str]
    remote_ok: bool
    hybrid_ok: bool
    onsite_ok: bool
    min_match_score: int
    min_salary: int
    max_job_age_days: int
    employment_type: str
    seniority: Optional[str]
    automation_mode: str
    daily_application_limit: int
    max_apps_per_company: int
    approval_required: bool
    stop_on_uncertain: bool
    work_authorization: Optional[str]
    auth_expiration: Optional[str]
    sponsorship_required: bool
    relocation: Optional[str]
    automation_on: bool
    model_config = ConfigDict(from_attributes=True)


# ---- Automation ----
class AutomationStatus(BaseModel):
    automation_on: bool
    mode: str
    last_run_at: Optional[datetime]
    next_run_in_seconds: Optional[int]
    jobs_discovered_total: int
    sources_healthy: int
    sources_total: int


# ---- Analytics ----
class AnalyticsOverview(BaseModel):
    new_jobs_today: int
    matching_jobs: int
    applications_submitted: int
    interviews: int
    funnel: dict
    source_performance: List[dict]


# ---- Activity ----
class ActivityOut(BaseModel):
    id: int
    event_type: str
    message: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ---- Generic ----
class MessageOut(BaseModel):
    message: str
    detail: Optional[Any] = None

class ErrorOut(BaseModel):
    error: str
    code: Optional[str] = None
    detail: Optional[str] = None
