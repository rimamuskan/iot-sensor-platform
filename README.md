# IoT Sensor Data Quality & Anomaly Platform

[![CI](https://github.com/rimamuskan/iot-sensor-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/rimamuskan/iot-sensor-platform/actions/workflows/ci.yml)

Factories and farms produce messy tilde-delimited sensor logs. This service
ingests them, validates every row, cleans and imputes what it can, keeps the
raw, clean and rejected data, detects anomalies per device, and reports on data
quality. Everything is exposed over a documented FastAPI surface.

Stack: Python 3.11+, FastAPI, pandas, SQLAlchemy 2.x, SQLite by default
(`DATABASE_URL` switches to Postgres), Pydantic v2, pytest.

## Quickstart

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python scripts/generate_sample_data.py          # data/sample_sensor_data.txt, 5,016 rows
uvicorn app.main:app --reload                   # http://127.0.0.1:8000/docs
```

Upload and watch a job finish:

```bash
curl -s -X POST -F "file=@data/sample_sensor_data.txt;type=text/plain" \
  http://127.0.0.1:8000/upload
# {"job_id":1,"status":"pending","filename":"sample_sensor_data.txt","file_hash":"3af5d9...","duplicate":false}

curl -s http://127.0.0.1:8000/jobs/1
# {"id":1,...,"status":"completed","total_rows":5016,"valid_rows":5000,
#  "rejected_rows":16,"imputed_cells":212,"error_message":null,...}
```

## Verified end-to-end run

Run on 2026-12-11 against a fresh SQLite database, using the sample file the
generator produced (5,016 data rows: 5 devices, 1,000 readings each, plus
injected junk):

| Step | Result |
| --- | --- |
| `POST /upload` | `202`, job 1, status `pending` |
| `GET /jobs/1` (after polling) | `completed`, 5,016 total, 5,000 valid, 16 rejected, 212 imputed cells |
| `GET /devices` | 5 devices, 1,000 readings each, span `2026-01-01T00:00:00` to `16:39:00` |
| `GET /devices/DEV-001/stats` | 1,000 readings, temperature mean 31.89491, max 112.78, p95 40.5666 |
| `GET /devices/DEV-001/stats?from=...&to=...` | 61 readings in a one hour window |
| `GET /anomalies?device_id=DEV-001` | 24 flagged cells |
| `GET /anomalies?metric=temperature` | 113 flagged cells |
| `GET /quality-report?job_id=1` | overall score 98.98, per-device rows below |
| `GET /health` | `{"status":"ok","database":"ok","version":"1.0.0"}` |
| `pytest` | 35 passed |

Anomalies by method over that run: IQR 105, z-score 48, spike 29 (the generator
injects 27 temperature spikes, so the spike check found them and little else).

Rejected rows by reason: 8 duplicates, and one each of wrong column count (4
fields), wrong column count (6 fields), empty device id, unparseable timestamp,
all sensors missing, out of range temperature, out of range humidity, out of
range vibration.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/upload` | Accept a `.txt` file, create a job, process it in the background |
| GET | `/jobs/{job_id}` | Status and row counts for one job |
| GET | `/jobs` | Paginated job list, newest first |
| GET | `/devices` | Devices with reading counts and time span |
| GET | `/devices/{device_id}/stats` | count/mean/min/max/std/median/p95 per metric, optional `from`/`to` |
| GET | `/anomalies` | Paginated anomalies, filterable by `device_id`, `metric`, `from`, `to` |
| GET | `/quality-report` | Per-device quality metrics and a 0-100 score |
| GET | `/health` | Liveness plus a database round trip |

Interactive docs: `/docs`, machine readable schema: `/openapi.json`.

### curl examples

```bash
# upload
curl -s -X POST -F "file=@data/sample_sensor_data.txt;type=text/plain" \
  http://127.0.0.1:8000/upload

# one job
curl -s http://127.0.0.1:8000/jobs/1

# job list, page 2
curl -s "http://127.0.0.1:8000/jobs?page=2&page_size=20"

# devices
curl -s http://127.0.0.1:8000/devices

# statistics for one device
curl -s http://127.0.0.1:8000/devices/DEV-001/stats

# statistics inside a window (ISO 8601, UTC offset optional)
curl -s "http://127.0.0.1:8000/devices/DEV-001/stats?from=2026-01-01T10:00:00Z&to=2026-01-01T11:00:00Z"

# anomalies for a device and metric, page 1
curl -s "http://127.0.0.1:8000/anomalies?device_id=DEV-001&metric=temperature&page=1&page_size=10"

# quality report for a job (omit job_id for the newest completed job)
curl -s "http://127.0.0.1:8000/quality-report?job_id=1"

# health
curl -s http://127.0.0.1:8000/health
```

Real output from `/devices/DEV-001/stats`:

```json
{
  "device_id": "DEV-001",
  "from_timestamp": null,
  "to_timestamp": null,
  "readings": 1000,
  "latest_reading_at": "2026-01-01T16:39:00",
  "metrics": {
    "temperature": {"count": 1000, "mean": 31.89491, "min": 20.655, "max": 112.78,
                    "std": 7.925077, "median": 31.4605, "p95": 40.5666},
    "vibration":   {"count": 1000, "mean": 1.439804, "min": 0.792, "max": 2.421,
                    "std": 0.241518, "median": 1.4215, "p95": 1.85705},
    "humidity":    {"count": 1000, "mean": 49.081632, "min": 39.187, "max": 57.716,
                    "std": 3.466286, "median": 49.014, "p95": 54.57235}
  }
}
```

Real output from `/quality-report?job_id=1` (one device shown):

```json
{
  "job_id": 1,
  "filename": "sample_sensor_data.txt",
  "status": "completed",
  "total_rows": 5016,
  "valid_rows": 5000,
  "rejected_rows": 16,
  "imputed_cells": 212,
  "overall_score": 98.98,
  "devices": [
    {"device_id": "DEV-001", "readings": 1000, "missing_pct": 1.1, "imputed_pct": 1.1,
     "rejected_rows": 1, "outlier_pct": 0.37, "duplicate_timestamps": 1,
     "largest_gap_seconds": 60, "quality_score": 99.26}
  ]
}
```

### Status codes

| Code | When |
| --- | --- |
| 202 | Upload accepted, job created |
| 400 | Empty file, or not valid UTF-8 |
| 409 | Same file (SHA-256) already uploaded; the body carries the existing `job_id` |
| 413 | File larger than `IOT_MAX_UPLOAD_BYTES` |
| 415 | Extension is not `.txt` |
| 422 | Header missing or wrong, bad `from`/`to` window, unknown `metric`, bad pagination |
| 404 | Unknown job or device |
| 409 (quality) | The requested job is not `completed` yet |

## Input format

```
device_id~timestamp~temperature~vibration~humidity
DEV-001~2026-01-01T00:00:00Z~21.512~1.204~54.881
```

* delimiter `~`, header row required, exactly these five columns
* timestamps are ISO 8601; they are stored as naive UTC
* sensor columns are numeric and may be empty or non-numeric

### Rejection rules

A row goes to `rejected_rows` with a reason, in this order of precedence:

| Reason | Trigger |
| --- | --- |
| `wrong_column_count: expected 5, got N` | Field count differs from the header |
| `empty_device_id` | First field blank |
| `invalid_timestamp` | Timestamp is not ISO 8601 |
| `all_sensors_missing` | Temperature, vibration and humidity are all empty |
| `out_of_range:<column>` | Value outside its configured physical range |
| `duplicate` | Same `(device_id, timestamp)` as a later row (the last one wins) |

A **non-numeric** sensor value is treated as missing, not as a rejection, which
matches how most field gateways report sensor faults (`ERR`, `nan`, `--`).

Physical ranges (configurable): temperature -50 to 150, vibration 0 to 500,
humidity 0 to 100.

## Cleaning and imputation

Per device, sorted by timestamp, each missing cell is filled in this order:

1. **time-based interpolation** between two observed values, bridging at most
   `IOT_INTERPOLATION_LIMIT` (default 3) consecutive gaps. Leading and trailing
   gaps are never extrapolated.
2. the **device rolling mean** around that timestamp (window 5, centred)
3. the **global column mean** across the whole upload

Whatever was filled is recorded in `clean_readings.imputed_flags`, for example
`{"temperature": "interpolate"}` or `{"vibration": "rolling_mean"}`. A cell
that cannot be filled by any of the three stays `NULL` and is not flagged, so
nothing is invented silently.

## Anomaly detection

Runs per device on **cleaned, non-imputed values only**; a value we invented
must not come back as an outlier. Devices with fewer than 10 readings are
skipped.

| Method | Rule | Score |
| --- | --- | --- |
| `zscore` | `abs(x - mean) / std > IOT_ZSCORE_THRESHOLD` (3.0), population std | absolute z |
| `iqr` | outside `Q1 - 1.5*IQR` to `Q3 + 1.5*IQR` | distance beyond the fence in IQR units |
| `spike` | `abs(x - median(previous 7 readings)) / device_std > IOT_SPIKE_STD_THRESHOLD` (4.0) | that ratio |

All thresholds live in `app/config.py` and can be set through the environment.

## Quality score

Per device:

```
score = 100 - (0.35*missing_pct + 0.25*imputed_pct + 0.20*outlier_pct
               + 0.10*duplicate_pct + 0.10*reject_pct)
```

clamped to 0-100, where every term is a percentage for that device:

* `missing_pct`: sensor cells that arrived empty or non-numeric, over all its
  sensor cells (imputed cells plus cells still null)
* `imputed_pct`: cells the cleaner actually filled
* `outlier_pct`: distinct `(timestamp, metric)` cells flagged by any method
* `duplicate_pct`: rows dropped as duplicates, over cleaned plus duplicate rows
* `reject_pct`: other rejected rows, over cleaned plus rejected rows

The weights say missing data hurts most, then values we had to invent, then
outliers, then duplicate and rejected lines. `overall_score` is the
reading-weighted mean of the device scores.

## Database schema

| Table | Columns |
| --- | --- |
| `ingestion_jobs` | id, filename, file_hash (unique), status, total_rows, valid_rows, rejected_rows, imputed_cells, error_message, created_at, finished_at |
| `raw_readings` | id, job_id, row_number, raw_line (index on job_id, row_number) |
| `clean_readings` | id, job_id, device_id, timestamp, temperature, vibration, humidity, imputed_flags (JSON), index on (device_id, timestamp) |
| `rejected_rows` | id, job_id, row_number, raw_line, reason |
| `anomalies` | id, job_id, device_id, timestamp, metric, value, method, score |

`row_number` is the line number in the uploaded file, header included, so a
rejected row can be found in the original file immediately.

## Configuration

Every setting is an environment variable with the `IOT_` prefix, or lives in a
`.env` file. `DATABASE_URL` keeps its bare name so a hosting platform can
inject it.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./data/iot.db` | Any SQLAlchemy URL, e.g. `postgresql+psycopg://user:pass@host/db` |
| `IOT_MAX_UPLOAD_BYTES` | 52428800 | Upload size limit |
| `IOT_CHUNK_SIZE` | 10000 | Rows parsed per block |
| `IOT_INSERT_BATCH_SIZE` | 5000 | Rows per bulk INSERT |
| `IOT_TEMPERATURE_MIN/MAX` | -50 / 150 | Physical range |
| `IOT_VIBRATION_MIN/MAX` | 0 / 500 | Physical range |
| `IOT_HUMIDITY_MIN/MAX` | 0 / 100 | Physical range |
| `IOT_INTERPOLATION_LIMIT` | 3 | Max consecutive gaps bridged by interpolation |
| `IOT_ROLLING_WINDOW` | 5 | Window for the rolling-mean fallback |
| `IOT_ZSCORE_THRESHOLD` | 3.0 | z-score cut-off |
| `IOT_IQR_MULTIPLIER` | 1.5 | IQR fence width |
| `IOT_SPIKE_STD_THRESHOLD` | 4.0 | Spike cut-off in standard deviations |
| `IOT_SPIKE_WINDOW` | 7 | Window for the spike reference median |
| `IOT_MIN_READINGS_FOR_ANOMALY` | 10 | Devices below this are skipped |
| `IOT_DEFAULT_PAGE_SIZE` / `IOT_MAX_PAGE_SIZE` | 20 / 200 | Pagination |

## Docker

```bash
docker compose up --build          # API on http://localhost:8000
docker build -t iot-sensor-platform .
docker run -p 8000:8000 -v "$PWD/data:/data" iot-sensor-platform
```

The compose file keeps SQLite on a mounted `./data` volume at
`sqlite:////data/iot.db`. To use Postgres, point `DATABASE_URL` at it and add
the driver to `requirements.txt`.

## Tests

```bash
pytest            # 35 tests, ~1s
```

GitHub Actions runs the same suite on Python 3.11 and 3.12 for every push
to `main` and every pull request (`.github/workflows/ci.yml`).

The suite runs against a throwaway SQLite file (`tests/conftest.py` redirects
`DATABASE_URL` before the app is imported) and covers: valid upload, wrong
extension, empty and non-UTF8 files, wrong header, duplicate upload, oversized
upload, every rejection reason, duplicate handling (last row wins), non-numeric
values counted as missing, imputation values and flags, the gap limit, device
isolation, all three anomaly methods in isolation, imputed cells never being
flagged, short-series skipping, statistics, the quality report, pagination,
and a simulated crash that must leave no partial data.

## Design decisions

**Interpolation before a global average.** Sensor readings are a time series;
the best guess for a missing value is the value the sensor was moving between,
not the average of the whole column. On the drifting sensor in the sample data
the column mean is off by more than 10 units, while interpolation lands within
a fraction of a unit. The global mean survives only as the last resort, when a
device has no usable neighbours at all.

**A limit on interpolation gaps.** Bridging arbitrarily long gaps turns a
sensor outage into invented data that looks real. The limit (3 by default)
means short dropouts are repaired and long outages are handed to the weaker
fallbacks, where they are visible as `rolling_mean` or `global_mean` flags. The
flags are the point: a reader can always tell which cells were observed.

**Chunked parsing by line blocks.** The file is streamed in blocks of
`chunk_size` rows and each block is parsed with pandas, which keeps memory flat
on large uploads. Reading blocks of raw lines rather than letting
`pandas.read_csv` skip bad lines keeps every row's true line number, so a
rejection points at the exact line in the original file.

**Spike detection uses the device standard deviation, not the window's.** Two
traps here. A value inside its own window inflates that window's standard
deviation, which caps the score near `sqrt(window)` and the check could never
fire, so the reference window is shifted back by one reading. And a rolling
standard deviation over seven readings is unstable when those readings happen
to be nearly identical: dividing a small jump by a near-zero scale produced 121
temperature flags for 27 real spikes, against 29 with the device scale. The
rolling median still adapts to drift, so a drifting sensor is not reported as a
spike while a sudden jump is.

**One transaction per file.** All inserts happen in a single transaction. A
crash rolls back clean, raw, rejected and anomaly rows together, then a second
transaction records `status=failed` and the error message. A failed job can
never leave half a dataset behind.

**Background processing with a poll-able job.** `POST /upload` returns `202`
with a job id as soon as the file is validated and stored as a job, then
processes it in a `BackgroundTasks` worker. Large files do not hold the HTTP
connection open, and `GET /jobs/{id}` is the source of truth for progress.

**Naive UTC everywhere.** SQLite and Postgres disagree about timezone
awareness, so every timestamp is normalised to UTC and stored without an
offset. Input may carry any offset; the API returns UTC.

**Duplicates keep the last row.** Gateways retry, so the later copy of a
`(device_id, timestamp)` pair is usually the corrected one. The earlier copy is
recorded as rejected with reason `duplicate` rather than silently discarded.

## Known limitations

* Cleaned rows for one job are held in memory while per-device imputation runs,
  because interpolation needs each device's full sorted series. Parsing is
  chunked; this stage is not. A few million rows per file is fine, tens of
  millions is not.
* Anomaly detection runs per job. A device spread across several uploads is
  scored per upload, not across its whole history.
* Duplicate detection compares `(device_id, timestamp)` within one file.
* SQLite serialises writers; for concurrent ingestion use Postgres.
