"""SQLAlchemy ORM models. Map the normalized schema from the design blueprint."""
from sqlalchemy import (
    Column, Integer, String, Text, Boolean, DateTime, Float, ForeignKey,
    UniqueConstraint, Index, JSON, CheckConstraint
)
from sqlalchemy.orm import relationship
from ..core.database import Base
from ..core.timeutil import utcnow


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    profile = relationship("CandidateProfile", uselist=False, back_populates="user",
                           cascade="all, delete-orphan")
    resumes = relationship("Resume", back_populates="user", cascade="all, delete-orphan")
    applications = relationship("Application", back_populates="user", cascade="all, delete-orphan")
    settings = relationship("UserSettings", uselist=False, back_populates="user",
                            cascade="all, delete-orphan")
    activity = relationship("ActivityEvent", back_populates="user", cascade="all, delete-orphan")


class CandidateProfile(Base):
    __tablename__ = "candidate_profiles"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    full_name = Column(String(255))
    phone = Column(String(64))
    email = Column(String(255))
    location = Column(String(255))
    linkedin_url = Column(String(512))
    master_resume_id = Column(Integer, ForeignKey("resumes.id", ondelete="SET NULL"), nullable=True)
    profile_json = Column(JSON)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="profile")


class Resume(Base):
    __tablename__ = "resumes"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    file_name = Column(String(255), nullable=False)
    file_path = Column(String(1024), nullable=False)
    file_hash = Column(String(64), index=True)
    file_type = Column(String(16))
    parsed_text = Column(Text)
    structured_data = Column(JSON)   # {skills: [...], experience: [...], education: [...]}
    is_master = Column(Boolean, default=False, nullable=False)
    version_number = Column(Integer, default=1)
    created_at = Column(DateTime, default=utcnow)

    user = relationship("User", back_populates="resumes")
    versions = relationship("ResumeVersion", back_populates="resume",
                            cascade="all, delete-orphan",
                            foreign_keys="ResumeVersion.resume_id")


class ResumeVersion(Base):
    __tablename__ = "resume_versions"
    id = Column(Integer, primary_key=True)
    resume_id = Column(Integer, ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=True)
    tailored_file_path = Column(String(1024))
    changes_json = Column(JSON)
    created_at = Column(DateTime, default=utcnow)

    resume = relationship("Resume", back_populates="versions", foreign_keys=[resume_id])


class Company(Base):
    __tablename__ = "companies"
    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)
    normalized_name = Column(String(255), unique=True, index=True)
    industry = Column(String(255))
    headquarters = Column(String(255))
    career_url = Column(String(1024))
    ats_platform = Column(String(64))  # greenhouse | lever | ashby | workday | ...
    verification_status = Column(String(32), default="unverified")
    last_verified_at = Column(DateTime)

    jobs = relationship("Job", back_populates="company")


class Job(Base):
    __tablename__ = "jobs"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="RESTRICT"), nullable=True)
    title = Column(String(512), nullable=False)
    normalized_title = Column(String(512), index=True)
    description = Column(Text)
    location = Column(String(255))
    workplace_type = Column(String(32))   # remote | hybrid | on-site
    employment_type = Column(String(32))  # full-time | contract | ...
    salary_min = Column(Integer)
    salary_max = Column(Integer)
    currency = Column(String(8), default="USD")
    publication_date = Column(DateTime)
    publication_date_confidence = Column(String(16), default="low")  # high | medium | low
    discovered_at = Column(DateTime, default=utcnow, index=True)
    last_verified_at = Column(DateTime)
    source_name = Column(String(64), nullable=False, index=True)
    source_job_id = Column(String(128), nullable=False)
    original_url = Column(String(2048))
    direct_apply_url = Column(String(2048))
    url_status = Column(String(32), default="unverified")  # verified | unverified | expired
    job_status = Column(String(32), default="active", index=True)  # active | expired | closed
    description_hash = Column(String(64), index=True)
    metadata_json = Column(JSON)
    # ---- Recovery + freshness (multi-source recovery engine) ----
    recovery_status = Column(String(32), default="directly_verified", index=True)
    # directly_verified | recovered_alternative | app_link_recovered | posting_only |
    # source_unavailable | expired | verification_required
    recovery_source = Column(String(128))   # where the job was recovered from, if alternative
    recovery_notes = Column(Text)
    freshness_class = Column(String(32), default="older")  # new_24h | last_7d | older | recently_updated | expired
    canonical_job_id = Column(Integer, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True)
    is_canonical = Column(Boolean, default=True, index=True)  # False if merged into another canonical job
    # incremental crawl checkpoint per job
    last_crawled_at = Column(DateTime)
    etag = Column(String(255))

    __table_args__ = (
        UniqueConstraint("source_name", "source_job_id", name="uq_jobs_source"),
    )

    company = relationship("Company", back_populates="jobs")
    matches = relationship("JobMatch", back_populates="job", cascade="all, delete-orphan")
    source_references = relationship("JobSourceReference", back_populates="job",
                                     cascade="all, delete-orphan",
                                     foreign_keys="JobSourceReference.job_id")
    canonical_parent = relationship("Job", remote_side="Job.id", foreign_keys=[canonical_job_id])


