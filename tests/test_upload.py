"""Upload validation, duplicate handling and job lifecycle."""

from __future__ import annotations

from sqlalchemy import select

from app.config import Settings, get_settings
from app.main import app
from app.models import CleanReading, IngestionJob, RejectedRow
from tests.utils import HEADER, make_file, row, series, upload


def test_valid_upload_completes(client, session):
    response = upload(client, make_file(series(count=20)))

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "pending"
    assert body["duplicate"] is False

    job = client.get(f"/jobs/{body['job_id']}").json()
    assert job["status"] == "completed"
    assert job["total_rows"] == 20
    assert job["valid_rows"] == 20
    assert job["rejected_rows"] == 0
    assert job["finished_at"] is not None

    stored = session.execute(select(CleanReading)).scalars().all()
    assert len(stored) == 20


def test_wrong_extension_is_rejected(client):
    response = upload(client, make_file(series()), filename="sensors.csv")
    assert response.status_code == 415
    assert ".txt" in response.json()["detail"]


def test_empty_file_is_rejected(client):
    response = upload(client, "")
    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


def test_non_utf8_file_is_rejected(client):
    response = client.post(
        "/upload",
        files={"file": ("sensors.txt", b"\xff\xfe\x00\x01not utf8", "text/plain")},
    )
    assert response.status_code == 400
    assert "utf-8" in response.json()["detail"].lower()


def test_wrong_header_is_rejected(client):
    text = make_file(series(), header="device~ts~temp~vib~hum")
    response = upload(client, text)
    assert response.status_code == 422
    assert "header" in response.json()["detail"].lower()


def test_missing_header_is_rejected(client):
    response = upload(client, "\n\n")
    assert response.status_code == 400


def test_duplicate_upload_returns_409_with_existing_job(client):
    text = make_file(series())
    first = upload(client, text)
    assert first.status_code == 202

    second = upload(client, text, filename="copy.txt")
    assert second.status_code == 409
    detail = second.json()["detail"]
    assert detail["job_id"] == first.json()["job_id"]
    assert "already" in detail["message"]

    jobs = client.get("/jobs").json()
    assert jobs["total"] == 1


def test_oversized_file_is_rejected(client):
    app.dependency_overrides[get_settings] = lambda: Settings(max_upload_bytes=10)
    try:
        response = upload(client, make_file(series()))
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 413


def test_rejected_rows_are_stored_with_reasons(client, session):
    rows = [
        row(ts="2026-01-01T00:00:00Z"),  # valid
        "DEV-001~2026-01-01T00:01:00Z~22.0~1.1",  # too few fields
        "DEV-001~2026-01-01T00:02:00Z~22.0~1.1~50.0~extra",  # too many fields
        "~2026-01-01T00:03:00Z~22.0~1.1~50.0",  # empty device id
        "DEV-001~nonsense~22.0~1.1~50.0",  # bad timestamp
        "DEV-001~2026-01-01T00:05:00Z~~~",  # all sensors missing
        "DEV-001~2026-01-01T00:06:00Z~999.0~1.1~50.0",  # impossible temperature
        "DEV-001~2026-01-01T00:07:00Z~22.0~1.1~150.0",  # impossible humidity
        row(ts="2026-01-01T00:00:00Z", temperature="99.0"),  # duplicate timestamp
    ]
    response = upload(client, make_file(rows))
    job = client.get(f"/jobs/{response.json()['job_id']}").json()

    assert job["total_rows"] == len(rows)
    assert job["valid_rows"] == 1
    assert job["rejected_rows"] == len(rows) - 1

    rejected = session.execute(select(RejectedRow)).scalars().all()
    reasons = {item.row_number: item.reason for item in rejected}
    # row_number is the line number in the file, header included
    assert reasons[2] == "duplicate"  # the earlier of the two identical timestamps
    assert reasons[3].startswith("wrong_column_count")
    assert reasons[4].startswith("wrong_column_count")
    assert reasons[5] == "empty_device_id"
    assert reasons[6] == "invalid_timestamp"
    assert reasons[7] == "all_sensors_missing"
    assert reasons[8] == "out_of_range:temperature"
    assert reasons[9] == "out_of_range:humidity"
    assert 10 not in reasons  # the later duplicate is the one that survives

    # the duplicate row is dropped and the *last* occurrence is kept
    clean = session.execute(select(CleanReading)).scalars().all()
    assert len(clean) == 1
    assert clean[0].temperature == 99.0


def test_non_numeric_values_count_as_missing_not_rejected(client, session):
    rows = [
        row(ts="2026-01-01T00:00:00Z", temperature="21.0"),
        row(ts="2026-01-01T00:01:00Z", temperature="ERR"),
        row(ts="2026-01-01T00:02:00Z", temperature="23.0"),
    ]
    response = upload(client, make_file(rows))
    job = client.get(f"/jobs/{response.json()['job_id']}").json()
    assert job["rejected_rows"] == 0
    assert job["valid_rows"] == 3
    assert job["imputed_cells"] == 1


def test_failed_job_leaves_no_partial_data(client, session, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("simulated cleaning crash")

    monkeypatch.setattr("app.services.ingestion.clean_and_impute", boom)
    response = upload(client, make_file(series(count=15)))

    job = client.get(f"/jobs/{response.json()['job_id']}").json()
    assert job["status"] == "failed"
    assert "simulated cleaning crash" in job["error_message"]
    assert job["finished_at"] is not None

    assert session.execute(select(CleanReading)).scalars().all() == []
    assert session.execute(select(RejectedRow)).scalars().all() == []
    assert session.execute(select(IngestionJob)).scalars().one().status == "failed"
