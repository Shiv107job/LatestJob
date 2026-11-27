"""Application configuration. All secrets come from environment variables."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent  # repo root (4 levels up from core/)
BACKEND_DIR = Path(__file__).resolve().parent.parent.parent      # backend/

# Database: SQLite for local dev, DATABASE_URL (PostgreSQL) for production
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'shivs.db'}")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

# Auth
SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-secret-change-in-production-please-use-a-long-random-string")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24        # 24h
REFRESH_TOKEN_EXPIRE_DAYS = 7

# Resume uploads
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", BACKEND_DIR / "uploads"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# Scheduler
SCHEDULER_INTERVAL_SECONDS = int(os.getenv("SCHEDULER_INTERVAL_SECONDS", "60"))
AUTOMATION_ON_BY_DEFAULT = False

# Discovery concurrency: how many sources to fetch in parallel during one cycle.
# Sources are independent I/O-bound HTTP calls, so fanning them out cuts cycle
# time from the SUM of all source latencies (minutes, serially) to the MAX of a
# single source (~10s). 8 is a safe ceiling for these low-volume public APIs.
MAX_CONCURRENT_SOURCES = int(os.getenv("MAX_CONCURRENT_SOURCES", "8"))

# Per-cycle source cap: with a large registry (200+ boards) the FIRST cycle would
# otherwise fetch every eligible source at once and run for many minutes. This cap
# bounds each cycle; sources are ordered least-recently-run first so every source
# is still refreshed within a few cycles, well inside its 1h refresh window.
MAX_SOURCES_PER_CYCLE = int(os.getenv("MAX_SOURCES_PER_CYCLE", "30"))

# Discovery: which Greenhouse/Lever boards to poll. These are PUBLIC job-board
# API endpoints (no auth, no ToS violation). Add any company's Greenhouse slug or
# Lever company name here.
GREENHOUSE_BOARDS = [b.strip() for b in os.getenv(
    "GREENHOUSE_BOARDS",
    "airbnb,stripe,figma,notion,doordash,coinbase,datadog,cloudflare,square,plaid"
).split(",") if b.strip()]
LEVER_BOARDS = [b.strip() for b in os.getenv(
    "LEVER_BOARDS",
    "lever,figma,notion,planGrid"
).split(",") if b.strip()]

# Common technical skills used by the matcher (extend freely)
SKILL_VOCAB = [
    "Python", "Java", "Go", "Rust", "TypeScript", "JavaScript", "C++", "C#",
    "React", "Vue", "Angular", "Next.js", "Node.js", "Django", "Flask", "FastAPI",
    "Spring", "PostgreSQL", "MySQL", "Redis", "MongoDB", "DynamoDB", "Cassandra",
    "AWS", "GCP", "Azure", "Docker", "Kubernetes", "Terraform", "Ansible",
    "Kafka", "RabbitMQ", "gRPC", "GraphQL", "REST", "Microservices",
    "Machine Learning", "TensorFlow", "PyTorch", "NLP", "LLM", "Pandas", "NumPy",
    "Spark", "Airflow", "Linux", "Bash", "Git", "CI/CD", "Jenkins",
    "Elasticsearch", "S3", "Lambda", "EC2", "Kinesis", "BigQuery", "Snowflake",
    "Site Reliability", "SRE", "DevOps", "Distributed Systems", "System Design",
    "Object-Oriented", "Functional Programming", "Testing", "TDD",
]

# CORS: allow the frontend origin(s)
CORS_ORIGINS = [o.strip() for o in os.getenv(
    "CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8000"
).split(",") if o.strip()]
