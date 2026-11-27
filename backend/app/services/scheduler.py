"""Background scheduler: runs a discovery cycle every 60 seconds for users who have
automation ON. Runs in-process inside the FastAPI app (persistent container — NOT a
serverless function). Respects per-source rate limits naturally because each source is
fetched once per cycle."""
from __future__ import annotations
import threading, logging
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from ..core.config import SCHEDULER_INTERVAL_SECONDS
from ..core.database import SessionLocal
from ..core.timeutil import utcnow
from .. import models
from .discovery import run_discovery_cycle, log_activity

log = logging.getLogger("shivs.scheduler")
_scheduler: BackgroundScheduler | None = None
_last_run_at = None
_last_run_stats: dict | None = None
_lock = threading.Lock()
# Guards against stacking background cycles: if the user spams /automation/start,
# only one background cycle runs at a time; the rest are coalesced.
_bg_lock = threading.Lock()
_bg_running = False


def _cycle():
    """One scheduled tick. Only runs discovery if at least one user has automation ON.
    Even when no user has automation on, we still do nothing (saves external calls)."""
    global _last_run_at, _last_run_stats
    db = SessionLocal()
    try:
        # only run if some user has automation on
        active = db.query(models.UserSettings).filter(models.UserSettings.automation_on == True).count()
        if active == 0:
            return
        stats = run_discovery_cycle(db, user_id=None)
        with _lock:
            _last_run_at = utcnow()
            _last_run_stats = stats
        log.info("discovery cycle: %s", stats)
    except Exception as e:
        log.exception("discovery cycle failed: %s", e)
    finally:
        db.close()


def get_last_run() -> dict | None:
    with _lock:
        if not _last_run_at:
            return None
        return {"last_run_at": _last_run_at, "stats": _last_run_stats,
                "next_run_in_seconds": SCHEDULER_INTERVAL_SECONDS}


def start_scheduler():
    global _scheduler
    if _scheduler is not None:
        return
    _scheduler = BackgroundScheduler(timezone="UTC")
    _scheduler.add_job(_cycle, IntervalTrigger(seconds=SCHEDULER_INTERVAL_SECONDS),
                       id="discovery", max_instances=1, coalesce=True)
    _scheduler.start()
    log.info("scheduler started (interval=%ss)", SCHEDULER_INTERVAL_SECONDS)


def stop_scheduler():
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def trigger_cycle_now() -> dict:
    """Force an immediate discovery cycle SYNCHRONOUSLY and return the stats. Used by
    /automation/simulate (which is an explicit 'run now and report' endpoint). For
    /automation/start and /resume use trigger_cycle_now_async() instead so the request
    does not block on a (potentially multi-second) discovery cycle."""
    db = SessionLocal()
    try:
        stats = run_discovery_cycle(db, user_id=None)
        global _last_run_at, _last_run_stats
        with _lock:
            _last_run_at = utcnow()
            _last_run_stats = stats
        return stats
    finally:
        db.close()


def trigger_cycle_now_async() -> bool:
    """Kick a discovery cycle in a BACKGROUND thread and return immediately.
    Returns True if a cycle was started, False if one was already running (coalesced).
    This is what /automation/start and /automation/resume call so the endpoint responds
    in milliseconds instead of blocking for the full discovery cycle (which, before this
    fix, made /automation/start hang for minutes on a slow/no network)."""
    global _bg_running
    if not _bg_lock.acquire(blocking=False):
        # A cycle is already starting up — don't stack another
        return False
    try:
        if _bg_running:
            return False
        _bg_running = True
    except Exception:
        _bg_lock.release()
        raise
    _bg_lock.release()

    def _runner():
        global _bg_running
        try:
            trigger_cycle_now()
        except Exception as e:
            log.exception("background discovery cycle failed: %s", e)
        finally:
            _bg_running = False

    t = threading.Thread(target=_runner, name="discovery-bg", daemon=True)
    t.start()
    return True
