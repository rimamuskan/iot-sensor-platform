"""Shared helpers for the routers: pagination and time-window parsing."""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException, Query, status

from app.config import get_settings
from app.services.validation import to_naive_utc

_settings = get_settings()

PAGE_QUERY = Query(1, ge=1, description="1-based page number")
PAGE_SIZE_QUERY = Query(
    _settings.default_page_size,
    ge=1,
    le=_settings.max_page_size,
    description=f"Rows per page (max {_settings.max_page_size})",
)


def time_window(
    from_ts: datetime | None = None, to_ts: datetime | None = None
) -> tuple[datetime | None, datetime | None]:
    """Validate a ``from``/``to`` pair and normalise it to naive UTC."""
    start = to_naive_utc(from_ts) if from_ts else None
    end = to_naive_utc(to_ts) if to_ts else None
    if start and end and start > end:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="'from' must be earlier than or equal to 'to'",
        )
    return start, end
