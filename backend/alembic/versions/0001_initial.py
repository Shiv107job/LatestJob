"""initial schema bootstrap

Creates every table defined in app.models via the project's own SQLAlchemy
metadata. This is the bridge migration for a project that previously relied on
``Base.metadata.create_all`` (dev) onto Alembic-managed migrations.

For a FRESH database:    alembic upgrade head
For an EXISTING database already created by create_all:   alembic stamp head
  (marks the DB as already at this revision without re-creating tables)

Subsequent schema changes should be generated with:
  alembic revision --autogenerate -m "describe change"

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-27
"""
from alembic import op

# revision identifiers, used by Alembic.
revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def _metadata():
    # Imported lazily so the migration module imports cleanly without the app env.
    from app.core.database import Base
    from app import models  # noqa: F401  (registers tables on Base.metadata)
    return Base.metadata


def upgrade() -> None:
    bind = op.get_bind()
    _metadata().create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    _metadata().drop_all(bind=bind)
