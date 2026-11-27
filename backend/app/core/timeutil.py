"""Time helpers.

`utcnow()` is a drop-in replacement for the deprecated `datetime.utcnow()`.
It returns a *naive* UTC datetime so it stays compatible with the tz-naive
values SQLAlchemy stores for `DateTime` columns (and with the values already
present in existing rows). Using `datetime.now(timezone.utc)` directly would
return a tz-aware value and crash arithmetic against tz-naive datetimes loaded
from the DB (`TypeError: can't subtract offset-naive and offset-aware
datetimes`), so we normalize to naive UTC here.
"""
from __future__ import annotations
from datetime import datetime, timezone

_EPOCH = timezone.utc


def utcnow() -> datetime:
    """Naive UTC now — safe replacement for `datetime.utcnow()`."""
    return datetime.now(_EPOCH).replace(tzinfo=None)
