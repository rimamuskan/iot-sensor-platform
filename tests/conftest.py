"""Shared fixtures.

The database URL is redirected to a throwaway SQLite file *before* the app is
imported, so tests never touch the development database.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP_DIR = tempfile.mkdtemp(prefix="iot-platform-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP_DIR) / 'test.db'}"
os.environ["IOT_DATA_DIR"] = _TMP_DIR

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def clean_database():
    """Give every test an empty schema."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client() -> TestClient:
    """A TestClient that runs startup/shutdown (and thus table creation)."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def session():
    """A direct session for asserting on stored rows."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
