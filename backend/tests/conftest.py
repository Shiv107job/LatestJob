"""Shared pytest fixtures."""
import os, sys
import pytest
from pathlib import Path

# Ensure backend package importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Use a fresh in-memory test DB
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "test-secret-key"

from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.core.ratelimit import limiter  # noqa: E402
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Reset the in-memory rate limiter before every test so the cross-test
    request count never trips the brute-force threshold (tests share one process)."""
    limiter.reset()
    yield
    limiter.reset()


@pytest.fixture(scope="function")
def db():
    """Fresh DB per test."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def client():
    """TestClient with a fresh DB. Disable the background scheduler by not starting it."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    # TestClient lifespan starts scheduler; that's fine for in-memory.
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def db_session():
    """A raw DB session on the shared in-memory engine, with fresh tables. Use for
    tests that call service-layer functions directly (recovery, registry) without the
    HTTP layer."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def auth_token(client):
    """Register a user and return {token, user, headers}."""
    r = client.post("/api/v1/auth/register",
                    json={"email": "test@example.com", "password": "password123", "full_name": "Test User"})
    assert r.status_code == 201, r.text
    token = r.json()["access_token"]
    return {"token": token, "user": r.json()["user"],
            "headers": {"Authorization": f"Bearer {token}"}}
