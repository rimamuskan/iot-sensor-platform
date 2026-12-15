"""Helpers for building upload payloads."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

HEADER = "device_id~timestamp~temperature~vibration~humidity"


def row(
    device: str = "DEV-001",
    ts: str = "2026-01-01T00:00:00Z",
    temperature: str = "21.5",
    vibration: str = "1.2",
    humidity: str = "55.0",
) -> str:
    """One tilde-delimited data line."""
    return "~".join([device, ts, temperature, vibration, humidity])


def make_file(rows: list[str], header: str = HEADER) -> str:
    """Header plus rows, newline terminated."""
    return header + "\n" + "\n".join(rows) + "\n"


def series(
    device: str = "DEV-001",
    count: int = 10,
    start: datetime | None = None,
    step_minutes: int = 1,
    temperature: float = 21.5,
) -> list[str]:
    """``count`` evenly spaced rows for one device."""
    start = start or datetime(2026, 1, 1, tzinfo=timezone.utc)
    out = []
    for index in range(count):
        stamp = (start + timedelta(minutes=index * step_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append(row(device=device, ts=stamp, temperature=f"{temperature:.3f}"))
    return out


def upload(client, text: str, filename: str = "sensors.txt"):
    """POST a text file to /upload."""
    return client.post("/upload", files={"file": (filename, text.encode("utf-8"), "text/plain")})
