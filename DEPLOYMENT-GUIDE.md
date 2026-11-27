# How to Put Shiv's Job Search on the Internet
### (A guide for non-technical users)

You have the complete, working app. Now it needs to live on the internet so you
can open it from any browser, any time — even when your laptop is off. Here's how,
in plain English. **You do not need to write any code.**

---

## Before you start: what you need

1. **A GitHub account** (free) — github.com
2. **A cloud account** (free tier is fine) — pick Render (recommended), Fly.io, or Railway
3. **About 15 minutes**

That's it. No coding.

---

## Step 1 — Put the project on GitHub

1. Go to github.com and sign in.
2. Click the **+** in the top-right → **New repository**.
3. Name it `shivs-job-search`. Leave it **Public**. Click **Create repository**.
4. Click **uploading an existing file** (the link near the top).
5. Drag the **entire contents of this project folder** into the box.
   (Everything: `backend/`, `frontend/`, `Dockerfile`, `docker-compose.yml`,
   `render.yaml`, `fly.toml`, `.env.example`, `start.sh`, `README.md`, `LICENSE`.)
6. Scroll down, click **Commit changes**.

Your code is now on GitHub.

---

## Step 2 — Deploy (pick ONE option below)

### Option A — Render (easiest, recommended)

1. Go to **render.com** and sign up (you can sign in with GitHub).
2. Click **New +** → **Blueprint**.
3. Select your `shivs-job-search` repo. Render reads the `render.yaml` file
   automatically and knows what to build.
4. It will show you two things it wants to create: a **Web Service** and a
   **PostgreSQL database**. Click **Apply**.
5. While it's building, click on the **Web Service** → **Environment** tab.
   Find `SECRET_KEY` and paste in a long random word (anything 30+ characters
   is fine, e.g. `shivs-secret-key-change-this-to-something-long-2026`).
6. Wait ~5 minutes for the build to finish (watch the **Events** tab).
7. When it says **Live**, click the URL at the top
   (looks like `https://shivs-job-search.onrender.com`).

**That's your website.** Bookmark it.

### Option B — Fly.io

1. Install Fly: follow `fly.io/docs/hands-on/install-flyctl`
2. Open a terminal in the project folder and run:
   ```
   fly launch
   ```
   (Answer "yes" to everything it asks.)
3. Run:
   ```
   fly secrets set SECRET_KEY=shivs-secret-key-change-this-2026
   fly deploy
   ```
4. Run `fly open` — your browser opens the live site.

### Option C — Railway

1. Go to **railway.app**, sign in with GitHub.
2. **New Project** → **Deploy from GitHub repo** → pick `shivs-job-search`.
3. Click **+ New** → **Database** → **PostgreSQL**.
4. Go to your service's **Variables** tab → add:
   - `DATABASE_URL` = (copy from the PostgreSQL plugin's "Connect" tab)
   - `SECRET_KEY` = `shivs-secret-key-change-this-2026`
   - `CORS_ORIGINS` = `*`
5. Click **Deploy**. Wait for the green checkmark.
6. Click **Settings** → **Networking** → **Generate Domain**.

---

## Step 3 — Use it for the first time

1. Open your new website URL.
2. Click **Sign up** → enter your email + a password + your name.
3. Go to **Resume** → **Upload Resume** → pick your resume PDF/DOCX.
   (You'll see the skills it extracted.)
4. Go to **Settings** → set your target job titles, locations, min match score.
   Click **Save settings**.
5. Go to **Dashboard** → flip **Job Search: ON**.
6. Wait about 60 seconds. Real jobs appear in **Find Jobs** and on the dashboard.
7. Click **Direct Apply** on any job to open the real employer application page.

The search now runs every 60 seconds automatically, even when you close your laptop.

---

## If something goes wrong

- **"Application error"** on Render → click your Web Service → **Logs** tab.
  The most common fix: make sure `SECRET_KEY` is set in Environment.
- **No jobs appearing** → make sure you uploaded a resume first (matching needs it),
  and that **Job Search is ON**.
- **Slow first load** → the very first discovery cycle fetches ~10 job boards;
  give it 60–90 seconds.

---

## What you get vs. what needs more work

| Works right now | Needs more work |
|---|---|
| Real job discovery (Greenhouse + Lever) | Browser-auto-filling ATS forms (Playwright) |
| Resume parse + explainable match score | AI-rewritten tailored resumes (DOCX) |
| Direct Apply links (verified) | Workday/iCIMS/SmartRecruiters connectors |
| Application tracker + duplicate prevention | Cover-letter generation |
| 60s scheduler, persistent on cloud | Auto-submit in "Auto-Apply" mode |

The app is **honest**: it will never fake a job, fake a confirmation, or mark
something "Applied" unless you actually applied. Auto-Apply today opens the real
application page for you; full automatic form-filling is the next phase.