class JobMatch(Base):
    __tablename__ = "job_matches"
    id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    match_score = Column(Float, default=0.0, index=True)
    matching_skills = Column(JSON)       # [...]
    missing_skills = Column(JSON)        # [...]
    explanation = Column(Text)
    created_at = Column(DateTime, default=utcnow)

    job = relationship("Job", back_populates="matches")


class Application(Base):
    """The UNIQUE(user_id, job_id) constraint PREVENTS duplicate applications at the DB level."""
    __tablename__ = "applications"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    resume_version_id = Column(Integer, ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True)
    application_status = Column(String(32), default="saved", nullable=False, index=True)
    # saved | ready | applied | interview | rejected | needs_input | failed
    submission_method = Column(String(32))     # manual | auto
    submitted_at = Column(DateTime)
    confirmation_id = Column(String(255))
    confirmation_url = Column(String(2048))
    verification_status = Column(String(32), default="not_submitted")
    error_code = Column(String(64))
    error_message = Column(Text)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_applications_user_job"),
        CheckConstraint(
            "application_status IN ('saved','ready','applied','interview','rejected','needs_input','failed')",
            name="ck_app_status"
        ),
    )

    user = relationship("User", back_populates="applications")
    job = relationship("Job")


class UserSettings(Base):
    __tablename__ = "user_settings"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    # Job search
    target_titles = Column(JSON)          # ["Senior Backend Engineer", ...]
    target_companies = Column(JSON)
    target_industries = Column(JSON)
    target_locations = Column(JSON)
    remote_ok = Column(Boolean, default=True)
    hybrid_ok = Column(Boolean, default=True)
    onsite_ok = Column(Boolean, default=False)
    min_match_score = Column(Integer, default=70)
    min_salary = Column(Integer, default=0)
    max_job_age_days = Column(Integer, default=30)
    employment_type = Column(String(32), default="full-time")
    seniority = Column(String(64))
    # Application
    automation_mode = Column(String(16), default="search")  # search | review | auto
    daily_application_limit = Column(Integer, default=10)
    max_apps_per_company = Column(Integer, default=2)
    resume_tailoring_enabled = Column(Boolean, default=True)
    approval_required = Column(Boolean, default=True)
    stop_on_uncertain = Column(Boolean, default=True)
    duplicate_prevention = Column(Boolean, default=True)
    # Automation state
    automation_on = Column(Boolean, default=False)
    # Work authorization (used ONLY for eligibility)
    work_authorization = Column(String(128))
    auth_expiration = Column(String(32))   # free-text date; never inferred
    sponsorship_required = Column(Boolean, default=False)
    relocation = Column(String(64))
    # Notifications
    notify_high_match = Column(Boolean, default=True)
    notify_submitted = Column(Boolean, default=True)
    notify_failure = Column(Boolean, default=True)
    notify_interview = Column(Boolean, default=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="settings")


class AutomationRun(Base):
    __tablename__ = "automation_runs"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    run_type = Column(String(32))     # discovery | application
    mode = Column(String(16))
    status = Column(String(16))      # running | completed | failed
    started_at = Column(DateTime, default=utcnow)
    completed_at = Column(DateTime)
    jobs_discovered = Column(Integer, default=0)
    jobs_qualified = Column(Integer, default=0)
    applications_submitted = Column(Integer, default=0)
    failures = Column(Integer, default=0)
    error_summary = Column(Text)


