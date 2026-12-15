"""Descriptive statistics for device readings."""

from __future__ import annotations

import pandas as pd

from app.config import Settings

ROUND_TO = 6


def metric_stats(values: pd.Series) -> dict:
    """Return count/mean/min/max/std/median/p95 for one column.

    ``std`` is the sample standard deviation (``ddof=1``), ``p95`` uses linear
    interpolation. Nulls are ignored; an all-null column returns zeros/None.
    """
    observed = values.dropna()
    if observed.empty:
        return {
            "count": 0,
            "mean": None,
            "min": None,
            "max": None,
            "std": None,
            "median": None,
            "p95": None,
        }
    return {
        "count": int(observed.size),
        "mean": round(float(observed.mean()), ROUND_TO),
        "min": round(float(observed.min()), ROUND_TO),
        "max": round(float(observed.max()), ROUND_TO),
        "std": round(float(observed.std(ddof=1)), ROUND_TO) if observed.size > 1 else 0.0,
        "median": round(float(observed.median()), ROUND_TO),
        "p95": round(float(observed.quantile(0.95)), ROUND_TO),
    }


def summarize(frame: pd.DataFrame, settings: Settings) -> dict[str, dict]:
    """Per-metric statistics for a frame holding the sensor columns."""
    return {column: metric_stats(frame[column]) for column in settings.sensor_columns}
