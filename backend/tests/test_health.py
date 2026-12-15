"""Tests for application and database health endpoints."""

# Pytest injects fixtures by name; test names describe behavior without docstrings.
# pylint: disable=missing-function-docstring,redefined-outer-name

import os
from collections.abc import Generator
from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

with patch.dict(
    os.environ,
    {
        "POSTGRES_DB": "service_monitor_test",
        "POSTGRES_USER": "service_monitor_test",
        "POSTGRES_PASSWORD": "test-only-placeholder",
    },
):
    from app.database.session import get_db

@pytest.fixture
def client(
    api_test_app: FastAPI,
) -> Generator[TestClient, None, None]:
    """Provide a test client and reset dependency overrides after each test."""

    api_test_app.dependency_overrides.clear()
    with TestClient(api_test_app) as test_client:
        yield test_client
    api_test_app.dependency_overrides.clear()


def test_health_returns_application_status(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_database_health_runs_query_with_overridden_session(client: TestClient) -> None:
    db = Mock(spec=Session)

    def override_get_db() -> Generator[Session, None, None]:
        yield db

    client.app.dependency_overrides[get_db] = override_get_db

    response = client.get("/health/db")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
    db.execute.assert_called_once()
    assert str(db.execute.call_args.args[0]) == "SELECT 1"


def test_database_health_hides_connection_error_details(client: TestClient) -> None:
    db = Mock(spec=Session)
    db.execute.side_effect = SQLAlchemyError("private connection details")

    def override_get_db() -> Generator[Session, None, None]:
        yield db

    client.app.dependency_overrides[get_db] = override_get_db

    response = client.get("/health/db")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
