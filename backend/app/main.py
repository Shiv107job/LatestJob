"""FastAPI application entrypoint. Assembles routers, initializes DB, starts scheduler,
and serves the frontend SPA."""
import os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session
from .core.database import init_db, get_db
from .core.config import CORS_ORIGINS, BASE_DIR
from .services import scheduler as sched
from . import models
from .api import auth, resumes, jobs, applications, automation, settings, analytics, sources


FRONTEND_DIR = BASE_DIR / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # startup
    init_db()
    # seed the source registry + employer career-page directory (idempotent)
    from .core.database import SessionLocal
    from .services.registry import register_default_sources
    from .services.employers import seed_employers
    _db = SessionLocal()
    try:
        register_default_sources(_db)
        seed_employers(_db)
    finally:
        _db.close()
    sched.start_scheduler()
    yield
    # shutdown
    sched.stop_scheduler()


app = FastAPI(
    title="Shiv's Job Search API",
    description="Continuously running U.S. job discovery & application management platform.",
    version="1.0.0", lifespan=lifespan,
)

# CORS. NOTE: ``allow_origins`` MUST be a concrete list when
# ``allow_credentials=True`` — combining ``["*"]`` with credentials is an invalid
# configuration that browsers refuse (and Starlette silently mangles). We list the
# explicit origins from config; the SPA served by this same app is same-origin and
# does not need CORS at all. Add real frontend origins via the CORS_ORIGINS env var.
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Add baseline defensive security headers to every response."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy",
                                "geolocation=(), microphone=(), camera=(), payment=()")
    # HSTS only does something over HTTPS, but it is harmless on HTTP and correct
    # for any production deployment behind TLS.
    response.headers.setdefault("Strict-Transport-Security",
                                "max-age=31536000; includeSubDomains")
    return response


@app.exception_handler(HTTPException)
async def http_exc_handler(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code,
                        content={"error": exc.detail, "code": f"HTTP_{exc.status_code}"})


# ---- API v1 routers ----
API_PREFIX = "/api/v1"
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(resumes.router, prefix=API_PREFIX)
app.include_router(jobs.router, prefix=API_PREFIX)
app.include_router(applications.router, prefix=API_PREFIX)
app.include_router(automation.router, prefix=API_PREFIX)
app.include_router(settings.router, prefix=API_PREFIX)
app.include_router(analytics.analytics_router, prefix=API_PREFIX)
app.include_router(analytics.activity_router, prefix=API_PREFIX)
app.include_router(sources.router, prefix=API_PREFIX)


@app.get("/health")
def health():
    return {"status": "ok", "service": "shivs-job-search", "version": "1.0.0"}


@app.get(f"{API_PREFIX}/activity/sse")
async def activity_sse(request: Request, db: Session = Depends(get_db)):
    """Minimal SSE endpoint: emits the latest activity every few seconds. (Token passed as
    query param for EventSource compatibility.)"""
    from sse_starlette.sse import EventSourceResponse
    import asyncio, time
    from .core.security import decode_token
    token = request.query_params.get("token")
    payload = decode_token(token) if token else None
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid token")

    async def gen():
        last_id = 0
        while True:
            if await request.is_disconnected():
                break
            uid = int(payload.get("sub"))
            rows = db.query(models.ActivityEvent).filter(
                models.ActivityEvent.user_id == uid, models.ActivityEvent.id > last_id
            ).order_by(models.ActivityEvent.id.desc()).limit(20).all()
            for e in reversed(rows):
                yield {"event": "activity", "data": f'{{"id":{e.id},"message":"{e.message}"}}'}
                last_id = max(last_id, e.id)
            await asyncio.sleep(5)

    # sse-starlette is optional; if not installed, return a plain JSON fallback
    try:
        return EventSourceResponse(gen())
    except Exception:
        raise HTTPException(status_code=501, detail="SSE not available; use GET /api/v1/activity")


# ---- Serve frontend (SPA) ----
if FRONTEND_DIR.exists():
    # mount static assets if present
    assets = FRONTEND_DIR / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/{full_path:path}")
    async def spa(full_path: str):
        """Catch-all: serve index.html for any non-API path (SPA routing)."""
        if full_path.startswith("api/") or full_path == "health":
            raise HTTPException(status_code=404)
        # serve a real file if it exists, else index.html
        candidate = FRONTEND_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        index = FRONTEND_DIR / "index.html"
        if index.exists():
            return FileResponse(str(index))
        raise HTTPException(status_code=404, detail="Frontend not built. See README.")
else:
    @app.get("/")
    def root():
        return {"message": "Shiv's Job Search API is running. Frontend not present.",
                "docs": "/docs", "health": "/health"}
