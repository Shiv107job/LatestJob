#!/usr/bin/env bash
# Local dev startup: installs deps, inits the DB, runs the server.
# Use:  ./start.sh   (then open http://localhost:8000)
set -e
cd "$(dirname "$0")/backend"

echo "==> Installing dependencies..."
pip install -q -r requirements.txt

echo "==> Initializing database (SQLite)..."
python -c "from app.core.database import init_db; init_db(); print('DB ready')"

echo "==> Starting server on http://localhost:8000 ..."
echo "    (API docs at /docs, health at /health, frontend at /)"
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
