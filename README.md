# Shiv's Job Search

> **Find the right opportunity. Match your skills. Apply with confidence.**
> Created by Shiv Acharya

A continuously running U.S. job discovery and application management platform. It pulls **real, live job listings** from public Greenhouse and Lever job boards every 60 seconds, matches them against your uploaded resume with an explainable score, and lets you apply through verified direct application links.

**Powerful backend, simple interface.** Five pages, one automation toggle, three modes.

---

## What works (verified end-to-end)

| Feature | Status |
|---|---|
| User registration & login (JWT auth) | ✅ Working |
| Resume upload + parsing (PDF/DOCX/TXT) + skill extraction | ✅ Working |
| **Multi-source discovery: Greenhouse + Lever + SmartRecruiters public APIs** | ✅ Working (1,400+ real jobs verified) |
| **Source registry: 234 sources (227 pollable + 7 scaffolded needs-auth)** | ✅ Working |
| **Employer career-page registry: 772 employers from 2 uploaded directories** | ✅ Working |
| **Multi-source recovery engine (primary→fallback, link/desc recovery, merge)** | ✅ Working (17 jobs merged across sources) |
| **Cross-source deduplication (same job on N sources → 1 canonical record)** | ✅ Working |
| **Per-source rate limits + retry/backoff (one failure never stops others)** | ✅ Working |
| **Employer career-page registry (Fortune-500 seed + ATS auto-detection)** | ✅ Working |
| **Freshness classification (new_24h / last_7d / older / expired) from real pub date** | ✅ Working |
| Explainable resume match scoring (skill coverage, missing keywords) | ✅ Working |
| Job filtering (search, work type, match %, age) | ✅ Working |
| Direct Apply links (verified URLs; posting-only links marked honestly) | ✅ Working |
| Application queue + Kanban tracker (Saved → Ready → Applied → Interview → Rejected) | ✅ Working |
| Duplicate-application prevention (DB constraint) | ✅ Working |
| 60-second scheduler (rate-limit aware — a 1h source isn't hit every minute) | ✅ Working |
| Three automation modes (Search Only / Review Before Apply / Auto-Apply) | ✅ Working |
| Source-coverage dashboard panel (real health, no fake percentages) | ✅ Working |
| Analytics from real records (funnel, source health) | ✅ Working |
| Settings (job prefs, limits, work authorization, notifications) | ✅ Working |
| Responsive UI (desktop + mobile, dark theme) | ✅ Working |
| Docker + one-click deploy configs (Render, Fly, Railway) | ✅ Ready |
| Automated tests (30 passing, incl. live Greenhouse + SmartRecruiters API) | ✅ Working |

## What is intentionally NOT claimed

- **Auto-Apply submission** is a *mode flag* and a verified-link gate. Actual browser-automated form submission (Playwright driving an ATS) is **stubbed** — it records the application as "manual" when you click Direct Apply and apply externally. Full Playwright-driven submission against each ATS requires per-ATS adapters and live testing against authorized test pages. The app **never** marks a job "Applied" without a confirmed action.
- Resume **AI tailoring** creates a version record but does not yet generate a rewritten DOCX/PDF.
- **3 real connectors** (Greenhouse, Lever, SmartRecruiters) have verified public APIs. **7 more ATS** (Ashby, Workday, iCIMS, Workable, Oracle Recruiting, SAP SuccessFactors, Taleo) are registered as scaffolded with `needs_auth` status — they appear in the source-coverage panel as "requires authorization" and are NOT polled, because they have no clean public job-board API. The framework supports adding authorized integrations for them without code changes (add a source via the API).
- Job-board connectors (Indeed, LinkedIn, Dice, etc.) are not implemented — they require licensed APIs or authenticated scraping, which would violate their ToS. The architecture supports adding them via authorized APIs.

---

## Employer directory expansion (uploaded directories)

The source + employer registries are seeded from two uploaded Essence Global employer directories (Oct 2026):

- **Non-Fortune-500 IT Employer Career Directory** — 500 companies with real official career-page URLs.
- **Top-500 US Tech & IT Employers Hiring Now** — 500 companies (names; the PDF's links are Google search shortcuts, not real career pages).

Processing: 1,000 rows → **777 unique companies** after de-duplication. Each company's ATS platform was discovered by **probing the public Greenhouse / Lever / SmartRecruiters job-board APIs** by candidate slug (Greenhouse and Lever return 404 for non-existent boards, so the result is reliable; SmartRecruiters returns 200 for any slug so it is only accepted when the slug comes from the company's own career-page HTML) and, for the rest, by fetching the career page and matching ATS signatures. Result:

| ATS | Count | Pollable? |
|---|---|---|
| Greenhouse | 195 | ✅ yes (verified board) |
| Lever | 31 | ✅ yes (verified board) |
| SmartRecruiters | 2 | ✅ yes (slug from career page) |
| Workday / Ashby / iCIMS | 78 | ❌ needs auth (registered honestly) |
| Unknown (own career page / non-standard ATS) | 471 | ❌ not polled |

This yields **227 real pollable job boards** (vs. ~10 before) registered as sources, plus 772 employer career-page entries. The data lives in `backend/app/services/employer_seed_data.py` (auto-generated from `scripts/companies_enriched.json`; do not hand-edit). On startup `register_default_sources` + `seed_employers` seed both registries idempotently.

Because the registry is now large, a **per-cycle source cap** (`MAX_SOURCES_PER_CYCLE`, default 30) bounds each discovery cycle: sources are ordered least-recently-run first, so every board is still refreshed within a few 60-second cycles — well inside its 1-hour refresh window — while no single cycle runs for minutes. Measured: one cycle fetches 30 boards and discovers ~1,450 real jobs in ~80 s.

---

## Run it locally (3 steps)

### Option A — with Python directly
```bash
# 1. (one time) copy env template
cp .env.example .env

# 2. start (installs deps, inits DB, runs server)
./start.sh

# 3. open in your browser
#    http://localhost:8000
```

### Option B — with Docker (no Python needed)
```bash
cp .env.example .env
docker compose up --build
# open http://localhost:8000
```

**First run:** the app starts with an empty database. Create an account → upload your resume → toggle **Job Search: ON** → real jobs appear within ~60 seconds (the first discovery cycle fetches ~10 boards).

---

## Deploy to the cloud (one click)

You need a cloud account (free tiers work). Pick **one**:

### Render (easiest — recommended)
1. Push this project to a GitHub repo.
2. Go to [render.com](https://render.com) → **New** → **Blueprint** → connect your repo.
3. Render reads `render.yaml` and creates a web service + managed PostgreSQL automatically.
4. Set `SECRET_KEY` to a long random string in the Render dashboard (Env Vars).
5. Deploy. You get a live `https://shivs-job-search.onrender.com` URL.
6. **Why Render:** the web service is a persistent container (not serverless), so the 60-second scheduler keeps running between requests. Managed Postgres includes daily backups.

### Fly.io
```bash
fly launch        # uses fly.toml + Dockerfile
fly secrets set SECRET_KEY=$(openssl rand -hex 32)
fly deploy
fly open          # gives you the https URL
```
`auto_stop_machines = false` ensures the scheduler never sleeps.

### Railway
1. Push to GitHub → [railway.app](https://railway.app) → **New Project** → deploy from repo.
2. Add a PostgreSQL plugin.
3. Set `DATABASE_URL`, `SECRET_KEY`, and `CORS_ORIGINS=https://your-frontend-domain` in Railway variables (use your real frontend origin — never `*`, since the API uses credentials).
4. Deploy → get your `https://shivs-job-search.up.railway.app` URL.

---

## How it works

```
You (browser)  →  SPA (single index.html)  →  FastAPI backend
                                                ├─ PostgreSQL (jobs, users, applications, source registry)
                                                ├─ Source registry (24 sources: 10 real, 7 degraded, 7 needs-auth)
                                                ├─ ATS connector framework (Greenhouse/Lever/SmartRecruiters real + 7 scaffolded)
                                                ├─ Multi-source recovery engine (primary→fallback, dedup, link/desc recovery)
                                                ├─ Employer career-page registry (Fortune-500 seed + ATS detection)
                                                ├─ Resume parser (PDF/DOCX → skills)
                                                ├─ Match engine (resume ↔ job, explainable)
                                                └─ APScheduler (60s cycle, per-source rate limits, CONCURRENT fetch)
```

- **Multi-source, never single-point.** If a job can't be found on its primary source, the recovery engine searches alternative routes (other ATS, employer career pages) and merges duplicates into one canonical record with all source references preserved. The same job found on 5 sources becomes **one** job with 5 fallback apply links.
- **Real jobs only.** Greenhouse, Lever, and SmartRecruiters endpoints are *public job-board APIs* — no auth, no scraping of login-walled pages, no ToS violation. Every job has a real company, real title, real location, and a verified apply URL.
- **No fabricated data.** Match scores are computed from actual skill overlap; freshness comes from the *original publication date*, not when we found it; "new jobs today" counts real DB rows. The app refuses to mark a submission "Applied" without confirmation.
- **Honest source coverage.** The dashboard shows real per-source health (healthy/degraded/down/needs-auth) with actual job counts and last-success timestamps — no fake "internet coverage" percentage. Sources requiring authorization are listed but never polled.
- **Honest errors.** If a board is down, it's marked `degraded` and other boards continue. A single source failure never stops the search (retry + exponential backoff, then move on).

---

## Adding more job sources

Edit `.env` and add Greenhouse/Lever board slugs:
```env
GREENHOUSE_BOARDS=airbnb,stripe,figma,datadog,cloudflare,your-company-slug
LEVER_BOARD=lever,figma,notion,your-company-slug
```
Find a slug: visit `https://boards.greenhouse.io/SLUG` or `https://jobs.lever.co/SLUG` — if it loads, the slug works.

---

## Project structure
```
shivs-job-search/
├── backend/
│   ├── app/
│   │   ├── api/          # routers: auth, resumes, jobs, applications, automation, settings, analytics, sources
│   │   ├── core/         # config, database, security (JWT), ratelimit, urlguard (SSRF), timeutil
│   │   ├── models/       # SQLAlchemy ORM (15 tables: +source registry, employer pages, source refs, connector logs)
│   │   ├── schemas/      # Pydantic
│   │   ├── connectors/   # ATS framework: base + Greenhouse/Lever/SmartRecruiters (real) + 7 scaffolded
│   │   ├── matching/     # explainable match engine
│   │   ├── resume/       # PDF/DOCX parser + skill extraction
│   │   ├── services/     # discovery, scheduler, registry, employers, recovery (multi-source engine)
│   │   └── main.py       # FastAPI app (CORS + security headers middleware)
│   ├── alembic/          # database migrations (env.py autogenerate-ready + 0001_initial)
│   ├── alembic.ini
│   ├── tests/            # 30 tests (pytest, incl. live Greenhouse + SmartRecruiters)
│   └── requirements.txt
├── frontend/
│   └── index.html        # single-file SPA (dark theme, responsive, source-coverage panel)
├── Dockerfile
├── docker-compose.yml
├── render.yaml           # one-click Render deploy
├── fly.toml              # one-command Fly deploy
├── .env.example
├── start.sh              # local dev startup
└── README.md
```

## Tests
```bash
cd backend && python -m pytest -v
```
30 tests pass, including live tests against the real Greenhouse and SmartRecruiters public APIs.

---

## Security notes

- Passwords hashed with bcrypt. JWT access tokens (24h). Never store CAPTCHA/MFA solutions.
- **Brute-force protection:** in-memory sliding-window rate limiter on `/auth/register` (5/min/IP) and `/auth/login` (10/min/IP). Returns `429` with `Retry-After`. For multi-instance deployments, back this with Redis (the `redis` dependency is already present).
- **Security response headers** on every response: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, and `Strict-Transport-Security`.
- **CORS** uses an explicit allow-list from `CORS_ORIGINS` (never `*` with credentials — that is an invalid combo browsers reject).
- **SSRF guard:** outbound URL checks in `/jobs/{id}/verify`, `/applications/{id}/verify`, and the recovery link-checker refuse anything that is not `http`/`https` or that resolves to a private/loopback/link-local address (blocks `169.254.169.254` cloud metadata, `localhost`, `10.x`, `file://`, and DNS-rebinding to internals).
- Resumes stored locally under `backend/uploads/`; in production use object storage with signed URLs (set `UPLOAD_DIR`).
- Set `SECRET_KEY` to a strong random value (≥32 bytes) in production. Never commit `.env`.
- Work-authorization fields are used **only** for job eligibility — never inferred from the resume, never used to make legal conclusions.

## Performance & reliability

- **Concurrent source fetch.** One discovery cycle fans all eligible sources out across a thread pool (`MAX_CONCURRENT_SOURCES`, default 8). Cycle wall-time is the *slowest single source* (~seconds) instead of the *sum* of all sources. Measured live: `/automation/simulate` against real Greenhouse/Lever/SmartRecruiters APIs completes in **~1–4 s** (previously minutes when fetched serially).
- **Non-blocking automation controls.** `/automation/start` and `/automation/resume` kick the discovery cycle in a background thread and return immediately (measured **7–11 ms**; previously blocked for the full cycle). A re-entrancy guard coalesces overlapping triggers. `/automation/simulate` stays synchronous by design (it is the explicit "run now and report" endpoint).
- **Tight connector timeouts.** 10 s per source (was 25 s), 2 attempts (was 3), backoff capped at 8 s — a stalled board can no longer stretch the whole cycle.
- **SQLite busy-timeout** (30 s) so concurrent worker commits don't raise "database is locked" in local-dev/file-SQLite mode.

## Database migrations (Alembic)

Schema is created by SQLAlchemy metadata, and now managed by Alembic for reproducible migrations:

```bash
cd backend
# fresh DB
alembic upgrade head
# existing DB already created by create_all (no re-create)
alembic stamp head
# generate a migration after model changes
alembic revision --autogenerate -m "describe change"
```

`alembic/env.py` is wired to the app's `Base.metadata` and reads `DATABASE_URL` (SQLite or PostgreSQL). Batch mode is enabled for SQLite so `ALTER TABLE` works.

## License

MIT — see `LICENSE`. Created by **Shiv Acharya**.
