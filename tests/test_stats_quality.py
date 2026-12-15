"""Statistics, the quality report, pagination and health."""

from __future__ import annotations

from app.models import IngestionJob
from tests.utils import make_file, row, series, upload


def test_device_stats_match_the_data(client):
    rows = [
        row(
            ts=f"2026-01-01T00:{index:02d}:00Z",
            temperature=f"{10 + index:.1f}",
            vibration="1.0",
            humidity=f"{50 + index:.1f}",
        )
        for index in range(10)
    ]
    upload(client, make_file(rows))

    response = client.get("/devices/DEV-001/stats")
    assert response.status_code == 200
    body = response.json()
    assert body["readings"] == 10
    assert body["latest_reading_at"] == "2026-01-01T00:09:00"

    temperature = body["metrics"]["temperature"]
    assert temperature == {
        "count": 10,
        "mean": 14.5,
        "min": 10.0,
        "max": 19.0,
        "std": 3.02765,
        "median": 14.5,
        "p95": 18.55,
    }
    assert body["metrics"]["vibration"]["std"] == 0.0


def test_device_stats_honour_the_time_window(client):
    upload(client, make_file(series(count=10, step_minutes=1)))

    body = client.get(
        "/devices/DEV-001/stats",
        params={"from": "2026-01-01T00:05:00Z", "to": "2026-01-01T00:09:00Z"},
    ).json()
    assert body["readings"] == 5
    assert body["metrics"]["temperature"]["count"] == 5


def test_device_stats_validation_and_missing_device(client):
    upload(client, make_file(series(count=3)))

    bad_window = client.get(
        "/devices/DEV-001/stats",
        params={"from": "2026-01-02T00:00:00Z", "to": "2026-01-01T00:00:00Z"},
    )
    assert bad_window.status_code == 422

    missing = client.get("/devices/NOPE/stats")
    assert missing.status_code == 404


def test_devices_list(client):
    rows = series(count=3, device="DEV-001") + series(count=4, device="DEV-002")
    upload(client, make_file(rows))

    devices = client.get("/devices").json()
    assert [item["device_id"] for item in devices] == ["DEV-001", "DEV-002"]
    assert [item["readings"] for item in devices] == [3, 4]
    assert all(item["jobs"] == 1 for item in devices)


def test_quality_report_fields_and_score(client):
    rows = [
        row(ts="2026-01-01T00:00:00Z", temperature="10.0"),
        row(ts="2026-01-01T00:01:00Z", temperature=""),  # imputed
        row(ts="2026-01-01T00:02:00Z", temperature="12.0"),
        row(ts="2026-01-01T00:02:00Z", temperature="12.5"),  # duplicate timestamp
        "DEV-001~bad-timestamp~11.0~1.0~50.0",  # rejected
        row(ts="2026-01-01T00:09:00Z", temperature="13.0"),  # 7 minute gap
    ]
    upload(client, make_file(rows))

    report = client.get("/quality-report").json()
    assert report["job_id"] == 1
    assert report["status"] == "completed"
    assert 0 <= report["overall_score"] <= 100

    device = report["devices"][0]
    assert device["device_id"] == "DEV-001"
    assert device["readings"] == 4
    assert device["missing_pct"] > 0
    assert device["imputed_pct"] > 0
    assert device["rejected_rows"] == 2
    assert device["duplicate_timestamps"] == 1
    assert device["largest_gap_seconds"] == 420.0
    assert 0 <= device["quality_score"] <= 100


def test_quality_report_errors(client, session):
    assert client.get("/quality-report", params={"job_id": 999}).status_code == 404

    job = IngestionJob(filename="pending.txt", file_hash="deadbeef", status="processing")
    session.add(job)
    session.commit()
    session.refresh(job)

    response = client.get("/quality-report", params={"job_id": job.id})
    assert response.status_code == 409
    assert "completed" in response.json()["detail"]


def test_jobs_pagination(client):
    upload(client, make_file(series(count=3)))
    upload(client, make_file(series(count=4, device="DEV-002")))

    first = client.get("/jobs", params={"page": 1, "page_size": 1}).json()
    assert first["total"] == 2
    assert len(first["items"]) == 1

    second = client.get("/jobs", params={"page": 2, "page_size": 1}).json()
    assert len(second["items"]) == 1
    assert second["items"][0]["id"] != first["items"][0]["id"]

    too_big = client.get("/jobs", params={"page_size": 10_000})
    assert too_big.status_code == 422


def test_anomaly_pagination_and_filters(client):
    values = ["10.0"] * 20 + ["100.0", "10.0", "110.0"]
    rows = [
        row(ts=f"2026-01-01T00:{index:02d}:00Z", temperature=value)
        for index, value in enumerate(values)
    ]
    upload(client, make_file(rows))

    first = client.get("/anomalies", params={"page_size": 2}).json()
    assert first["total"] >= 2
    assert len(first["items"]) == 2

    second = client.get("/anomalies", params={"page": 2, "page_size": 2}).json()
    assert {item["id"] for item in second["items"]}.isdisjoint(
        {item["id"] for item in first["items"]}
    )

    filtered = client.get("/anomalies", params={"metric": "humidity"}).json()
    assert filtered["total"] == 0

    unknown_metric = client.get("/anomalies", params={"metric": "pressure"})
    assert unknown_metric.status_code == 422

    by_device = client.get("/anomalies", params={"device_id": "DEV-404"}).json()
    assert by_device["total"] == 0


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["version"]
