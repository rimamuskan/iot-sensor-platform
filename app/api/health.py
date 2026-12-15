"""Health check."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import __version__
from app.db import get_db
from app.schemas import HealthOut

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthOut, summary="Liveness plus a database round-trip")
def health(db: Session = Depends(get_db)) -> HealthOut:
    """Return ``ok`` when the API can reach the database."""
    database = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 - reported, not raised
        database = "unreachable"
    return HealthOut(
        status="ok" if database == "ok" else "degraded",
        database=database,
        version=__version__,
        time=datetime.now(timezone.utc).replace(tzinfo=None),
    )
