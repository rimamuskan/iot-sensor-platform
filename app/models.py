"""SQLAlchemy 2.x ORM models.

All timestamps are stored as naive UTC so that SQLite and Postgres behave the
same way; the API documents this and accepts ISO 8601 offsets on input.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    """Current UTC time, naive, for database columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class JobStatus(str):
    """Job status literals (kept as plain strings in the column)."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class IngestionJob(Base):
    """One uploaded file and the outcome of processing it."""

    __tablename__ = "ingestion_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=JobStatus.PENDING, index=True)
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    imputed_cells: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    raw_readings: Mapped[list["RawReading"]] = relationship(back_populates="job")
    clean_readings: Mapped[list["CleanReading"]] = relationship(back_populates="job")
    rejected: Mapped[list["RejectedRow"]] = relationship(back_populates="job")
    anomalies: Mapped[list["Anomaly"]] = relationship(back_populates="job")


class RawReading(Base):
    """Every data line exactly as it arrived, for auditability."""

    __tablename__ = "raw_readings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("ingestion_jobs.id", ondelete="CASCADE"), nullable=False)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_line: Mapped[str] = mapped_column(Text, nullable=False)

    job: Mapped[IngestionJob] = relationship(back_populates="raw_readings")

    __table_args__ = (Index("ix_raw_readings_job_row", "job_id", "row_number"),)


class CleanReading(Base):
    """A validated, imputed sensor reading."""

    __tablename__ = "clean_readings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("ingestion_jobs.id", ondelete="CASCADE"), nullable=False)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    temperature: Mapped[float | None] = mapped_column(Float, nullable=True)
    vibration: Mapped[float | None] = mapped_column(Float, nullable=True)
    humidity: Mapped[float | None] = mapped_column(Float, nullable=True)
    imputed_flags: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    job: Mapped[IngestionJob] = relationship(back_populates="clean_readings")

    __table_args__ = (
        Index("ix_clean_readings_device_ts", "device_id", "timestamp"),
        Index("ix_clean_readings_job", "job_id"),
    )


class RejectedRow(Base):
    """A data line that failed validation, with the reason why."""

    __tablename__ = "rejected_rows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("ingestion_jobs.id", ondelete="CASCADE"), nullable=False)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_line: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(String(120), nullable=False)

    job: Mapped[IngestionJob] = relationship(back_populates="rejected")

    __table_args__ = (Index("ix_rejected_rows_job", "job_id"),)


class Anomaly(Base):
    """One metric of one reading flagged by one detection method."""

    __tablename__ = "anomalies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("ingestion_jobs.id", ondelete="CASCADE"), nullable=False)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    metric: Mapped[str] = mapped_column(String(32), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)

    job: Mapped[IngestionJob] = relationship(back_populates="anomalies")

    __table_args__ = (
        Index("ix_anomalies_device_metric", "device_id", "metric"),
        Index("ix_anomalies_job", "job_id"),
        Index("ix_anomalies_ts", "timestamp"),
    )
