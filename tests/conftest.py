import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    """A fresh application with its own temporary seeded database."""
    application = create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "test.db"),
        "SEED_INCIDENT_COUNT": 40,
    })
    yield application


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def gis(app):
    return app.extensions["gis"]
