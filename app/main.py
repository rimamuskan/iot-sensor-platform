"""FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.api import anomalies, devices, health, jobs, quality, upload
from app.config import get_settings
from app.db import init_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Create tables on startup."""
    init_db()
    logger.info("database ready at %s", get_settings().database_url)
    yield


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=__version__,
    description=(
        "Ingests tilde-delimited IoT sensor logs, validates and cleans them, "
        "detects anomalies and reports data quality."
    ),
    lifespan=lifespan,
)

app.include_router(health.router)
app.include_router(upload.router)
app.include_router(jobs.router)
app.include_router(devices.router)
app.include_router(anomalies.router)
app.include_router(quality.router)


@app.get("/", tags=["meta"], summary="Service banner")
def root() -> dict:
    """Small landing payload pointing at the docs."""
    return {
        "name": settings.app_name,
        "version": __version__,
        "docs": "/docs",
        "openapi": "/openapi.json",
    }
