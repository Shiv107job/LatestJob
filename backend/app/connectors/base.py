"""ATS connector framework.

BaseConnector defines the contract. Each concrete connector implements fetch().
The framework handles: per-source rate limits, retry with exponential backoff,
timeouts, error logging, and graceful degradation (one failure never stops others).

Connectors come in two kinds:
  - REAL (working public API): greenhouse, lever, smartrecruiters
  - SCAFFOLDED (no clean public API; marked needs_auth / degraded honestly):
    ashby, workday, icims, workable, oracle, successfactors, taleo

Per the spec: 'Do not assume every ATS has the same URL structure' and
'clearly showing which sources are working and which sources require authorization.'
"""
from __future__ import annotations
import time, logging, random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
import httpx

log = logging.getLogger("shivs.connectors")


@dataclass
class ConnectorResult:
    """Result of a single connector fetch."""
    records: list = field(default_factory=list)
    error: Optional[str] = None
    status: str = "success"          # success | failed | partial | skipped | needs_auth
    duration_ms: int = 0
    jobs_found: int = 0


class BaseConnector:
    """Base class for all ATS/job-board connectors.

    Subclasses set: connector_type, default_refresh_interval, default_rate_limit,
    and implement _fetch(board_slug) -> list[JobRecord].
    """
    connector_type: str = "base"
    default_refresh_interval: int = 3600   # seconds
    default_rate_limit_per_hour: int = 600
    needs_auth: bool = False
    supports_incremental: bool = False
    # Tight timeout: a discovery cycle fans out across many sources concurrently,
    # so the cycle wall-time is governed by the *slowest single source*. 10s is
    # plenty for these small JSON endpoints and keeps one stalled board from
    # stretching the whole cycle into minutes.
    timeout: float = 10.0

    def __init__(self, source_name: str, board_slug: str, config: dict | None = None):
        self.source_name = source_name
        self.board_slug = board_slug
        self.config = config or {}

    def _fetch(self) -> list:
        """Subclasses implement. Return list of JobRecord (from .sources)."""
        raise NotImplementedError

    def fetch_with_retry(self, max_retries: int = 2) -> ConnectorResult:
        """Run _fetch with exponential backoff. Returns a ConnectorResult; never raises
        (failures are captured so other sources continue). Two attempts max — these are
        public read-only endpoints; a third retry rarely succeeds and adds latency."""
        start = time.time()
        last_err = None
        for attempt in range(1, max_retries + 1):
            try:
                if self.needs_auth:
                    return ConnectorResult(status="needs_auth",
                                            error=f"{self.connector_type} requires authorization — skipped")
                recs = self._fetch()
                return ConnectorResult(
                    records=recs, status="success",
                    jobs_found=len(recs),
                    duration_ms=int((time.time() - start) * 1000),
                )
            except httpx.HTTPStatusError as e:
                last_err = f"HTTP {e.response.status_code}: {str(e)[:200]}"
                # 4xx (except 429) usually won't recover; stop retrying
                if e.response.status_code in (401, 403, 404):
                    return ConnectorResult(error=last_err, status="failed",
                                           duration_ms=int((time.time() - start) * 1000))
            except (httpx.TimeoutException, httpx.ConnectError) as e:
                last_err = f"network: {type(e).__name__}: {str(e)[:200]}"
            except Exception as e:
                last_err = f"{type(e).__name__}: {str(e)[:200]}"
            # backoff: 2^attempt + jitter, capped at 8s (with at most one retry this
            # fires at most once per source, so total worst case per source ≈ 10+8+10s)
            if attempt < max_retries:
                backoff = min(2 ** attempt + random.uniform(0, 1), 8)
                log.warning("%s attempt %d failed (%s); retrying in %.1fs",
                            self.source_name, attempt, last_err, backoff)
                time.sleep(backoff)
        return ConnectorResult(error=last_err or "unknown error", status="failed",
                               duration_ms=int((time.time() - start) * 1000))


# Registry of connector classes by type. New connectors register here.
CONNECTOR_REGISTRY: dict[str, type[BaseConnector]] = {}


def register_connector(cls):
    """Decorator: register a connector class by its connector_type."""
    CONNECTOR_REGISTRY[cls.connector_type] = cls
    return cls


def get_connector(connector_type: str) -> Optional[type[BaseConnector]]:
    return CONNECTOR_REGISTRY.get(connector_type)
