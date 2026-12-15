"""Quality report endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import IngestionJob, JobStatus
from app.schemas import QualityReportOut
from app.services.quality import build_quality_report

router = APIRouter(tags=["quality"])


@router.get(
    "/quality-report",
    response_model=QualityReportOut,
    summary="Per-device data-quality report for a job",
)
def quality_report(
    job_id: int | None = Query(None, description="Defaults to the newest completed job"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> QualityReportOut:
    """Missing/imputed/outlier/rejected/duplicate metrics plus a 0-100 score."""
    job = (
        db.get(IngestionJob, job_id)
        if job_id is not None
        else db.execute(
            select(IngestionJob)
            .where(IngestionJob.status == JobStatus.COMPLETED)
            .order_by(IngestionJob.id.desc())
            .limit(1)
        ).scalar_one_or_none()
    )
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job not found")
    if job.status != JobStatus.COMPLETED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"job {job.id} is '{job.status}'; a quality report needs a completed job",
        )
    return QualityReportOut(**build_quality_report(db, job, settings))
