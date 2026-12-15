"""Ingestion pipeline: parse, validate, clean, detect anomalies, store.

The whole file is processed inside one database transaction. If anything
raises, the transaction rolls back so no partial clean data survives, and the
job is marked ``failed`` with the error message in a separate transaction.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Iterable, Iterator

import pandas as pd
from sqlalchemy import delete, insert
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import SessionLocal
from app.models import (
    Anomaly,
    CleanReading,
    IngestionJob,
    JobStatus,
    RawReading,
    RejectedRow,
    utcnow,
)
from app.services.anomaly import detect_anomalies
from app.services.cleaning import clean_and_impute
from app.services.validation import (
    REASON_DUPLICATE,
    parse_header,
    validate_chunk,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class IngestionSummary:
    """What one job produced."""

    job_id: int
    total_rows: int
    valid_rows: int
    rejected_rows: int
    imputed_cells: int
    anomalies: int


def sha256_of(raw: bytes) -> str:
    """SHA-256 of an upload, used to detect duplicate files."""
    return hashlib.sha256(raw).hexdigest()


def iter_line_blocks(
    text: str, chunk_size: int, first_line_number: int = 2
) -> Iterator[list[tuple[int, str]]]:
    """Yield ``(row_number, raw_line)`` blocks of at most ``chunk_size`` rows.

    Streaming blocks keeps memory flat on large files and, unlike letting
    pandas skip bad lines, preserves each row's true line number.
    """
    block: list[tuple[int, str]] = []
    number = first_line_number
    for line in text.splitlines()[first_line_number - 1 :]:
        if not line.strip():
            continue
        block.append((number, line.rstrip("\r")))
        number += 1
        if len(block) >= chunk_size:
            yield block
            block = []
    if block:
        yield block


def _bulk_insert(session: Session, model, rows: list[dict], batch_size: int) -> None:
    """Insert ``rows`` in batches with one statement per batch."""
    for start in range(0, len(rows), batch_size):
        session.execute(insert(model), rows[start : start + batch_size])


def process_job(job_id: int, text: str, settings: Settings | None = None) -> IngestionSummary | None:
    """Process an uploaded file for ``job_id``.

    Returns the summary, or ``None`` when the job failed (the job row then
    carries ``status=failed`` and ``error_message``).
    """
    settings = settings or get_settings()
    session = SessionLocal()
    try:
        job = session.get(IngestionJob, job_id)
        if job is None:
            raise ValueError(f"job {job_id} does not exist")
        job.status = JobStatus.PROCESSING
        session.commit()
        try:
            summary = _run(session, job, text, settings)
            session.commit()
        except Exception as exc:  # noqa: BLE001 - any crash fails the job
            session.rollback()
            logger.exception("job %s failed", job_id)
            _mark_failed(job_id, exc)
            return None
        logger.info(
            "job %s completed: %d rows, %d valid, %d rejected, %d imputed, %d anomalies",
            summary.job_id,
            summary.total_rows,
            summary.valid_rows,
            summary.rejected_rows,
            summary.imputed_cells,
            summary.anomalies,
        )
        return summary
    finally:
        session.close()


def _run(session: Session, job: IngestionJob, text: str, settings: Settings) -> IngestionSummary:
    """The transactional body of :func:`process_job`."""
    _columns, first_body_line = parse_header(text, settings)

    total_rows = 0
    rejected: list[dict] = []
    frames: list[pd.DataFrame] = []

    for block in iter_line_blocks(text, settings.chunk_size, first_body_line):
        total_rows += len(block)
        _bulk_insert(
            session,
            RawReading,
            [
                {"job_id": job.id, "row_number": number, "raw_line": raw_line}
                for number, raw_line in block
            ],
            settings.insert_batch_size,
        )
        result = validate_chunk(block, settings)
        if not result.valid.empty:
            frames.append(result.valid)
        rejected.extend(
            {
                "job_id": job.id,
                "row_number": item.row_number,
                "raw_line": item.raw_line,
                "reason": item.reason,
            }
            for item in result.rejected
        )

    if not frames:
        return _finish(session, job, total_rows, 0, rejected, 0, 0)

    valid = pd.concat(frames, ignore_index=True)
    duplicates = valid.duplicated(subset=["device_id", "timestamp"], keep="last")
    for position in valid.index[duplicates]:
        rejected.append(
            {
                "job_id": job.id,
                "row_number": int(valid.at[position, "row_number"]),
                "raw_line": str(valid.at[position, "raw_line"]),
                "reason": REASON_DUPLICATE,
            }
        )
    valid = valid[~duplicates].copy()

    cleaned, imputed_cells = clean_and_impute(valid, settings)
    anomalies = detect_anomalies(cleaned, settings)

    return _finish(
        session,
        job,
        total_rows,
        len(cleaned),
        rejected,
        imputed_cells,
        len(anomalies),
        cleaned=cleaned,
        anomalies=anomalies,
    )


def _finish(
    session: Session,
    job: IngestionJob,
    total_rows: int,
    valid_rows: int,
    rejected: list[dict],
    imputed_cells: int,
    anomaly_count: int,
    cleaned: pd.DataFrame | None = None,
    anomalies: Iterable | None = None,
) -> IngestionSummary:
    """Insert the cleaned rows, rejections and anomalies, then close the job."""
    if rejected:
        _bulk_insert(session, RejectedRow, rejected, 5_000)

    if cleaned is not None and not cleaned.empty:
        _bulk_insert(
            session,
            CleanReading,
            [
                {
                    "job_id": job.id,
                    "device_id": row.device_id,
                    "timestamp": row.timestamp.to_pydatetime(),
                    "temperature": None if pd.isna(row.temperature) else float(row.temperature),
                    "vibration": None if pd.isna(row.vibration) else float(row.vibration),
                    "humidity": None if pd.isna(row.humidity) else float(row.humidity),
                    "imputed_flags": row.imputed_flags or {},
                }
                for row in cleaned.itertuples(index=False)
            ],
            5_000,
        )

    if anomalies:
        _bulk_insert(
            session,
            Anomaly,
            [
                {
                    "job_id": job.id,
                    "device_id": item.device_id,
                    "timestamp": item.timestamp,
                    "metric": item.metric,
                    "value": item.value,
                    "method": item.method,
                    "score": item.score,
                }
                for item in anomalies
            ],
            5_000,
        )

    job.total_rows = total_rows
    job.valid_rows = valid_rows
    job.rejected_rows = len(rejected)
    job.imputed_cells = imputed_cells
    job.status = JobStatus.COMPLETED
    job.finished_at = utcnow()
    job.error_message = None
    session.flush()
    return IngestionSummary(
        job_id=job.id,
        total_rows=total_rows,
        valid_rows=valid_rows,
        rejected_rows=len(rejected),
        imputed_cells=imputed_cells,
        anomalies=anomaly_count,
    )


def _mark_failed(job_id: int, exc: Exception) -> None:
    """Record a failure and make sure no partial rows survive."""
    session = SessionLocal()
    try:
        for model in (CleanReading, RejectedRow, Anomaly, RawReading):
            session.execute(delete(model).where(model.job_id == job_id))
        job = session.get(IngestionJob, job_id)
        if job is not None:
            job.status = JobStatus.FAILED
            job.error_message = f"{type(exc).__name__}: {exc}"[:2000]
            job.finished_at = utcnow()
        session.commit()
    finally:
        session.close()
