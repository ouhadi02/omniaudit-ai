"""Tests for the application health endpoint."""

from fastapi.testclient import TestClient

from omniaudit import __version__
from omniaudit.api.main import app


def test_health() -> None:
    """The health endpoint returns the running application's version."""
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "version": __version__}
        schema = client.get("/openapi.json")
        assert schema.status_code == 200
        assert "/health" in schema.json()["paths"]
