import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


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
