# Backend image for Shiv's Job Search.
# Serves the FastAPI app AND the static frontend (single container = simplest deploy).
FROM python:3.12-slim

# System deps for pdfplumber / Playwright (Playwright optional, installed on demand)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps first (better layer caching)
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend + frontend
COPY backend ./backend
COPY frontend ./frontend

WORKDIR /app/backend

# Create upload dir
RUN mkdir -p /app/backend/uploads

# Expose port (Render/Railway/Fly set PORT env)
ENV PORT=8000
EXPOSE 8000

# Healthcheck hits the /health endpoint
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD curl -f http://localhost:${PORT:-8000}/health || exit 1

# Run the app. The background scheduler starts inside the app (APScheduler),
# so a single process handles API + scheduler. For heavier load, split workers.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
