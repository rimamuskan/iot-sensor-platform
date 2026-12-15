"""Application settings.

Every tunable in the pipeline is read from the environment (prefix ``IOT_``) or
from a ``.env`` file, so thresholds can change per deployment without a code
change. ``DATABASE_URL`` is read without the prefix because that is the name
platforms such as Heroku/Render inject.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = BASE_DIR / "data"


class Settings(BaseSettings):
    """Runtime configuration for the API and the ingestion pipeline."""

    model_config = SettingsConfigDict(
        env_prefix="IOT_", env_file=".env", extra="ignore", case_sensitive=False
    )

    app_name: str = "IoT Sensor Data Quality & Anomaly Platform"
    api_version: str = "1.0.0"
    data_dir: Path = DEFAULT_DATA_DIR

    # DATABASE_URL keeps its bare name so a hosting platform can inject it.
    database_url: str = Field(
        default=f"sqlite:///{DEFAULT_DATA_DIR / 'iot.db'}",
        validation_alias=AliasChoices("DATABASE_URL", "IOT_DATABASE_URL"),
    )

    # --- upload / parsing -------------------------------------------------
    max_upload_bytes: int = 50 * 1024 * 1024  # 50 MiB
    chunk_size: int = 10_000  # rows parsed per block
    insert_batch_size: int = 5_000  # rows per bulk INSERT statement
    allowed_extension: str = ".txt"
    delimiter: str = "~"
    required_columns: tuple[str, ...] = (
        "device_id",
        "timestamp",
        "temperature",
        "vibration",
        "humidity",
    )
    sensor_columns: tuple[str, ...] = ("temperature", "vibration", "humidity")

    # --- physical plausibility ranges (out-of-range => rejected row) ------
    temperature_min: float = -50.0
    temperature_max: float = 150.0
    vibration_min: float = 0.0
    vibration_max: float = 500.0
    humidity_min: float = 0.0
    humidity_max: float = 100.0

    # --- cleaning ---------------------------------------------------------
    interpolation_limit: int = 3  # max consecutive gaps filled by interpolation
    rolling_window: int = 5  # window for the per-device rolling-mean fallback

    # --- anomaly detection ------------------------------------------------
    zscore_threshold: float = 3.0
    iqr_multiplier: float = 1.5
    spike_std_threshold: float = 4.0
    spike_window: int = 7
    min_readings_for_anomaly: int = 10

    # --- pagination -------------------------------------------------------
    default_page_size: int = 20
    max_page_size: int = 200

    @property
    def physical_ranges(self) -> dict[str, tuple[float, float]]:
        """Plausible ``(min, max)`` per sensor column."""
        return {
            "temperature": (self.temperature_min, self.temperature_max),
            "vibration": (self.vibration_min, self.vibration_max),
            "humidity": (self.humidity_min, self.humidity_max),
        }


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings object (cached)."""
    return Settings()
