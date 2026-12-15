"""Header and row validation for tilde-delimited sensor logs.

Validation is pure: it takes raw text and returns a DataFrame of usable rows
plus a list of rejections with reasons. Nothing here touches the database, so
the rules are unit-testable on their own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

import pandas as pd

from app.config import Settings

REASON_WRONG_COLUMNS = "wrong_column_count"
REASON_EMPTY_DEVICE = "empty_device_id"
REASON_BAD_TIMESTAMP = "invalid_timestamp"
REASON_ALL_SENSORS_MISSING = "all_sensors_missing"
REASON_OUT_OF_RANGE = "out_of_range"
REASON_DUPLICATE = "duplicate"


class HeaderError(ValueError):
    """The header row is missing or does not match the expected columns."""


class DecodeError(ValueError):
    """The upload is not valid UTF-8 text."""


@dataclass(slots=True)
class Rejection:
    """A row that will not be cleaned, and why."""

    row_number: int
    raw_line: str
    reason: str


@dataclass(slots=True)
class ChunkResult:
    """Outcome of validating one block of lines."""

    valid: pd.DataFrame
    rejected: list[Rejection] = field(default_factory=list)


def decode_upload(raw: bytes) -> str:
    """Decode an upload as UTF-8, tolerating a BOM but nothing else."""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:  # pragma: no cover - message detail only
        raise DecodeError("file is not valid UTF-8 text") from exc
    return text


def parse_header(text: str, settings: Settings) -> tuple[list[str], int]:
    """Validate the header row and return its columns plus the first body line.

    ``first_body_line`` is 2 for a well-formed file (line 1 is the header).
    """
    for index, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        fields = [f.strip() for f in line.split(settings.delimiter)]
        expected = list(settings.required_columns)
        if fields != expected:
            raise HeaderError(
                "header must be exactly "
                f"'{settings.delimiter.join(expected)}' but got '{line.strip()[:200]}'"
            )
        return fields, index + 1
    raise HeaderError("file is empty: no header row found")


def validate_chunk(
    lines: list[tuple[int, str]], settings: Settings
) -> ChunkResult:
    """Validate one block of ``(row_number, raw_line)`` pairs.

    Rules, applied in this order (first failure wins):

    1. wrong number of ``~``-separated fields
    2. empty ``device_id``
    3. unparseable ISO 8601 ``timestamp``
    4. every sensor value missing
    5. a sensor value outside its configured physical range

    A non-numeric sensor value is *missing*, not a rejection.
    """
    if not lines:
        return ChunkResult(valid=_empty_frame(settings))

    columns = list(settings.required_columns)
    expected_width = len(columns)
    row_numbers = [number for number, _ in lines]
    raw_lines = [raw for _, raw in lines]
    split = [raw.split(settings.delimiter) for raw in raw_lines]

    rejected: list[Rejection] = []
    good_positions: list[int] = []
    for position, fields in enumerate(split):
        if len(fields) != expected_width:
            rejected.append(
                Rejection(
                    row_number=row_numbers[position],
                    raw_line=raw_lines[position],
                    reason=f"{REASON_WRONG_COLUMNS}: expected {expected_width}, got {len(fields)}",
                )
            )
        else:
            good_positions.append(position)

    if not good_positions:
        return ChunkResult(valid=_empty_frame(settings), rejected=rejected)

    frame = pd.DataFrame(
        [[value.strip() for value in split[p]] for p in good_positions],
        columns=columns,
        dtype="object",
    )
    frame["row_number"] = [row_numbers[p] for p in good_positions]
    frame["raw_line"] = [raw_lines[p] for p in good_positions]

    frame["device_id"] = frame["device_id"].astype("string").str.strip()
    parsed_ts = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True, format="ISO8601")
    frame["timestamp"] = parsed_ts.dt.tz_convert("UTC").dt.tz_localize(None)

    for column in settings.sensor_columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("float64")

    reason = pd.Series(pd.NA, index=frame.index, dtype="object")
    empty_device = frame["device_id"].isna() | (frame["device_id"].astype("object") == "")
    reason[empty_device.fillna(True)] = REASON_EMPTY_DEVICE
    reason[reason.isna() & frame["timestamp"].isna()] = REASON_BAD_TIMESTAMP

    sensor_frame = frame[list(settings.sensor_columns)]
    all_missing = sensor_frame.isna().all(axis=1)
    reason[reason.isna() & all_missing] = REASON_ALL_SENSORS_MISSING

    for column, (low, high) in settings.physical_ranges.items():
        impossible = frame[column].notna() & ((frame[column] < low) | (frame[column] > high))
        reason[reason.isna() & impossible] = f"{REASON_OUT_OF_RANGE}:{column}"

    for position in frame.index[reason.notna()]:
        rejected.append(
            Rejection(
                row_number=int(frame.at[position, "row_number"]),
                raw_line=str(frame.at[position, "raw_line"]),
                reason=str(reason.at[position]),
            )
        )

    valid = frame[reason.isna()].copy()
    valid = valid.copy()
    valid["device_id"] = valid["device_id"].astype(str)
    valid["missing_flags"] = [
        [c for c in settings.sensor_columns if pd.isna(row[c])] for _, row in valid.iterrows()
    ]
    return ChunkResult(valid=valid.reset_index(drop=True), rejected=rejected)


def _empty_frame(settings: Settings) -> pd.DataFrame:
    """An empty frame with the columns :func:`validate_chunk` produces."""
    return pd.DataFrame(
        {
            "device_id": pd.Series(dtype="object"),
            "timestamp": pd.Series(dtype="datetime64[ns]"),
            **{c: pd.Series(dtype="float64") for c in settings.sensor_columns},
            "row_number": pd.Series(dtype="int64"),
            "raw_line": pd.Series(dtype="object"),
            "missing_flags": pd.Series(dtype="object"),
        }
    )


def row_device_id(raw_line: str, delimiter: str = "~") -> str | None:
    """Best-effort device id from a raw line (used for rejected-row attribution)."""
    first = raw_line.split(delimiter)[0].strip()
    return first or None


def to_naive_utc(value: datetime) -> datetime:
    """Normalise an aware datetime to naive UTC (the storage convention)."""
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)
