"""Imputation rules and the imputed_flags bookkeeping."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import select

from app.config import Settings
from app.models import CleanReading
from app.services.cleaning import clean_and_impute
from tests.utils import make_file, row, upload

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def frame(values: list[float | None], device: str = "DEV-001") -> pd.DataFrame:
    """A minimal ingestion-shaped frame for one device and one metric."""
    return pd.DataFrame(
        {
            "device_id": [device] * len(values),
            "timestamp": [pd.Timestamp(START + timedelta(minutes=i)) for i in range(len(values))],
            "temperature": values,
            "vibration": [1.0] * len(values),
            "humidity": [50.0] * len(values),
            "row_number": list(range(2, len(values) + 2)),
        }
    )


@pytest.fixture
def settings() -> Settings:
    return Settings()


def test_single_gap_is_interpolated(settings):
    cleaned, imputed = clean_and_impute(frame([10.0, 11.0, None, 13.0, 14.0]), settings)

    assert imputed == 1
    assert cleaned["temperature"].tolist() == [10.0, 11.0, 12.0, 13.0, 14.0]
    flags = cleaned["imputed_flags"].tolist()
    assert flags[2] == {"temperature": "interpolate"}
    assert flags[0] == {} and flags[4] == {}


def test_gap_longer_than_limit_falls_back(settings):
    values = [10.0, 11.0, 12.0, 13.0, 14.0, None, None, None, None, None, 20.0]
    cleaned, imputed = clean_and_impute(frame(values), settings)

    assert imputed == 5
    flags = cleaned["imputed_flags"].tolist()
    # the first three gaps are bridged by interpolation, the rest by fallbacks
    assert [flags[i].get("temperature") for i in (5, 6, 7)] == ["interpolate"] * 3
    assert flags[8]["temperature"] in {"rolling_mean", "global_mean"}
    assert flags[9]["temperature"] in {"rolling_mean", "global_mean"}
    assert cleaned["temperature"].notna().all()


def test_leading_gap_is_not_extrapolated(settings):
    cleaned, imputed = clean_and_impute(frame([None, None, 20.0, 21.0, 22.0]), settings)

    assert imputed == 2
    flags = cleaned["imputed_flags"].tolist()
    assert flags[0]["temperature"] == "rolling_mean"
    assert flags[1]["temperature"] == "rolling_mean"
    # the device rolling mean of the surrounding observed values (20 and 21)
    assert cleaned["temperature"].tolist()[:2] == [20.0, 20.5]


def test_devices_are_imputed_independently(settings):
    first = frame([10.0, None, 30.0], device="DEV-001")
    second = frame([100.0, None, 300.0], device="DEV-002")
    cleaned, imputed = clean_and_impute(pd.concat([first, second], ignore_index=True), settings)

    by_device = {
        device: block["temperature"].tolist()
        for device, block in cleaned.groupby("device_id")
    }
    assert by_device["DEV-001"] == [10.0, 20.0, 30.0]
    assert by_device["DEV-002"] == [100.0, 200.0, 300.0]
    assert imputed == 2


def test_unfillable_column_stays_null_and_unflagged(settings):
    cleaned, imputed = clean_and_impute(frame([None, None, None]), settings)

    assert imputed == 0
    assert cleaned["temperature"].isna().all()
    assert cleaned["imputed_flags"].tolist() == [{}, {}, {}]


def test_imputed_flags_are_persisted(client, session):
    rows = [
        row(ts="2026-01-01T00:00:00Z", temperature="10.0"),
        row(ts="2026-01-01T00:01:00Z", temperature=""),
        row(ts="2026-01-01T00:02:00Z", temperature="30.0"),
    ]
    response = upload(client, make_file(rows))
    job = client.get(f"/jobs/{response.json()['job_id']}").json()
    assert job["imputed_cells"] == 1

    stored = (
        session.execute(select(CleanReading).order_by(CleanReading.timestamp)).scalars().all()
    )
    assert [item.temperature for item in stored] == [10.0, 20.0, 30.0]
    assert stored[1].imputed_flags == {"temperature": "interpolate"}
    assert stored[0].imputed_flags == {}
