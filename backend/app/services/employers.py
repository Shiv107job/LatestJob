"""Employer career-page discovery system.

Maintains a database of U.S. employers and their career portals. For each company:
  1. official career page URL
  2. detected ATS platform
  3. registers the appropriate connector in the source registry
  4. tracks changes

Seeds with a curated Fortune-500/tech subset where the ATS is known. New companies
can be added at runtime; ATS is auto-detected by probing the career page.
"""
from __future__ import annotations
import re, logging
from sqlalchemy.orm import Session
import httpx
from .. import models
from ..core.timeutil import utcnow

log = logging.getLogger("shivs.employers")


# Curated seed: (company_name, career_url, detected_ats, fortune_rank, industry)
# ATS values verified against the real public APIs we support. Companies whose ATS
# we cannot poll publicly are marked "unknown" — they appear in the registry but
# are not auto-polled (honest coverage).
SEED_EMPLOYERS = [
    ("Airbnb", "https://careers.airbnb.com", "greenhouse", None, "Technology"),
    ("Stripe", "https://stripe.com/jobs", "greenhouse", None, "Fintech"),
    ("Figma", "https://figma.com/careers", "greenhouse", None, "Technology"),
    ("Notion", "https://notion.so/careers", "greenhouse", None, "Technology"),
    ("DoorDash", "https://careers.doordash.com", "greenhouse", None, "Technology"),
    ("Coinbase", "https://coinbase.com/careers", "greenhouse", None, "Fintech"),
    ("Datadog", "https://careers.datadoghq.com", "greenhouse", None, "Technology"),
    ("Cloudflare", "https://cloudflare.com/careers", "greenhouse", None, "Technology"),
    ("Plaid", "https://plaid.com/careers", "greenhouse", None, "Fintech"),
    ("Square", "https://block.xyz/careers", "greenhouse", None, "Fintech"),
    # SmartRecruiters-powered
    ("FedEx", "https://careers.fedex.com", "smartrecruiters", None, "Logistics"),
    ("Visa", "https://usa.visa.com/careers", "smartrecruiters", None, "Fintech"),
    # Fortune 500 known-Workday (no public API → registered as needs_auth)
    ("Walmart", "https://careers.walmart.com", "workday", 1, "Retail"),
    ("Amazon", "https://amazon.jobs", "unknown", 2, "Technology"),
    ("Apple", "https://apple.com/careers", "unknown", 3, "Technology"),
    ("UnitedHealth Group", "https://careers.unitedhealthgroup.com", "workday", 4, "Healthcare"),
    ("CVS Health", "https://jobs.cvshealth.com", "workday", 6, "Healthcare"),
    ("Berkshire Hathaway", "https://berkshirehathaway.com", "unknown", 5, "Conglomerate"),
    ("Alphabet", "https://careers.google.com", "unknown", 8, "Technology"),
    ("Exxon Mobil", "https://corporate.exxonmobil.com/Careers", "unknown", 7, "Energy"),
    ("McKesson", "https://mckesson.com/careers", "unknown", 9, "Healthcare"),
    ("Chevron", "https://careers.chevron.com", "unknown", 10, "Energy"),
    # Lever-powered
    ("Lever (demo)", "https://jobs.lever.co/lever", "lever", None, "Technology"),
]


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _slug_for(name: str, ats: str) -> str:
    """Map a company name to its known board slug. Falls back to a slugified name."""
    mapping = {
        "Airbnb": "airbnb", "Stripe": "stripe", "Figma": "figma", "Notion": "notion",
        "DoorDash": "doordash", "Coinbase": "coinbase", "Datadog": "datadog",
        "Cloudflare": "cloudflare", "Plaid": "plaid", "Square": "square",
        "FedEx": "fedex", "Visa": "visa",
    }
    if name in mapping:
        return mapping[name]
    return re.sub(r"[^a-z0-9-]", "", name.lower().replace(" ", "-"))


