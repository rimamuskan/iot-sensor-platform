"""Data-quality report.

Every number is derived from stored rows, so a report can be rebuilt for any
job at any time:

* ``missing_pct`` - cells that arrived empty or non-numeric, as a share of all
  sensor cells. Stored as ``imputed_flags`` entries plus cells still null.
* ``imputed_pct`` - cells the cleaner actually filled.
* ``rejected_rows`` - rejected lines attributable to the device (the first
  field of the raw line is its device id).
* ``outlier_pct`` - distinct (timestamp, metric) cells flagged by any anomaly
  method, as a share of all sensor cells.
* ``duplicate_timestamps`` - rows dropped as exact ``(device_id, timestamp)``
  duplicates.
* ``largest_gap_seconds`` - biggest gap between consecutive readings.

Quality score, 0-100 (higher is better)::

    score = 100 - (0.35*missing_pct + 0.25*imputed_pct + 0.20*outlier_pct
                   + 0.10*duplicate_pct + 0.10*reject_pct)

where ``duplicate_pct`` and ``reject_pct`` are shares of the device's own rows
(cleaned plus rejected), and duplicates are not counted twice in ``reject_pct``.
The weights say: missing data hurts most, then values we had to invent, then
outliers, then duplicate and rejected lines. The result is clamped to 0-100.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Anomaly, CleanReading, IngestionJob, RejectedRow
from app.services.validation import REASON_DUPLICATE, row_device_id

logger = logging.getLogger(__name__)

WEIGHTS = {
    "missing": 0.35,
    "imputed": 0.25,
    "outlier": 0.20,
    "duplicate": 0.10,
    "rejected": 0.10,
}


def build_quality_report(session: Session, job: IngestionJob, settings: Settings) -> dict:
    """Build the quality report for one job."""
    readings = session.execute(
        select(
            CleanReading.device_id,
            CleanReading.timestamp,
            CleanReading.imputed_flags,
            *[getattr(CleanReading, column) for column in settings.sensor_columns],
        ).where(CleanReading.job_id == job.id)
    ).all()

    rejected = session.execute(
        select(RejectedRow.raw_line, RejectedRow.reason).where(RejectedRow.job_id == job.id)
    ).all()

    anomalies = session.execute(
        select(Anomaly.device_id, Anomaly.timestamp, Anomaly.metric).where(Anomaly.job_id == job.id)
    ).all()

    frames = pd.DataFrame(
        [
            {
                "device_id": row[0],
                "timestamp": row[1],
                "imputed_flags": row[2] or {},
                **{column: row[3 + i] for i, column in enumerate(settings.sensor_columns)},
            }
            for row in readings
        ],
        columns=["device_id", "timestamp", "imputed_flags", *settings.sensor_columns],
    )

    rejected_by_device: dict[str, list[str]] = {}
    for raw_line, reason in rejected:
        device = row_device_id(raw_line, settings.delimiter)
        if device:
            rejected_by_device.setdefault(device, []).append(reason)

    flagged: dict[str, set[tuple]] = {}
    for device_id, timestamp, metric in anomalies:
        flagged.setdefault(device_id, set()).add((timestamp, metric))

    devices: list[dict] = []
    for device_id, block in frames.groupby("device_id", sort=True):
        devices.append(
            _device_quality(
                str(device_id),
                block,
                rejected_by_device.get(str(device_id), []),
                flagged.get(str(device_id), set()),
                settings,
            )
        )

    # Devices that produced only rejected rows still belong in the report.
    known = {entry["device_id"] for entry in devices}
    for device_id, reasons in rejected_by_device.items():
        if device_id not in known:
            devices.append(
                {
                    "device_id": device_id,
                    "readings": 0,
                    "missing_pct": 0.0,
                    "imputed_pct": 0.0,
                    "rejected_rows": len(reasons),
                    "outlier_pct": 0.0,
                    "duplicate_timestamps": 0,
                    "largest_gap_seconds": None,
                    "quality_score": 0.0,
                }
            )
    devices.sort(key=lambda entry: entry["device_id"])

    overall = _weighted_overall(devices)
    return {
        "job_id": job.id,
        "filename": job.filename,
        "status": job.status,
        "generated_at": datetime.now(timezone.utc).replace(tzinfo=None),
        "total_rows": job.total_rows,
        "valid_rows": job.valid_rows,
        "rejected_rows": job.rejected_rows,
        "imputed_cells": job.imputed_cells,
        "overall_score": overall,
        "devices": devices,
    }


def _device_quality(
    device_id: str,
    block: pd.DataFrame,
    rejected_reasons: list[str],
    flagged_cells: set[tuple],
    settings: Settings,
) -> dict:
    """Compute the quality metrics for one device."""
    readings = int(len(block))
    sensor_columns = list(settings.sensor_columns)
    cells = readings * len(sensor_columns)

    imputed = sum(len(flags or {}) for flags in block["imputed_flags"])
    nulls = int(block[sensor_columns].isna().to_numpy().sum())
    missing = imputed + nulls

    duplicates = sum(1 for reason in rejected_reasons if reason.startswith(REASON_DUPLICATE))
    other_rejects = len(rejected_reasons) - duplicates

    gap = None
    if readings > 1:
        timestamps = pd.Series(sorted(block["timestamp"]))
        gap = round(float(timestamps.diff().dt.total_seconds().max()), 3)

    missing_pct = _pct(missing, cells)
    imputed_pct = _pct(imputed, cells)
    outlier_pct = _pct(len(flagged_cells), cells)
    duplicate_pct = _pct(duplicates, readings + duplicates)
    reject_pct = _pct(other_rejects, readings + len(rejected_reasons))

    score = 100.0 - (
        WEIGHTS["missing"] * missing_pct
        + WEIGHTS["imputed"] * imputed_pct
        + WEIGHTS["outlier"] * outlier_pct
        + WEIGHTS["duplicate"] * duplicate_pct
        + WEIGHTS["rejected"] * reject_pct
    )
    return {
        "device_id": device_id,
        "readings": readings,
        "missing_pct": missing_pct,
        "imputed_pct": imputed_pct,
        "rejected_rows": len(rejected_reasons),
        "outlier_pct": outlier_pct,
        "duplicate_timestamps": duplicates,
        "largest_gap_seconds": gap,
        "quality_score": round(min(100.0, max(0.0, score)), 2),
    }


def _pct(part: float, whole: float) -> float:
    """Percentage, rounded, safe for a zero denominator."""
    if whole <= 0:
        return 0.0
    return round(100.0 * part / whole, 2)


def _weighted_overall(devices: list[dict]) -> float:
    """Reading-weighted mean of the per-device scores."""
    total_rows = sum(entry["readings"] for entry in devices)
    if total_rows == 0:
        return 0.0
    weighted = sum(entry["quality_score"] * entry["readings"] for entry in devices)
    return round(weighted / total_rows, 2)
