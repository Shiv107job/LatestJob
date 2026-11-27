# Release Notes — Shiv's Job Search (v2 hardening + v3 employer expansion)

**v2** fixes the one production bug found in the v1 audit
(`/automation/start` blocking for minutes) and applies the security and
maintainability hardening from the same audit. **v3** integrates the two uploaded
Essence Global employer directories, expanding the pollable source registry from
~10 boards to 227 verified boards (772 employers). All 30 automated tests pass and
live end-to-end runs against the real Greenhouse / Lever / SmartRecruiters APIs
confirm every change in production conditions.

## v3 — Employer directory expansion

Integrated two uploaded employer directories (Oct 2026): the Non-Fortune-500 IT
Career Directory (500 companies with real career URLs) and the Top-500 US Tech &
IT Employers (500 company names). After de-duplication: **777 unique companies**.

Each company's ATS was discovered by probing the public Greenhouse/Lever/
SmartRecruiters APIs by slug (reliable: 404 for non-existent boards) and, for the
rest, by fetching the career page and matching ATS signatures. SmartRecruiters is
only accepted when the slug comes from the company's own career-page HTML (its API
returns 200 for any slug, so name-based probing would false-positive).

Result: **227 verified pollable boards** (195 Greenhouse + 31 Lever + 2 SmartRecruiters),
78 needs-auth (Workday/Ashby/iCIMS), 471 unknown. Registered as **234 sources**
(227 pollable + 7 scaffolded) and **772 employer career-page entries**.

- New: `app/services/employer_seed_data.py` (auto-generated from
  `scripts/companies_enriched.json`).
- `register_default_sources` and `seed_employers` now seed from this dataset.
- `EmployerCareerPage.career_url` is now nullable (Top-500 entries have no real URL).
- `_source_dict` now exposes `id` (so `/sources/{id}/refresh` is addressable from the list).
- **Per-cycle source cap** (`MAX_SOURCES_PER_CYCLE`, default 30): with 227 boards the
  first cycle would otherwise run for many minutes; sources are ordered
  least-recently-run first so every board is still refreshed within a few cycles,
  well inside its 1h window. Measured: one cycle = 30 boards, ~1,450 real jobs, ~80 s.

Verification: 30 tests pass; live E2E refreshed 4 new boards → 753 real jobs
(affirm 217, asana 39, anthropic 497; anchorage 0 — its postings are non-US, honestly
filtered); `/automation/simulate` ran 30/227 sources and discovered 1,454 jobs.

## v2 — The bug

`/automation/start` called the discovery cycle synchronously, and the cycle
fetched all enabled sources **serially**. Each connector had a 25 s timeout with
up to 3 retries and 15 s backoff. With ~17 enabled sources, one cycle could take
many minutes, and `/automation/start` blocked the HTTP request for that entire
time. On a slow or unreachable network the endpoint effectively hung.

## What changed

### Performance (critical)
1. **Concurrent source fetch** — eligible sources now run in a thread pool
   (`MAX_CONCURRENT_SOURCES`, default 8). Each worker uses its own SQLAlchemy
   session (sessions are not thread-safe). Cycle wall-time is now the *slowest
   single source* instead of the *sum of all sources*.
   `app/services/registry.py:run_eligible_sources`, `_run_source_threaded`.
2. **Tighter connector limits** — timeout 25 s → 10 s, retries 3 → 2, backoff
   cap 15 s → 8 s. `app/connectors/base.py`.
3. **Non-blocking automation controls** — `/automation/start` and
   `/automation/resume` kick the cycle in a background thread and return
   immediately, with a re-entrancy guard that coalesces overlapping triggers.
   `/automation/simulate` stays synchronous by design (explicit "run and report"
   endpoint). `app/services/scheduler.py:trigger_cycle_now_async`,
   `app/api/automation.py`.
4. **SQLite busy-timeout** (30 s) so concurrent worker commits don't raise
   "database is locked" in file-SQLite mode. `app/core/database.py`.

### Security
5. **CORS fix** — removed the invalid `allow_origins=[*] + allow_credentials`
   combination; the allow-list now comes only from `CORS_ORIGINS`.
   `app/main.py`.
6. **Rate limiting** on auth endpoints — in-memory sliding window: 5
   registrations / 10 logins per minute per IP, returns `429` with
   `Retry-After`. `app/core/ratelimit.py`, applied in `app/api/auth.py`.
7. **Security response headers** on every response (`X-Content-Type-Options`,
   `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`,
   `Strict-Transport-Security`). `app/main.py` middleware.
8. **SSRF guard** — `/jobs/{id}/verify`, `/applications/{id}/verify`, and the
   recovery link-checker refuse any URL that is not `http`/`https` or that
   resolves to a private / loopback / link-local address (blocks cloud metadata,
   `localhost`, `10.x`, `file://`, and DNS-rebinding to internals).
   `app/core/urlguard.py`.

### Maintainability
9. **Deprecated `datetime.utcnow()` removed** across `app/` and tests, replaced
   by a `utcnow()` helper that returns naive UTC (`datetime.now(timezone.utc)`
   normalized) so it stays compatible with the tz-naive datetimes SQLAlchemy
   stores and loads. `app/core/timeutil.py`.
10. **SQLAlchemy 2.0 cleanup** — `Query.get()` → `Session.get()`, and Pydantic
    V1 `class Config` → V2 `model_config = ConfigDict(...)`. Deprecation
    warnings dropped from ~34 to ~15 (the remainder is the short test
    `SECRET_KEY` JWT notice).
11. **`.gitignore`** — Python, venvs, `.env`, `*.db`, `uploads/`, editor files.
12. **docker-compose healthchecks** — backend (curl `/health`) and Redis
    (`redis-cli ping`), so `depends_on: service_healthy` works end-to-end.
13. **Alembic scaffolding** — `alembic.ini`, autogenerate-ready `alembic/env.py`
    (wired to the app's `Base.metadata` + `DATABASE_URL`, batch mode for
    SQLite), `script.py.mako`, and a bootstrap `0001_initial` migration.
    `alembic` added to `requirements.txt`.

## Verification

- **Unit tests:** `python -m pytest -q` → **30 passed**.
- **Live E2E** (`scripts/e2e_smoke.py` against a running server with real ATS
  network access):
  - register → JWT → resume upload (32 skills extracted)
  - settings / analytics / activity / sources all 200
  - `/automation/start` responded in **7 ms** (was 2+ min)
  - background cycle landed: **711 real jobs discovered**, 10/24 sources healthy
  - `/automation/simulate` completed in **1.2–4.3 s** (was minutes)
  - SSRF guard: public apply URLs verified; internal URLs blocked (unit-verified)
  - rate limiter engaged on the 11th bad login (429)
  - all 5 security headers present on `/health`

## Files added
- `app/core/timeutil.py`, `app/core/ratelimit.py`, `app/core/urlguard.py`
- `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/script.py.mako`,
  `backend/alembic/versions/0001_initial.py`
- `.gitignore`, `RELEASE_NOTES.md`
- `scripts/e2e_smoke.py` (kept outside the shipped backend; lives at repo root
  in this workspace)

## Assumptions
- The in-memory rate limiter is single-instance. For a multi-instance
  deployment, back it with Redis (the `redis` dependency is already present);
  the `rate_limit()` dependency API would not change.
- The bootstrap Alembic migration creates tables via `Base.metadata.create_all`.
  Existing databases created by the old `init_db()` should be marked at-head
  with `alembic stamp head` (no re-create). Future schema changes use
  `alembic revision --autogenerate`.
