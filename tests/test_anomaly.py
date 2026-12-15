"""Each anomaly method, in isolation, plus the guard rails."""

from __future__ import annotations

import pandas as pd
import pytest

from app.config import Settings
from app.services.anomaly import detect_anomalies

BASE = {"temperature": 20.0, "vibration": 1.0, "humidity": 50.0}


def frame(
    values: list[float],
    metric: str = "temperature",
    device: str = "DEV-001",
    imputed_at: dict[int, list[str]] | None = None,
) -> pd.DataFrame:
    """A cleaned-shaped frame where only ``metric`` varies."""
    times = pd.date_range("2026-01-01", periods=len(values), freq="min")
    data: dict[str, list] = {"device_id": [device] * len(values), "timestamp": list(times)}
    for column, base in BASE.items():
        data[column] = [base] * len(values)
    data[metric] = values
    flags = [dict() for _ in values]
    for index, columns in (imputed_at or {}).items():
        flags[index] = {column: "interpolate" for column in columns}
    data["imputed_flags"] = flags
    return pd.DataFrame(data)


def only_zscore() -> Settings:
    return Settings(iqr_multiplier=1e9, spike_std_threshold=1e9)


def only_iqr() -> Settings:
    return Settings(zscore_threshold=1e9, spike_std_threshold=1e9)


def only_spike() -> Settings:
    return Settings(zscore_threshold=1e9, iqr_multiplier=1e9)


def test_zscore_flags_a_distant_value():
    values = [10.0] * 29 + [100.0]
    found = detect_anomalies(frame(values), only_zscore())

    assert len(found) == 1
    assert found[0].method == "zscore"
    assert found[0].value == 100.0
    assert found[0].metric == "temperature"
    assert found[0].score > 3


def test_iqr_flags_a_value_outside_the_fences():
    values = [float(v) for v in range(1, 21)] + [33.0]
    found = detect_anomalies(frame(values), only_iqr())

    assert [item.value for item in found] == [33.0]
    assert found[0].method == "iqr"
    assert found[0].score > 0


def test_spike_flags_a_sudden_jump():
    values = [10.0 + 0.05 * (index % 3) for index in range(30)]
    values[15] = 40.0
    found = detect_anomalies(frame(values), only_spike())

    spikes = [item for item in found if item.method == "spike"]
    assert spikes, "expected the jump to be flagged"
    assert any(item.value == 40.0 for item in spikes)
    assert all(item.score > 4 for item in spikes)


def test_short_series_are_skipped():
    found = detect_anomalies(frame([10.0] * 9 + [500.0]), only_zscore())
    assert found == []


def test_imputed_cells_are_never_flagged():
    values = [10.0] * 29 + [100.0]
    found = detect_anomalies(frame(values, imputed_at={29: ["temperature"]}), only_zscore())
    assert found == []


def test_each_metric_is_checked_separately():
    values = [10.0] * 29 + [100.0]
    found = detect_anomalies(frame(values, metric="humidity"), only_zscore())
    assert {item.metric for item in found} == {"humidity"}


@pytest.mark.parametrize("metric", ["temperature", "vibration", "humidity"])
def test_constant_metric_produces_nothing(metric):
    found = detect_anomalies(frame([BASE[metric]] * 20, metric=metric), Settings())
    assert found == []
