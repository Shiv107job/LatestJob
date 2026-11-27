"""Real job-source connectors against PUBLIC job-board APIs (no auth, no scraping of
auth-walled pages). Each connector extends BaseConnector and is registered.

Real working public APIs:
  - Greenhouse:      https://boards-api.greenhouse.io/v1/boards/{slug}/jobs
  - Lever:           https://api.lever.co/v0/postings/{company}?mode=json
  - SmartRecruiters: https://api.smartrecruiters.com/v1/companies/{co}/postings

All return real, live job listings with real application URLs. Only U.S.-located
(or remote-US) jobs are kept; salaries are only set when the source provides them.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
import httpx
from .base import BaseConnector, ConnectorResult, register_connector


@dataclass
class JobRecord:
    source_name: str
    source_job_id: str
    title: str
    company_name: str
    description: str
    location: str
    workplace_type: str         # remote | hybrid | on-site
    employment_type: Optional[str]
    salary_min: Optional[int]
    salary_max: Optional[int]
    currency: str
    publication_date: Optional[datetime]
    publication_date_confidence: str
    original_url: str
    direct_apply_url: str
    ats_platform: str
    # recovery fields
    link_kind: str = "ats_apply"   # employer_apply | ats_apply | jobboard_apply | posting
    requisition_id: Optional[str] = None


# ---- shared helpers ----
def _classify_workplace(location: str) -> str:
    loc = (location or "").lower()
    if "remote" in loc:
        return "remote"
    if "hybrid" in loc:
        return "hybrid"
    return "on-site"

_US_STATES = (
    "alabama","alaska","arizona","arkansas","california","colorado","connecticut","delaware",
    "florida","georgia","hawaii","idaho","illinois","indiana","iowa","kansas","kentucky",
    "louisiana","maine","maryland","massachusetts","michigan","minnesota","mississippi",
    "missouri","montana","nebraska","nevada","new hampshire","new jersey","new mexico",
    "new york","north carolina","north dakota","ohio","oklahoma","oregon","pennsylvania",
    "rhode island","south carolina","south dakota","tennessee","texas","utah","vermont",
    "virginia","washington","west virginia","wisconsin","wyoming","district of columbia",
)
_US_CITIES = (
    "san francisco","san jose","oakland","los angeles","seattle","new york","austin",
    "boston","chicago","denver","atlanta","portland","dallas","houston","phoenix",
    "san diego","washington","boulder","remote","united states","usa","u.s.",
)

def _is_us(location: str) -> bool:
    loc = (location or "").lower()
    if not loc:
        return False
    if "remote" in loc or "anywhere" in loc:
        return True
    if "united states" in loc or " usa" in f" {loc}" or loc.endswith("usa"):
        return True
    return any(s in loc for s in _US_STATES) or any(c in loc for c in _US_CITIES)

def _clean(text) -> str:
    if not text:
        return ""
    text = str(text)
    text = re.sub(r"<[^>]+>", " ", text)
    for ent, ch in [("&nbsp;"," "),("&amp;","&"),("&lt;","<"),("&gt;",">"),("&#39;","'"),("&quot;",'"')]:
        text = text.replace(ent, ch)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# ============================================================
# Greenhouse  (real public API)
# ============================================================
@register_connector
class GreenhouseConnector(BaseConnector):
    connector_type = "greenhouse"
    default_refresh_interval = 3600
    default_rate_limit_per_hour = 600
    needs_auth = False
    supports_incremental = True

    def _fetch(self) -> list[JobRecord]:
        slug = self.board_slug
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
        with httpx.Client(timeout=self.timeout) as client:
            r = client.get(url)
            r.raise_for_status()
            data = r.json()
        company_name = slug.replace("-", " ").title()
        out = []
        for job in data.get("jobs", []):
            loc_obj = job.get("location") or {}
            location = loc_obj.get("name") or ""
            if not _is_us(location):
                continue
            title = job.get("title") or "Untitled"
            desc = _clean(job.get("content") or "")
            abs_url = job.get("absolute_url") or ""
            jid = str(job.get("id"))
            out.append(JobRecord(
                source_name=f"greenhouse:{slug}", source_job_id=jid,
                title=title, company_name=company_name, description=desc[:8000],
                location=location or "Unspecified",
                workplace_type=_classify_workplace(location),
                employment_type=None,
                salary_min=None, salary_max=None, currency="USD",
                publication_date=None, publication_date_confidence="low",
                original_url=abs_url, direct_apply_url=abs_url,
                ats_platform="greenhouse", link_kind="ats_apply",
                requisition_id=str(job.get("internal_job_id", "")) or None,
            ))
        return out


# ============================================================
# Lever  (real public API)
# ============================================================
@register_connector
class LeverConnector(BaseConnector):
    connector_type = "lever"
    default_refresh_interval = 3600
    default_rate_limit_per_hour = 600
    needs_auth = False

    def _fetch(self) -> list[JobRecord]:
        company = self.board_slug
        url = f"https://api.lever.co/v0/postings/{company}?mode=json"
        with httpx.Client(timeout=self.timeout) as client:
            r = client.get(url)
            r.raise_for_status()
            data = r.json()
        if not isinstance(data, list):
            return []
        company_name = company.replace("-", " ").title()
        out = []
        for job in data:
            locs = job.get("location") or {}
            location = (locs.get("name") or locs.get("region") or "") if isinstance(locs, dict) else str(locs)
            if not _is_us(location):
                continue
            title = job.get("text") or "Untitled"
            desc = _clean((job.get("description") or "") + (job.get("descriptionPlain") or ""))
            apply_url = job.get("applyUrl") or job.get("hostedUrl") or ""
            pub = None; conf = "low"
            if job.get("createdAt"):
                try:
                    pub = datetime.fromisoformat(job["createdAt"].replace("Z", "+00:00"))
                    conf = "high"
                except Exception:
                    pub = None
            out.append(JobRecord(
                source_name=f"lever:{company}", source_job_id=str(job.get("id")),
                title=title, company_name=company_name, description=desc[:8000],
                location=location or "Unspecified",
                workplace_type=_classify_workplace(location),
                employment_type=None,
                salary_min=None, salary_max=None, currency="USD",
                publication_date=pub, publication_date_confidence=conf,
                original_url=job.get("hostedUrl") or apply_url,
                direct_apply_url=apply_url, ats_platform="lever",
                link_kind="ats_apply",
            ))
        return out


# ============================================================
# SmartRecruiters  (real public API — verified working)
# ============================================================
@register_connector
class SmartRecruitersConnector(BaseConnector):
    connector_type = "smartrecruiters"
    default_refresh_interval = 3600
    default_rate_limit_per_hour = 600
    needs_auth = False

    def _fetch(self) -> list[JobRecord]:
        company = self.board_slug
        url = f"https://api.smartrecruiters.com/v1/companies/{company}/postings?limit=100&country=US"
        with httpx.Client(timeout=self.timeout) as client:
            r = client.get(url)
            r.raise_for_status()
            data = r.json()
        company_name = company.replace("-", " ").title()
        out = []
        for job in data.get("content", []):
            loc = job.get("location") or {}
            city = loc.get("city") or ""
            region = loc.get("region") or ""
            country = loc.get("country") or ""
            location = ", ".join(p for p in [city, region, country] if p)
            if not _is_us(location) and not (loc.get("remote") is True):
                continue
            title = job.get("title") or "Untitled"
            # SmartRecruiters jobAd may be inline; else placeholder (real desc on apply page)
            job_ad = job.get("jobAd") or {}
            desc_text = ""
            if isinstance(job_ad, dict):
                sections = job_ad.get("sections") or {}
                if isinstance(sections, dict):
                    desc_text = " ".join(str(v) for v in sections.values())
            desc = _clean(desc_text) or "(Full description available on the apply page.)"
            apply_url = job.get("applyUrl") or ""
            posting_url = job.get("url") or f"https://jobs.smartrecruiters.com/{company}/{job.get('id')}"
            pub = None; conf = "high"
            if job.get("releasedDate"):
                try:
                    pub = datetime.fromisoformat(job["releasedDate"].replace("Z", "+00:00"))
                except Exception:
                    pub = None
            wt = "remote" if loc.get("remote") else ("hybrid" if loc.get("hybrid") else _classify_workplace(location))
            out.append(JobRecord(
                source_name=f"smartrecruiters:{company}",
                source_job_id=str(job.get("id")),
                title=title, company_name=company_name,
                description=desc[:8000],
                location=location or "Unspecified",
                workplace_type=wt, employment_type=job.get("typeOfEmployment"),
                salary_min=None, salary_max=None, currency="USD",
                publication_date=pub, publication_date_confidence=conf,
                original_url=posting_url,
                direct_apply_url=apply_url or posting_url,
                ats_platform="smartrecruiters",
                link_kind="ats_apply" if apply_url else "posting",
                requisition_id=job.get("refNumber"),
            ))
        return out


# ============================================================
# Scaffolded connectors (no clean public API — honest status)
# Each is registered so the source registry can include them, marked needs_auth.
# They NEVER fabricate jobs. They report needs_auth so the UI shows "requires authorization."
# ============================================================
@register_connector
class AshbyConnector(BaseConnector):
    """Ashby requires a per-company jobBoardId (UUID) not discoverable without scraping
    each company's careers page. Marked needs_auth; works only with a configured jobBoardId."""
    connector_type = "ashby"
    needs_auth = True
    default_refresh_interval = 7200

    def _fetch(self) -> list:
        jbid = self.config.get("job_board_id")
        if not jbid:
            raise RuntimeError("Ashby requires a configured job_board_id (per-company UUID)")
        url = f"https://api.ashbyhq.com/posting-api/job-board?jobBoardId={jbid}"
        with httpx.Client(timeout=self.timeout) as client:
            r = client.get(url); r.raise_for_status(); data = r.json()
        out = []
        for job in data.get("jobs", []):
            loc = job.get("locationName") or ""
            if not _is_us(loc):
                continue
            out.append(JobRecord(
                source_name=f"ashby:{self.board_slug}",
                source_job_id=str(job.get("id")),
                title=job.get("title"), company_name=self.board_slug.title(),
                description=_clean(job.get("descriptionHtml") or "")[:8000],
                location=loc, workplace_type=_classify_workplace(loc),
                employment_type=None, salary_min=None, salary_max=None, currency="USD",
                publication_date=None, publication_date_confidence="low",
                original_url=job.get("externalUrl") or "",
                direct_apply_url=job.get("externalUrl") or job.get("applyUrl") or "",
                ats_platform="ashby", link_kind="ats_apply",
            ))
        return out


