"""POST /upload - accept a .txt sensor log and process it in the background."""

from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import IngestionJob, JobStatus
from app.schemas import UploadAccepted
from app.services.ingestion import process_job, sha256_of
from app.services.validation import DecodeError, HeaderError, decode_upload, parse_header

logger = logging.getLogger(__name__)
router = APIRouter(tags=["uploads"])


def _extension_ok(filename: str, settings: Settings) -> bool:
    return filename.lower().endswith(settings.allowed_extension)


@router.post(
    "/upload",
    response_model=UploadAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload a tilde-delimited .txt sensor log",
    responses={
        400: {"description": "empty file or not valid UTF-8"},
        409: {"description": "this exact file was already uploaded"},
        413: {"description": "file larger than the configured limit"},
        415: {"description": "wrong file extension"},
        422: {"description": "missing or wrong header row"},
    },
)
async def upload(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(..., description="tilde-delimited .txt file"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UploadAccepted:
    """Validate the upload, create a job, and hand processing to a background task."""
    filename = file.filename or ""
    if not _extension_ok(filename, settings):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"only {settings.allowed_extension} files are accepted",
        )

    raw = await file.read()
    if len(raw) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"file is larger than the {settings.max_upload_bytes} byte limit",
        )
    if not raw.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="file is empty"
        )

    try:
        text = decode_upload(raw)
    except DecodeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        parse_header(text, settings)
    except HeaderError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    file_hash = sha256_of(raw)
    existing = db.execute(
        select(IngestionJob).where(IngestionJob.file_hash == file_hash)
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "this file has already been uploaded",
                "job_id": existing.id,
            },
        )

    job = IngestionJob(filename=filename, file_hash=file_hash, status=JobStatus.PENDING)
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.execute(
            select(IngestionJob).where(IngestionJob.file_hash == file_hash)
        ).scalar_one()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "this file has already been uploaded", "job_id": existing.id},
        ) from None
    db.refresh(job)

    background_tasks.add_task(process_job, job.id, text, settings)
    logger.info("job %s queued for %s (%d bytes)", job.id, filename, len(raw))
    return UploadAccepted(
        job_id=job.id,
        status=job.status,
        filename=job.filename,
        file_hash=job.file_hash,
    )
