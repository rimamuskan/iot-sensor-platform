"""Job status endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.common import PAGE_QUERY, PAGE_SIZE_QUERY
from app.db import get_db
from app.models import IngestionJob
from app.schemas import JobListOut, JobOut

router = APIRouter(tags=["jobs"])


@router.get("/jobs", response_model=JobListOut, summary="List ingestion jobs, newest first")
def list_jobs(
    page: int = PAGE_QUERY,
    page_size: int = PAGE_SIZE_QUERY,
    db: Session = Depends(get_db),
) -> JobListOut:
    """Paginated job list."""
    total = db.execute(select(func.count()).select_from(IngestionJob)).scalar_one()
    rows = (
        db.execute(
            select(IngestionJob)
            .order_by(IngestionJob.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return JobListOut(
        total=int(total),
        page=page,
        page_size=page_size,
        items=[JobOut.model_validate(row) for row in rows],
    )


@router.get("/jobs/{job_id}", response_model=JobOut, summary="Status and row counts for one job")
def get_job(job_id: int, db: Session = Depends(get_db)) -> JobOut:
    """Return one job, or 404."""
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job not found")
    return JobOut.model_validate(job)
