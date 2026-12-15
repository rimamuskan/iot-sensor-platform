"""Anomaly detection over cleaned, non-imputed readings.

Three methods run per device and per metric:

* ``zscore``: ``|x - mean| / std > zscore_threshold`` (population std)
* ``iqr``: outside ``Q1 - k*IQR`` .. ``Q3 + k*IQR``
* ``spike``: ``|x - median(previous window)| / device_std > spike_std_threshold``

Imputed cells are excluded: a value we invented must not be reported as an
outlier. Devices with fewer than ``min_readings_for_anomaly`` readings (or too
few observed values for a metric) are skipped entirely.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from app.config import Settings

logger = logging.getLogger(__name__)

METHOD_ZSCORE = "zscore"
METHOD_IQR = "iqr"
METHOD_SPIKE = "spike"


@dataclass(slots=True)
class AnomalyRecord:
    """One flagged metric value."""

    device_id: str
    timestamp: datetime
    metric: str
    value: float
    method: str
    score: float


def detect_anomalies(cleaned: pd.DataFrame, settings: Settings) -> list[AnomalyRecord]:
    """Run all three methods over a cleaned frame and return every flag."""
    records: list[AnomalyRecord] = []
    if cleaned.empty:
        return records

    for device_id, block in cleaned.groupby("device_id", sort=True):
        block = block.sort_values("timestamp")
        if len(block) < settings.min_readings_for_anomaly:
            logger.info(
                "device %s skipped: %d readings < %d",
                device_id,
                len(block),
                settings.min_readings_for_anomaly,
            )
            continue

        for metric in settings.sensor_columns:
            observed = block[
                ~block["imputed_flags"].apply(lambda flags: metric in (flags or {}))
            ]
            observed = observed[observed[metric].notna()]
            if len(observed) < settings.min_readings_for_anomaly:
                continue
            series = pd.Series(
                observed[metric].to_numpy(dtype="float64"),
                index=pd.DatetimeIndex(observed["timestamp"]),
            )
            records.extend(_zscore(str(device_id), metric, series, settings))
            records.extend(_iqr(str(device_id), metric, series, settings))
            records.extend(_spike(str(device_id), metric, series, settings))
    return records


def _records(
    device_id: str,
    metric: str,
    series: pd.Series,
    mask: pd.Series,
    scores: pd.Series,
    method: str,
) -> list[AnomalyRecord]:
    """Turn a boolean mask plus scores into anomaly records."""
    out: list[AnomalyRecord] = []
    for timestamp in series.index[mask.fillna(False).to_numpy()]:
        out.append(
            AnomalyRecord(
                device_id=device_id,
                timestamp=timestamp.to_pydatetime(),
                metric=metric,
                value=float(series.loc[timestamp]),
                method=method,
                score=round(float(scores.loc[timestamp]), 6),
            )
        )
    return out


def _zscore(device_id: str, metric: str, series: pd.Series, settings: Settings) -> list[AnomalyRecord]:
    """Flag values more than ``zscore_threshold`` standard deviations out."""
    std = float(series.std(ddof=0))
    if std == 0.0 or pd.isna(std):
        return []
    z = (series - series.mean()) / std
    return _records(device_id, metric, series, z.abs() > settings.zscore_threshold, z.abs(), METHOD_ZSCORE)


def _iqr(device_id: str, metric: str, series: pd.Series, settings: Settings) -> list[AnomalyRecord]:
    """Flag values outside the Tukey fences."""
    q1, q3 = (float(v) for v in series.quantile([0.25, 0.75]))
    spread = q3 - q1
    if spread <= 0:
        return []
    lower = q1 - settings.iqr_multiplier * spread
    upper = q3 + settings.iqr_multiplier * spread
    mask = (series < lower) | (series > upper)
    distance = (series - upper).where(series > upper, lower - series) / spread
    return _records(device_id, metric, series, mask, distance.abs(), METHOD_IQR)


def _spike(device_id: str, metric: str, series: pd.Series, settings: Settings) -> list[AnomalyRecord]:
    """Flag a jump away from the median of the *previous* readings.

    Two deliberate choices, both documented in the README:

    * the reference window is the readings before the current one. A value in
      its own window drags the window's standard deviation up with it, which
      caps the score near ``sqrt(window)`` and the check could never fire.
    * the scale is the device's own standard deviation for that metric, not the
      window's. A rolling standard deviation over seven readings is unstable
      when those readings happen to be nearly identical, and dividing a small
      jump by a near-zero scale produced a flood of false spikes in testing
      (121 temperature flags for 27 real spikes, against 29 with the series
      scale).

    The rolling median still adapts to drift, so a slowly moving sensor is not
    reported as a spike while a sudden jump is.
    """
    window = max(3, settings.spike_window)
    min_periods = max(2, window // 2)
    scale = float(series.std(ddof=0))
    if scale == 0.0 or pd.isna(scale):
        return []
    rolling_median = series.shift(1).rolling(window=window, min_periods=min_periods).median()
    jump = (series - rolling_median).abs()
    score = (jump / scale).where(jump.notna())
    mask = score > settings.spike_std_threshold
    return _records(device_id, metric, series, mask, score.fillna(0.0), METHOD_SPIKE)
