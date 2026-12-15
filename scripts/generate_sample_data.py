"""Generate a realistic (and deliberately messy) sample sensor log.

Produces a tilde-delimited file with 5 devices and 5,000 data rows by default,
containing missing cells, non-numeric junk, impossible values, malformed rows,
duplicate readings, spikes and one drifting sensor. A second, small file with a
broken header is written for testing the rejection path.

Usage::

    python scripts/generate_sample_data.py
    python scripts/generate_sample_data.py --rows 20000 --devices 8 --out data/big.txt
"""

from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

HEADER = "device_id~timestamp~temperature~vibration~humidity"
DEFAULT_OUT = Path("data/sample_sensor_data.txt")
DEFAULT_BROKEN = Path("data/broken_header.txt")


def build_rows(devices: int, rows: int, seed: int) -> list[str]:
    """Build the data lines (no header) for the sample file."""
    rng = random.Random(seed)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    per_device = max(1, rows // devices)
    lines: list[str] = []

    for device_index in range(devices):
        device_id = f"DEV-{device_index + 1:03d}"
        drifting = device_index == 0  # sensor that slowly drifts out of range
        for step in range(per_device):
            timestamp = start + timedelta(minutes=step)
            temperature = 21.5 + rng.gauss(0, 0.6) + (0.02 * step if drifting else 0.0)
            vibration = 1.2 + rng.gauss(0, 0.15) + 0.3 * abs(rng.gauss(0, 1))
            humidity = 54.0 + rng.gauss(0, 2.0) - 0.01 * step

            roll = rng.random()
            if roll < 0.03:  # empty cell
                temperature = None
            elif roll < 0.04:  # non-numeric junk
                vibration = "ERR"
            elif roll < 0.045:  # spike
                temperature = 95.0 + rng.random() * 20

            lines.append(
                "~".join(
                    [
                        device_id,
                        timestamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        _fmt(temperature),
                        _fmt(vibration),
                        _fmt(humidity),
                    ]
                )
            )

    lines.extend(_bad_rows(devices, start, rng))
    lines.extend(_duplicates(lines, rng))
    rng.shuffle(lines)
    return lines


def _fmt(value: float | str | None) -> str:
    """Format a sensor cell, leaving missing values empty."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return f"{value:.3f}"


def _bad_rows(devices: int, start: datetime, rng: random.Random) -> list[str]:
    """Rows that must be rejected, one of each reason."""
    device_id = f"DEV-{max(1, devices):03d}"
    stamp = (start + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [
        f"{device_id}~{stamp}~22.0~1.1",  # too few fields
        f"{device_id}~{stamp}~22.0~1.1~50.0~extra",  # too many fields
        f"~{stamp}~22.0~1.1~50.0",  # empty device id
        f"{device_id}~not-a-timestamp~22.0~1.1~50.0",  # unparseable timestamp
        f"{device_id}~{stamp}~~~",  # every sensor missing
        f"{device_id}~{stamp}~999.0~1.1~50.0",  # impossible temperature
        f"{device_id}~{stamp}~22.0~1.1~150.0",  # impossible humidity
        f"{device_id}~{stamp}~22.0~-4.0~50.0",  # impossible vibration
    ]


def _duplicates(lines: list[str], rng: random.Random) -> list[str]:
    """Copy a handful of lines so duplicate detection has something to find."""
    picks = rng.sample(range(len(lines)), k=min(8, len(lines)))
    return [lines[index] for index in picks]


def write_file(path: Path, lines: list[str]) -> None:
    """Write header plus lines, with Unix newlines."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(HEADER + "\n")
        handle.write("\n".join(lines))
        handle.write("\n")


def write_broken_file(path: Path) -> None:
    """A file whose header does not match the expected schema."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write("device~ts~temp~vib~hum\n")
        handle.write("DEV-001~2026-01-01T00:00:00Z~22.0~1.1~50.0\n")
        handle.write("DEV-001~2026-01-01T00:01:00Z~22.1~1.2~50.1\n")


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--devices", type=int, default=5)
    parser.add_argument("--rows", type=int, default=5000, help="approximate data rows")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--broken-out", type=Path, default=DEFAULT_BROKEN)
    args = parser.parse_args()

    lines = build_rows(args.devices, args.rows, args.seed)
    write_file(args.out, lines)
    write_broken_file(args.broken_out)
    print(f"wrote {len(lines)} data rows to {args.out}")
    print(f"wrote broken-header sample to {args.broken_out}")


if __name__ == "__main__":
    main()
