"""Device list and per-device statistics."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.common import time_window
from app.config import Settings, get_settings
from app.db import get_db
from app.models import CleanReading
from app.schemas import DeviceOut, DeviceStatsOut
from app.services.stats import summarize

router = APIRouter(tags=["devices"])


@router.get("/devices", response_model=list[DeviceOut], summary="Devices seen in cleaned data")
def list_devices(db: Session = Depends(get_db)) -> list[DeviceOut]:
    """One row per device with its reading count and time span."""
    rows = db.execute(
        select(
            CleanReading.device_id,
            func.count(CleanReading.id),
            func.min(CleanReading.timestamp),
            func.max(CleanReading.timestamp),
            func.count(func.distinct(CleanReading.job_id)),
        )
        .group_by(CleanReading.device_id)
        .order_by(CleanReading.device_id)
    ).all()
    return [
        DeviceOut(
            device_id=device_id,
            readings=int(readings),
            first_timestamp=first,
            last_timestamp=last,
            jobs=int(jobs),
        )
        for device_id, readings, first, last, jobs in rows
    ]


@router.get(
    "/devices/{device_id}/stats",
    response_model=DeviceStatsOut,
    summary="Descriptive statistics per metric for one device",
)
def device_stats(
    device_id: str,
    from_ts: datetime | None = Query(None, alias="from", description="ISO 8601 start (inclusive)"),
    to_ts: datetime | None = Query(None, alias="to", description="ISO 8601 end (inclusive)"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DeviceStatsOut:
    """count/mean/min/max/std/median/p95 per metric over an optional window."""
    start, end = time_window(from_ts, to_ts)
    query = select(
        CleanReading.timestamp,
        *[getattr(CleanReading, column) for column in settings.sensor_columns],
    ).where(CleanReading.device_id == device_id)
    if start is not None:
        query = query.where(CleanReading.timestamp >= start)
    if end is not None:
        query = query.where(CleanReading.timestamp <= end)
    rows = db.execute(query.order_by(CleanReading.timestamp)).all()
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"no readings for device '{device_id}' in the requested window",
        )

    frame = pd.DataFrame(
        [{"timestamp": row[0], **{c: row[1 + i] for i, c in enumerate(settings.sensor_columns)}} for row in rows]
    )
    return DeviceStatsOut(
        device_id=device_id,
        from_timestamp=start,
        to_timestamp=end,
        readings=int(len(frame)),
        latest_reading_at=frame["timestamp"].max(),
        metrics=summarize(frame, settings),
    )
