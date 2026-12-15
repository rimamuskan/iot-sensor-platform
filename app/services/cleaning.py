"""Per-device cleaning and imputation.

Order of fallbacks for a missing cell, per device and per metric:

1. time-based interpolation between two observed values, bridging at most
   ``interpolation_limit`` consecutive gaps (leading and trailing gaps are
   never extrapolated)
2. the device's rolling mean around that timestamp
3. the column mean across the whole upload

Only cells actually filled are recorded in ``imputed_flags``; anything still
missing afterwards stays ``NULL`` rather than being invented.
"""

from __future__ import annotations

import logging

import pandas as pd

from app.config import Settings

logger = logging.getLogger(__name__)

METHOD_INTERPOLATE = "interpolate"
METHOD_ROLLING = "rolling_mean"
METHOD_GLOBAL = "global_mean"


def clean_and_impute(frame: pd.DataFrame, settings: Settings) -> tuple[pd.DataFrame, int]:
    """Sort by device/time and fill missing sensor cells.

    Returns the cleaned frame (with an ``imputed_flags`` column) and the number
    of imputed cells.
    """
    if frame.empty:
        empty = frame.copy()
        empty["imputed_flags"] = []
        return empty, 0

    cleaned = frame.sort_values(["device_id", "timestamp"], kind="mergesort").reset_index(drop=True)
    global_means = {column: cleaned[column].mean() for column in settings.sensor_columns}
    flags: list[dict[str, str]] = [dict() for _ in range(len(cleaned))]
    imputed_total = 0

    for device_id, positions in cleaned.groupby("device_id", sort=True).groups.items():
        index = list(positions)
        block = cleaned.loc[index]
        for column in settings.sensor_columns:
            original = block[column]
            if original.notna().all():
                continue
            series = pd.Series(
                original.to_numpy(dtype="float64"),
                index=pd.DatetimeIndex(block["timestamp"]),
            )
            interpolated = series.interpolate(
                method="time",
                limit=settings.interpolation_limit,
                limit_direction="forward",
                limit_area="inside",
            )
            rolling = series.rolling(
                window=settings.rolling_window, min_periods=1, center=True
            ).mean()
            filled = interpolated.fillna(rolling).fillna(global_means[column])
            values = filled.to_numpy(dtype="float64")
            cleaned.loc[index, column] = values

            for offset, position in enumerate(index):
                if pd.isna(original.iloc[offset]) and not pd.isna(values[offset]):
                    if not pd.isna(interpolated.iloc[offset]):
                        method = METHOD_INTERPOLATE
                    elif not pd.isna(rolling.iloc[offset]):
                        method = METHOD_ROLLING
                    else:
                        method = METHOD_GLOBAL
                    flags[position][column] = method
                    imputed_total += 1

        logger.debug("device %s: %d rows cleaned", device_id, len(index))

    cleaned["imputed_flags"] = flags
    return cleaned, imputed_total
