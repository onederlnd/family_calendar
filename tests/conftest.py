import os

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture(autouse=True)
def isolate_from_local_settings(monkeypatch):
    """Tests must not see the developer's own .env file or FC_* environment variables
    (real Google credentials, timezone, ...)."""
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for name in list(os.environ):
        if name.startswith("FC_"):
            monkeypatch.delenv(name)
    # Nor the Google sign-in built into the app (tests that want it set their own).
    from app import google_client
    monkeypatch.setattr(google_client, "CLIENT_ID", "")
    monkeypatch.setattr(google_client, "CLIENT_SECRET", "")


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        household_name="Test Family",
        timezone="America/New_York",
    )


@pytest.fixture
def client(settings):
    # Using the client as a context manager runs startup (migrations + household seed).
    with TestClient(create_app(settings)) as c:
        yield c