class _ScaffoldedConnector(BaseConnector):
    """Base for ATS platforms with no public API. Reports needs_auth; fetch raises.
    Subclasses just set connector_type."""
    needs_auth = True
    default_refresh_interval = 7200
    def _fetch(self) -> list:
        raise RuntimeError(
            f"{self.connector_type} has no public job-board API. "
            f"Discovery requires an authorized integration or permitted career-page access."
        )

@register_connector
class WorkdayConnector(_ScaffoldedConnector):
    connector_type = "workday"
@register_connector
class ICIMSConnector(_ScaffoldedConnector):
    connector_type = "icims"
@register_connector
class WorkableConnector(_ScaffoldedConnector):
    connector_type = "workable"
@register_connector
class OracleRecruitingConnector(_ScaffoldedConnector):
    connector_type = "oracle_recruiting"
@register_connector
class SuccessFactorsConnector(_ScaffoldedConnector):
    connector_type = "successfactors"
@register_connector
class TaleoConnector(_ScaffoldedConnector):
    connector_type = "taleo"


# ---- legacy dispatch (kept for compatibility with existing discovery.py) ----
def fetch_greenhouse(slug, timeout=20.0):
    c = GreenhouseConnector(f"greenhouse:{slug}", slug); c.timeout = timeout
    res = c.fetch_with_retry()
    if res.error: raise RuntimeError(res.error)
    return res.records

def fetch_lever(company, timeout=20.0):
    c = LeverConnector(f"lever:{company}", company); c.timeout = timeout
    res = c.fetch_with_retry()
    if res.error: raise RuntimeError(res.error)
    return res.records

def fetch_smartrecruiters(company, timeout=20.0):
    c = SmartRecruitersConnector(f"smartrecruiters:{company}", company); c.timeout = timeout
    res = c.fetch_with_retry()
    if res.error: raise RuntimeError(res.error)
    return res.records

def discover_all(greenhouse_slugs, lever_slugs, smartrecruiters_slugs=None) -> dict:
    """Legacy convenience dispatch. Returns {records, errors}."""
    records, errors = [], {}
    for slug in greenhouse_slugs:
        try: records.extend(fetch_greenhouse(slug))
        except Exception as e: errors[f"greenhouse:{slug}"] = str(e)
    for slug in lever_slugs:
        try: records.extend(fetch_lever(slug))
        except Exception as e: errors[f"lever:{slug}"] = str(e)
    for slug in (smartrecruiters_slugs or []):
        try: records.extend(fetch_smartrecruiters(slug))
        except Exception as e: errors[f"smartrecruiters:{slug}"] = str(e)
    return {"records": records, "errors": errors}
