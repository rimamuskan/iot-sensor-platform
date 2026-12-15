"""Anomaly listing with filters and pagination."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.common import PAGE_QUERY, PAGE_SIZE_QUERY, time_window
from app.config import Settings, get_settings
from app.db import get_db
from app.models import Anomaly
from app.schemas import AnomalyListOut, AnomalyOut

router = APIRouter(tags=["anomalies"])


@router.get("/anomalies", response_model=AnomalyListOut, summary="Flagged readings, newest first")
def list_anomalies(
    device_id: str | None = Query(None, description="Filter by device"),
    metric: str | None = Query(None, description="temperature | vibration | humidity"),
    from_ts: datetime | None = Query(None, alias="from"),
    to_ts: datetime | None = Query(None, alias="to"),
    page: int = PAGE_QUERY,
    page_size: int = PAGE_SIZE_QUERY,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AnomalyListOut:
    """Paginated anomalies, filterable by device, metric and time window."""
    if metric is not None and metric not in settings.sensor_columns:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"unknown metric '{metric}'; expected one of {list(settings.sensor_columns)}",
        )
    start, end = time_window(from_ts, to_ts)

    conditions = []
    if device_id is not None:
        conditions.append(Anomaly.device_id == device_id)
    if metric is not None:
        conditions.append(Anomaly.metric == metric)
    if start is not None:
        conditions.append(Anomaly.timestamp >= start)
    if end is not None:
        conditions.append(Anomaly.timestamp <= end)

    count_query = select(func.count()).select_from(Anomaly)
    rows_query = select(Anomaly)
    for condition in conditions:
        count_query = count_query.where(condition)
        rows_query = rows_query.where(condition)

    total = db.execute(count_query).scalar_one()
    rows = (
        db.execute(
            rows_query.order_by(Anomaly.timestamp.desc(), Anomaly.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return AnomalyListOut(
        total=int(total),
        page=page,
        page_size=page_size,
        items=[AnomalyOut.model_validate(row) for row in rows],
    )
