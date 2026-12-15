"""Pydantic v2 request/response models."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    """Base for models built from ORM rows."""

    model_config = ConfigDict(from_attributes=True)


class JobOut(ORMModel):
    """Ingestion job state and row counts."""

    id: int
    filename: str
    file_hash: str
    status: str = Field(description="pending | processing | completed | failed")
    total_rows: int
    valid_rows: int
    rejected_rows: int
    imputed_cells: int
    error_message: str | None = None
    created_at: datetime
    finished_at: datetime | None = None


class JobListOut(BaseModel):
    """Paginated job list."""

    total: int
    page: int
    page_size: int
    items: list[JobOut]


class UploadAccepted(BaseModel):
    """202 response for an accepted upload."""

    job_id: int
    status: str
    filename: str
    file_hash: str
    duplicate: bool = False


class DeviceOut(BaseModel):
    """A device seen in the cleaned data."""

    device_id: str
    readings: int
    first_timestamp: datetime | None = None
    last_timestamp: datetime | None = None
    jobs: int = 0


class MetricStats(BaseModel):
    """Descriptive statistics for one sensor column."""

    count: int
    mean: float | None = None
    min: float | None = None
    max: float | None = None
    std: float | None = None
    median: float | None = None
    p95: float | None = None


class DeviceStatsOut(BaseModel):
    """Per-device statistics over an optional time window."""

    device_id: str
    from_timestamp: datetime | None = None
    to_timestamp: datetime | None = None
    readings: int
    latest_reading_at: datetime | None = None
    metrics: dict[str, MetricStats]


class AnomalyOut(ORMModel):
    """One flagged reading."""

    id: int
    job_id: int
    device_id: str
    timestamp: datetime
    metric: str
    value: float
    method: str
    score: float


class AnomalyListOut(BaseModel):
    """Paginated anomaly list."""

    total: int
    page: int
    page_size: int
    items: list[AnomalyOut]


class DeviceQuality(BaseModel):
    """Data-quality metrics for one device inside one job."""

    device_id: str
    readings: int
    missing_pct: float
    imputed_pct: float
    rejected_rows: int
    outlier_pct: float
    duplicate_timestamps: int
    largest_gap_seconds: float | None = None
    quality_score: float


class QualityReportOut(BaseModel):
    """Quality report for one ingestion job."""

    job_id: int
    filename: str
    status: str
    generated_at: datetime
    total_rows: int
    valid_rows: int
    rejected_rows: int
    imputed_cells: int
    overall_score: float
    devices: list[DeviceQuality]


class HealthOut(BaseModel):
    """Liveness/readiness payload."""

    status: str
    database: str
    version: str
    time: datetime


class ErrorDetail(BaseModel):
    """Structured error body used for 4xx/5xx responses."""

    message: str
    job_id: int | None = None