class JobSource(Base):
    """Central source registry. New sources can be added here without touching core app code.
    Each source carries its own refresh interval, rate limit, and health tracking."""
    __tablename__ = "job_sources"
    id = Column(Integer, primary_key=True)
    source_name = Column(String(128), unique=True, nullable=False)  # e.g. "greenhouse:airbnb"
    source_type = Column(String(32), nullable=False)    # ats | jobboard | search | careerpage | feed
    connector_type = Column(String(32), nullable=False) # greenhouse | lever | smartrecruiters | ashby | workday | ...
    endpoint = Column(String(1024))                     # API or feed URL template
    auth_required = Column(Boolean, default=False)      # True if needs a key/token we don't have
    auth_method = Column(String(32))                    # none | apikey | oauth | none-public
    enabled = Column(Boolean, default=True)
    refresh_interval = Column(Integer, default=3600)    # seconds — the REAL min interval for this source
    rate_limit_per_hour = Column(Integer, default=3600) # best-effort rate cap
    last_successful_run = Column(DateTime)
    last_failed_run = Column(DateTime)
    last_error = Column(Text)
    jobs_discovered = Column(Integer, default=0)
    consecutive_failures = Column(Integer, default=0)
    health_status = Column(String(16), default="unknown")  # healthy | degraded | down | unknown | needs_auth
    next_eligible_run = Column(DateTime, index=True)    # earliest we may poll again (rate limit)
    config_json = Column(JSON)                          # per-connector config (board slug, etc.)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    career_pages = relationship("EmployerCareerPage", back_populates="source")
    logs = relationship("ConnectorLog", back_populates="source", cascade="all, delete-orphan")


class EmployerCareerPage(Base):
    """Registry of U.S. employers and their career portals. Seed with Fortune 500/1000."""
    __tablename__ = "employer_career_pages"
    id = Column(Integer, primary_key=True)
    company_name = Column(String(255), nullable=False, index=True)
    normalized_name = Column(String(255), index=True)
    career_url = Column(String(1024), nullable=True)   # NULL when only the name is known (e.g. Top-500 name-only entries)
    detected_ats = Column(String(64))                   # greenhouse | lever | workday | unknown
    source_id = Column(Integer, ForeignKey("job_sources.id", ondelete="SET NULL"), nullable=True)
    fortune_rank = Column(Integer)                      # Fortune 500/1000 rank if known
    industry = Column(String(128))
    verified = Column(Boolean, default=False)
    auto_discovered = Column(Boolean, default=False)
    last_checked_at = Column(DateTime)
    created_at = Column(DateTime, default=utcnow)

    source = relationship("JobSource", back_populates="career_pages")


class JobSourceReference(Base):
    """All sources where a given canonical job was found. Supports multi-source recovery
    and link fallback: one job may have refs on Greenhouse, SmartRecruiters, and a job board."""
    __tablename__ = "job_source_references"
    id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    source_name = Column(String(128), nullable=False, index=True)
    source_job_id = Column(String(128), nullable=False)
    original_url = Column(String(2048))
    direct_apply_url = Column(String(2048))
    is_primary = Column(Boolean, default=False)
    link_kind = Column(String(32), default="posting")  # employer_apply | ats_apply | jobboard_apply | posting
    recovered_at = Column(DateTime, default=utcnow)

    job = relationship("Job", back_populates="source_references", foreign_keys=[job_id])


class ConnectorLog(Base):
    """Per-connector run log for reliability: retries, backoff, errors."""
    __tablename__ = "connector_logs"
    id = Column(Integer, primary_key=True)
    source_id = Column(Integer, ForeignKey("job_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    run_type = Column(String(32))            # discovery | recovery | verify
    status = Column(String(16))             # success | failed | partial | skipped
    jobs_found = Column(Integer, default=0)
    duration_ms = Column(Integer)
    attempt = Column(Integer, default=1)
    error = Column(Text)
    created_at = Column(DateTime, default=utcnow, index=True)

    source = relationship("JobSource", back_populates="logs")


class ActivityEvent(Base):
    __tablename__ = "activity_events"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String(64), nullable=False)
    entity_type = Column(String(32))
    entity_id = Column(Integer)
    message = Column(Text)
    metadata_json = Column(JSON)
    created_at = Column(DateTime, default=utcnow, index=True)

    user = relationship("User", back_populates="activity")


Index("ix_activity_user_created", ActivityEvent.user_id, ActivityEvent.created_at.desc())
Index("ix_jobs_status_discovered", Job.job_status, Job.discovered_at.desc())
Index("ix_matches_user_score", JobMatch.user_id, JobMatch.match_score.desc())