def seed_employers(db: Session):
    """Idempotently seed the employer career-page registry from the comprehensive
    employer_seed_data (777 companies discovered from the uploaded employer
    directories), then add any curated classic employer not already covered (so
    Fortune-rank data for big employers is preserved)."""
    from .registry import register_default_sources
    from .employer_seed_data import EMPLOYER_SEED
    # ensure sources exist first (so pollable employers can link to their source)
    register_default_sources(db)
    seeded_norms = set()

    def _add(name, url, ats, slug, rank, industry):
        norm = _norm(name)
        if not norm or norm in seeded_norms:
            return
        existing = db.query(models.EmployerCareerPage).filter(
            models.EmployerCareerPage.normalized_name == norm).first()
        if existing:
            seeded_norms.add(norm)
            return
        source_id = None
        if ats in ("greenhouse", "lever", "smartrecruiters") and slug:
            src = db.query(models.JobSource).filter(
                models.JobSource.source_name == f"{ats}:{slug}").first()
            source_id = src.id if src else None
        page = models.EmployerCareerPage(
            company_name=name, normalized_name=norm, career_url=url,
            detected_ats=ats, source_id=source_id, fortune_rank=rank,
            industry=industry,
            verified=ats in ("greenhouse", "lever", "smartrecruiters"),
            auto_discovered=False, last_checked_at=utcnow(),
        )
        db.add(page)
        seeded_norms.add(norm)

    # 1) the comprehensive employer directory (777 companies, classified by ATS)
    for e in EMPLOYER_SEED:
        _add(e["name"], e.get("url") or None, e.get("ats") or "unknown",
             e.get("slug") or "", None, "Technology")
    # 2) curated classic employers — preserve Fortune rank for big employers that
    #    may not appear in the uploaded directories (Walmart, Apple, Berkshire, ...)
    for name, url, ats, rank, industry in SEED_EMPLOYERS:
        _add(name, url, ats, _slug_for(name, ats), rank, industry)
    db.commit()


# ATS detection by probing a career page for known signatures.
ATS_SIGNATURES = {
    "greenhouse": ["boards.greenhouse.io", "boards-api.greenhouse.io", "gh_jid"],
    "lever": ["jobs.lever.co", "api.lever.co", "lever-postings"],
    "smartrecruiters": ["smartrecruiters.com", "api.smartrecruiters.com"],
    "workday": ["myworkdayjobs.com", "wd1.myworkdayjobs.com", "wd3.myworkdayjobs.com"],
    "icims": ["icims.com", "careers-icims.com"],
    "workable": ["apply.workable.com", "workable.com"],
    "taleo": ["taleo.net", "taleocloud.net"],
    "successfactors": ["successfactors.com", "sjobs.brassring.com"],
    "ashby": ["ashbyhq.com", "api.ashbyhq.com"],
}


def detect_ats(career_url: str, timeout: float = 12.0) -> str | None:
    """Probe a career page to detect the ATS platform. Returns the ATS key or None.
    Does NOT bypass auth — only reads the public HTML for signatures."""
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as c:
            r = c.get(career_url, headers={"User-Agent": "ShivsJobSearch/1.0 (ATS detection)"})
            html = r.text.lower()
        for ats, sigs in ATS_SIGNATURES.items():
            if any(sig in html for sig in sigs):
                return ats
    except Exception as e:
        log.debug("ATS detection failed for %s: %s", career_url, e)
    return None


def add_employer(db: Session, company_name: str, career_url: str,
                 industry: str | None = None, auto_detect: bool = True) -> models.EmployerCareerPage:
    """Add a new employer and (optionally) auto-detect its ATS. If a pollable ATS is
    detected, registers the matching source automatically."""
    norm = _norm(company_name)
    existing = db.query(models.EmployerCareerPage).filter(
        models.EmployerCareerPage.normalized_name == norm).first()
    if existing:
        return existing
    ats = detect_ats(career_url) if auto_detect else "unknown"
    page = models.EmployerCareerPage(
        company_name=company_name, normalized_name=norm, career_url=career_url,
        detected_ats=ats or "unknown", industry=industry,
        verified=ats in ("greenhouse", "lever", "smartrecruiters"),
        auto_discovered=True, last_checked_at=utcnow(),
    )
    db.add(page); db.flush()
    # if a pollable ATS was detected, register the source
    if ats in ("greenhouse", "lever", "smartrecruiters"):
        from .registry import add_source
        slug = _slug_for(company_name, ats)
        src = add_source(db, source_name=f"{ats}:{slug}", source_type="ats",
                        connector_type=ats,
                        endpoint=f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
                                 if ats == "greenhouse"
                                 else f"https://api.lever.co/v0/postings/{slug}"
                                 if ats == "lever"
                                 else f"https://api.smartrecruiters.com/v1/companies/{slug}/postings",
                        auth_required=False, refresh_interval=3600,
                        config={"board_slug": slug})
        page.source_id = src.id
    db.commit()
    return page


def list_employers(db: Session, ats: str | None = None) -> list[models.EmployerCareerPage]:
    q = db.query(models.EmployerCareerPage)
    if ats:
        q = q.filter(models.EmployerCareerPage.detected_ats == ats)
    return q.order_by(models.EmployerCareerPage.company_name).all()
