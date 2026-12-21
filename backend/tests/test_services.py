"""Tests for service, check, and incident API behavior using an isolated in-memory database."""

# Pytest injects fixtures by name; SQLAlchemy 2 sessionmaker is generic, although
# Astroid cannot infer its subscription. Test names and helper classes are descriptive.
# Explicit True/False comparisons assert the exact boolean values returned by the API.
# pylint: disable=missing-function-docstring,missing-class-docstring,redefined-outer-name,unsubscriptable-object,use-implicit-booleaness-not-comparison

import os
import socket
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import patch

import httpx2
import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

with patch.dict(
    os.environ,
    {
        "POSTGRES_DB": "service_monitor_test",
        "POSTGRES_USER": "service_monitor_test",
        "POSTGRES_PASSWORD": "test-only-placeholder",
    },
):
    from app.core.config import settings
    from app.core.security import create_access_token
    from app.api.routes import services as services_routes
    from app.database.base import Base
    from app.database.session import get_db
    from app.models import Incident, Service, ServiceCheck, User
    from app.schemas.service import ServiceCreate, ServiceUpdate
    from app.services import monitoring_service

TEST_JWT_SECRET = "service-route-test-secret-with-at-least-32-bytes"


@pytest.fixture
def session_factory() -> Generator[sessionmaker[Session], None, None]:
    """Create a fresh SQLite database for a test without touching PostgreSQL."""

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as db:
        db.add(
            User(
                id=1,
                name="Test owner",
                email="owner@example.test",
                password_hash="test-only-placeholder",
            )
        )
        db.commit()

    yield factory

    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def client(
    session_factory: sessionmaker[Session],
    api_test_app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient, None, None]:
    """Use a persisted test user and real bearer authentication with SQLite."""

    api_test_app.dependency_overrides.clear()
    monkeypatch.setattr(
        settings,
        "jwt_secret_key",
        SecretStr(TEST_JWT_SECRET),
    )

    def override_get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api_test_app.dependency_overrides[get_db] = override_get_db
    with TestClient(api_test_app) as test_client:
        test_client.headers["Authorization"] = (
            f"Bearer {create_access_token(1)}"
        )
        yield test_client
    api_test_app.dependency_overrides.clear()


def create_payload(**overrides: object) -> dict[str, object]:
    """Return a valid service request body with optional test overrides."""

    return {
        "name": "Example service",
        "url": "https://example.com",
        **overrides,
    }


def mock_manual_monitoring(
    monkeypatch: pytest.MonkeyPatch,
    session_factory: sessionmaker[Session],
    status_code: int = 200,
) -> list[str]:
    """Use isolated persistence, synthetic public DNS, and mocked HTTP for API checks."""

    requested_urls: list[str] = []

    def resolve_public_address(
        _hostname: str,
        port: int | str | None,
        *,
        type: int,  # pylint: disable=redefined-builtin
    ) -> list[tuple[int, int, int, str, tuple[str, int | str]]]:
        return [
            (
                socket.AF_INET,
                type,
                socket.IPPROTO_TCP,
                "",
                ("8.8.8.8", 443 if port is None else port),
            )
        ]

    def response_handler(request: httpx2.Request) -> httpx2.Response:
        requested_urls.append(str(request.url))
        return httpx2.Response(status_code, request=request)

    def mocked_client(**kwargs: Any) -> httpx2.Client:
        kwargs["transport"] = httpx2.MockTransport(response_handler)
        return httpx2.Client(**kwargs)

    monkeypatch.setattr(monitoring_service, "SessionLocal", session_factory)
    monkeypatch.setattr(monitoring_service.socket, "getaddrinfo", resolve_public_address)
    monkeypatch.setattr(monitoring_service, "Client", mocked_client)
    return requested_urls


def add_service_record(
    session_factory: sessionmaker[Session],
    name: str,
    *,
    user_id: int = 1,
) -> int:
    """Insert a service directly into the isolated API test database."""

    with session_factory() as db:
        if db.get(User, user_id) is None:
            db.add(
                User(
                    id=user_id,
                    name=f"Test owner {user_id}",
                    email=f"owner-{user_id}@example.test",
                    password_hash="test-only-placeholder",
                )
            )
            db.flush()
        service = Service(
            user_id=user_id,
            name=name,
            url="https://example.test/",
        )
        db.add(service)
        db.commit()
        return service.id


def add_user_record(
    session_factory: sessionmaker[Session],
    user_id: int,
) -> None:
    """Persist another user for authenticated ownership-isolation tests."""

    with session_factory() as db:
        if db.get(User, user_id) is None:
            db.add(
                User(
                    id=user_id,
                    name=f"Test user {user_id}",
                    email=f"user-{user_id}@example.test",
                    password_hash="test-only-placeholder",
                )
            )
            db.commit()


def auth_headers(user_id: int) -> dict[str, str]:
    """Create a signed test token header for an already-persisted test user."""

    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def add_service_check(
    session_factory: sessionmaker[Session],
    service_id: int,
    checked_at: datetime,
    *,
    is_available: bool = True,
) -> int:
    """Insert a check with a controlled timestamp and return its ID."""

    check = ServiceCheck(
        service_id=service_id,
        is_available=is_available,
        status_code=200 if is_available else 503,
        response_time_ms=42,
        error_message=None if is_available else "HTTP status 503",
        checked_at=checked_at,
    )
    with session_factory() as db:
        db.add(check)
        db.commit()
        return check.id


def add_incident_record(
    session_factory: sessionmaker[Session],
    service_id: int,
    opened_at: datetime,
    *,
    status: str = "open",
    resolved_at: datetime | None = None,
    title: str = "Service unavailable",
    description: str | None = "Opened after an unavailable check.",
) -> int:
    """Persist an incident with controlled lifecycle timestamps."""

    with session_factory() as db:
        incident = Incident(
            service_id=service_id,
            title=title,
            description=description,
            status=status,
            opened_at=opened_at,
            resolved_at=resolved_at,
        )
        db.add(incident)
        db.commit()
        return incident.id


def test_service_check_history_returns_newest_first_with_expected_fields(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service_record(session_factory, "History service")
    older_time = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    newer_time = older_time + timedelta(hours=1)
    older_id = add_service_check(session_factory, service_id, older_time)
    newer_id = add_service_check(
        session_factory,
        service_id,
        newer_time,
        is_available=False,
    )

    response = client.get(f"/services/{service_id}/checks")

    assert response.status_code == 200
    checks = response.json()
    assert [check["id"] for check in checks] == [newer_id, older_id]
    assert set(checks[0]) == {
        "id",
        "service_id",
        "is_available",
        "status_code",
        "response_time_ms",
        "error_message",
        "checked_at",
    }
    assert checks[0] == {
        "id": newer_id,
        "service_id": service_id,
        "is_available": False,
        "status_code": 503,
        "response_time_ms": 42,
        "error_message": "HTTP status 503",
        "checked_at": checks[0]["checked_at"],
    }


def test_service_check_history_returns_empty_list_for_service_without_checks(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service_record(session_factory, "No history")

    response = client.get(f"/services/{service_id}/checks")

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize(
    ("availability_filter", "expected_availability"),
    [("true", True), ("false", False)],
)
def test_service_check_history_filters_by_availability(
    client: TestClient,
    session_factory: sessionmaker[Session],
    availability_filter: str,
    expected_availability: bool,
) -> None:
    service_id = add_service_record(session_factory, "Availability filter")
    checked_at = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    add_service_check(session_factory, service_id, checked_at, is_available=True)
    unavailable_id = add_service_check(
        session_factory,
        service_id,
        checked_at,
        is_available=False,
    )

    response = client.get(
        f"/services/{service_id}/checks",
        params={"is_available": availability_filter},
    )

    assert response.status_code == 200
    checks = response.json()
    assert all(check["is_available"] is expected_availability for check in checks)
    if expected_availability:
        assert len(checks) == 1
    else:
        assert [check["id"] for check in checks] == [unavailable_id]


def test_service_check_history_date_range_includes_start_and_excludes_end(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service_record(session_factory, "Date boundaries")
    start = datetime(2026, 1, 1, 11, tzinfo=timezone.utc)
    end = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    before_start_id = add_service_check(session_factory, service_id, start - timedelta(hours=1))
    start_id = add_service_check(session_factory, service_id, start)
    add_service_check(session_factory, service_id, end)

    response = client.get(
        f"/services/{service_id}/checks",
        params={"start_date": start.isoformat(), "end_date": end.isoformat()},
    )

    assert response.status_code == 200
    assert [check["id"] for check in response.json()] == [start_id]
    assert before_start_id not in [check["id"] for check in response.json()]


def test_service_check_history_combines_date_and_availability_filters(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service_record(session_factory, "Combined filters")
    start = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    inside_available_id = add_service_check(session_factory, service_id, start)
    inside_unavailable_id = add_service_check(
        session_factory,
        service_id,
        start + timedelta(hours=1),
        is_available=False,
    )
    add_service_check(
        session_factory,
        service_id,
        start + timedelta(hours=2),
        is_available=False,
    )

    response = client.get(
        f"/services/{service_id}/checks",
        params={
            "start_date": start.isoformat(),
            "end_date": (start + timedelta(hours=2)).isoformat(),
            "is_available": "false",
        },
    )

    assert response.status_code == 200
    assert [check["id"] for check in response.json()] == [inside_unavailable_id]
    assert inside_available_id not in [check["id"] for check in response.json()]


def test_service_check_history_uses_default_limit_of_fifty(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service_record(session_factory, "Default limit")
    checked_at = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    ids = [
        add_service_check(session_factory, service_id, checked_at)
        for _ in range(51)
    ]

    response = client.get(f"/services/{service_id}/checks")

    assert response.status_code == 200
    checks = response.json()
    assert len(checks) == 50
    assert [check["id"] for check in checks] == list(reversed(ids[1:]))


def test_service_check_history_supports_custom_limit_offset_and_stable_order(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service_record(session_factory, "Page history")
    first_time = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    tie_time = first_time + timedelta(hours=1)
    newest_time = first_time + timedelta(hours=2)
    add_service_check(session_factory, service_id, first_time)
    tied_older_id = add_service_check(session_factory, service_id, tie_time)
    tied_newer_id = add_service_check(session_factory, service_id, tie_time)
    add_service_check(session_factory, service_id, newest_time)

    response = client.get(
        f"/services/{service_id}/checks",
        params={"limit": 2, "offset": 1},
    )

    assert response.status_code == 200
    assert [check["id"] for check in response.json()] == [tied_newer_id, tied_older_id]


def test_service_check_history_accepts_maximum_limit(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service_record(session_factory, "Maximum limit")

    response = client.get(f"/services/{service_id}/checks", params={"limit": 100})

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize(
    "params",
    [
        {"start_date": "not-a-datetime"},
        {"start_date": "2026-01-01T10:00:00"},
        {"end_date": "2026-01-01T10:00:00"},
    ],
)
def test_service_check_history_rejects_invalid_or_naive_dates(
    client: TestClient,
    session_factory: sessionmaker[Session],
    params: dict[str, str],
) -> None:
    service_id = add_service_record(session_factory, "Invalid dates")

    response = client.get(f"/services/{service_id}/checks", params=params)

    assert response.status_code == 422


@pytest.mark.parametrize("same_or_reversed", ["same", "reversed"])
def test_service_check_history_rejects_invalid_date_ranges(
    client: TestClient,
    session_factory: sessionmaker[Session],
    same_or_reversed: str,
) -> None:
    service_id = add_service_record(session_factory, "Invalid range")
    start = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    end = start if same_or_reversed == "same" else start - timedelta(minutes=1)

    response = client.get(
        f"/services/{service_id}/checks",
        params={"start_date": start.isoformat(), "end_date": end.isoformat()},
    )

    assert response.status_code == 422


@pytest.mark.parametrize("limit", [0, 101])
def test_service_check_history_rejects_limit_outside_allowed_range(
    client: TestClient,
    session_factory: sessionmaker[Session],
    limit: int,
) -> None:
    service_id = add_service_record(session_factory, "Invalid limit")

    response = client.get(f"/services/{service_id}/checks", params={"limit": limit})

    assert response.status_code == 422


def test_service_check_history_rejects_negative_offset(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service_record(session_factory, "Invalid offset")

    response = client.get(f"/services/{service_id}/checks", params={"offset": -1})

    assert response.status_code == 422


@pytest.mark.parametrize("service_id", [999])
def test_service_check_history_returns_404_for_nonexistent_service(
    client: TestClient,
    service_id: int,
) -> None:
    response = client.get(f"/services/{service_id}/checks")

    assert response.status_code == 404
    assert response.json() == {"detail": "Service not found"}


def test_service_check_history_returns_404_for_service_owned_by_another_user(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    other_service_id = add_service_record(
        session_factory,
        "Other owner's service",
        user_id=2,
    )
    add_service_check(
        session_factory,
        other_service_id,
        datetime(2026, 1, 1, 10, tzinfo=timezone.utc),
    )

    response = client.get(f"/services/{other_service_id}/checks")

    assert response.status_code == 404
    assert response.json() == {"detail": "Service not found"}


def test_service_check_history_excludes_checks_for_other_services_and_owners(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    owned_service_id = add_service_record(session_factory, "Owned service")
    other_owned_service_id = add_service_record(session_factory, "Another owned service")
    foreign_service_id = add_service_record(
        session_factory,
        "Foreign service",
        user_id=2,
    )
    checked_at = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    owned_check_id = add_service_check(session_factory, owned_service_id, checked_at)
    add_service_check(session_factory, other_owned_service_id, checked_at)
    add_service_check(session_factory, foreign_service_id, checked_at)

    response = client.get(f"/services/{owned_service_id}/checks")

    assert response.status_code == 200
    assert [check["id"] for check in response.json()] == [owned_check_id]


@pytest.mark.parametrize(
    ("destination_status", "expected_available"),
    [(200, True), (500, False)],
)
def test_manual_check_endpoint_persists_result_and_adds_it_to_history(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    destination_status: int,
    expected_available: bool,
) -> None:
    requested_urls = mock_manual_monitoring(
        monkeypatch,
        session_factory,
        status_code=destination_status,
    )
    created = client.post("/services", json=create_payload()).json()

    post_commit_database_operations: list[str] = []
    refreshes_before_commit: list[str] = []
    completed_commits: list[bool] = []

    class ObserveTransactionSession(Session):
        def _check_commit_state(self, operation: str) -> None:
            if getattr(self, "commit_completed", False):
                post_commit_database_operations.append(operation)
                raise AssertionError(f"{operation} ran after commit")

        def execute(self, *args: Any, **kwargs: Any) -> Any:
            self._check_commit_state("execute")
            return super().execute(*args, **kwargs)

        def flush(self, *args: Any, **kwargs: Any) -> None:
            self._check_commit_state("flush")
            super().flush(*args, **kwargs)

        def refresh(
            self,
            instance: Any,
            attribute_names: Any = None,
            with_for_update: Any = None,
        ) -> None:
            self._check_commit_state("refresh")
            refreshes_before_commit.append(type(instance).__name__)
            super().refresh(
                instance,
                attribute_names=attribute_names,
                with_for_update=with_for_update,
            )

        def commit(self) -> None:
            super().commit()
            self.commit_completed = True
            completed_commits.append(True)

    expiring_factory = sessionmaker(
        bind=session_factory.kw["bind"],
        class_=ObserveTransactionSession,
        autoflush=False,
        expire_on_commit=True,
    )
    monkeypatch.setattr(monitoring_service, "SessionLocal", expiring_factory)

    response = client.post(f"/services/{created['id']}/checks")

    assert response.status_code == 201
    check = response.json()
    assert set(check) == {
        "id",
        "service_id",
        "is_available",
        "status_code",
        "response_time_ms",
        "error_message",
        "checked_at",
    }
    assert check["service_id"] == created["id"]
    assert check["is_available"] is expected_available
    assert check["status_code"] == destination_status
    assert check["error_message"] == (
        None if expected_available else f"HTTP status {destination_status}"
    )
    assert check["response_time_ms"] >= 0
    assert requested_urls == ["https://8.8.8.8/"]
    assert refreshes_before_commit == ["ServiceCheck"]
    assert completed_commits == [True]
    assert post_commit_database_operations == []

    history = client.get(f"/services/{created['id']}/checks")
    assert history.status_code == 200
    assert history.json() == [check]


def test_manual_check_is_allowed_for_inactive_service_without_activating_it(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested_urls = mock_manual_monitoring(monkeypatch, session_factory)
    created = client.post(
        "/services",
        json=create_payload(name="Inactive manual check", is_active=False),
    ).json()

    response = client.post(f"/services/{created['id']}/checks")
    service_after_check = client.get(f"/services/{created['id']}")

    assert response.status_code == 201
    assert response.json()["is_available"] is True
    assert service_after_check.status_code == 200
    assert service_after_check.json()["is_active"] is False
    assert requested_urls == ["https://8.8.8.8/"]


def test_manual_checks_update_incident_lifecycle_for_inactive_service(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outage_urls = mock_manual_monitoring(
        monkeypatch,
        session_factory,
        status_code=503,
    )
    created = client.post(
        "/services",
        json=create_payload(name="Inactive incident service", is_active=False),
    ).json()

    outage_response = client.post(f"/services/{created['id']}/checks")
    assert outage_response.status_code == 201
    assert outage_response.json()["is_available"] is False

    with session_factory() as db:
        open_incident = db.scalar(
            select(Incident).where(
                Incident.service_id == created["id"],
                Incident.status == "open",
            )
        )
        assert open_incident is not None
        incident_id = open_incident.id

    recovery_urls = mock_manual_monitoring(
        monkeypatch,
        session_factory,
        status_code=200,
    )
    recovery_response = client.post(f"/services/{created['id']}/checks")
    service_after_checks = client.get(f"/services/{created['id']}")

    assert recovery_response.status_code == 201
    assert recovery_response.json()["is_available"] is True
    assert service_after_checks.status_code == 200
    assert service_after_checks.json()["is_active"] is False
    assert outage_urls == ["https://8.8.8.8/"]
    assert recovery_urls == ["https://8.8.8.8/"]

    with session_factory() as db:
        incident = db.get(Incident, incident_id)
        assert incident is not None
        assert incident.status == "resolved"
        assert incident.resolved_at is not None


@pytest.mark.parametrize("service_kind", ["missing", "other_owner"])
def test_manual_check_returns_404_without_request_for_unowned_service(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    service_kind: str,
) -> None:
    requested_urls = mock_manual_monitoring(monkeypatch, session_factory)
    if service_kind == "missing":
        service_id = 999
    else:
        service_id = add_service_record(
            session_factory,
            "Another owner's service",
            user_id=2,
        )

    response = client.post(f"/services/{service_id}/checks")

    assert response.status_code == 404
    assert response.json() == {"detail": "Service not found"}
    assert requested_urls == []


def test_manual_check_returns_generic_error_when_persistence_fails(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_manual_monitoring(monkeypatch, session_factory, status_code=503)
    created = client.post("/services", json=create_payload()).json()
    commit_saw_pending_incident: list[bool] = []

    class FailCommitSession(Session):
        def commit(self) -> None:
            commit_saw_pending_incident.append(
                any(isinstance(instance, Incident) for instance in self.new)
            )
            raise SQLAlchemyError("private database detail")

    failing_factory = sessionmaker(
        bind=session_factory.kw["bind"],
        class_=FailCommitSession,
        autoflush=False,
        expire_on_commit=False,
    )
    monkeypatch.setattr(monitoring_service, "SessionLocal", failing_factory)

    response = client.post(f"/services/{created['id']}/checks")

    assert response.status_code == 500
    assert response.json() == {"detail": "Unable to create service check"}
    assert "private database detail" not in response.text
    assert commit_saw_pending_incident == [True]
    with session_factory() as db:
        assert db.scalars(select(ServiceCheck)).all() == []
        assert db.scalars(select(Incident)).all() == []


def test_manual_check_refresh_failure_rolls_back_check_and_incident(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_manual_monitoring(monkeypatch, session_factory, status_code=503)
    created = client.post("/services", json=create_payload()).json()
    refresh_saw_pending_incident: list[bool] = []

    class FailResponseRefreshSession(Session):
        def refresh(
            self,
            instance: Any,
            attribute_names: Any = None,
            with_for_update: Any = None,
        ) -> None:
            if isinstance(instance, ServiceCheck) and attribute_names is None:
                refresh_saw_pending_incident.append(
                    any(isinstance(item, Incident) for item in self.new)
                )
                raise SQLAlchemyError("private refresh detail")
            super().refresh(
                instance,
                attribute_names=attribute_names,
                with_for_update=with_for_update,
            )

    failing_factory = sessionmaker(
        bind=session_factory.kw["bind"],
        class_=FailResponseRefreshSession,
        autoflush=False,
        expire_on_commit=True,
    )
    monkeypatch.setattr(monitoring_service, "SessionLocal", failing_factory)

    response = client.post(f"/services/{created['id']}/checks")

    assert response.status_code == 500
    assert response.json() == {"detail": "Unable to create service check"}
    assert "private refresh detail" not in response.text
    assert refresh_saw_pending_incident == [True]
    with session_factory() as db:
        assert db.scalars(select(ServiceCheck)).all() == []
        assert db.scalars(select(Incident)).all() == []


def test_manual_check_returns_generic_error_when_incident_processing_fails(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_manual_monitoring(monkeypatch, session_factory, status_code=503)
    created = client.post("/services", json=create_payload()).json()
    update_incident = monitoring_service.update_incident_for_check

    def fail_after_incident_is_added(db: Session, check: ServiceCheck) -> None:
        update_incident(db, check)
        raise SQLAlchemyError("private incident processing detail")

    monkeypatch.setattr(
        monitoring_service,
        "update_incident_for_check",
        fail_after_incident_is_added,
    )

    response = client.post(f"/services/{created['id']}/checks")

    assert response.status_code == 500
    assert response.json() == {"detail": "Unable to create service check"}
    assert "private incident processing detail" not in response.text
    with session_factory() as db:
        assert db.scalars(select(ServiceCheck)).all() == []
        assert db.scalars(select(Incident)).all() == []


def test_incident_history_returns_expected_fields_and_lifecycle_timestamps(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    created = client.post("/services", json=create_payload()).json()
    service_id = created["id"]
    opened_at = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    resolved_at = opened_at + timedelta(minutes=8)
    open_id = add_incident_record(session_factory, service_id, opened_at)
    resolved_id = add_incident_record(
        session_factory,
        service_id,
        opened_at + timedelta(minutes=2),
        status="resolved",
        resolved_at=resolved_at,
        title="Recovered service",
        description=None,
    )

    response = client.get(f"/services/{service_id}/incidents")

    assert response.status_code == 200
    incidents = response.json()
    assert [incident["id"] for incident in incidents] == [resolved_id, open_id]
    expected_fields = {
        "id",
        "service_id",
        "title",
        "description",
        "status",
        "opened_at",
        "resolved_at",
    }
    assert all(set(incident) == expected_fields for incident in incidents)
    assert incidents[0]["status"] == "resolved"
    assert incidents[0]["description"] is None
    assert datetime.fromisoformat(incidents[0]["resolved_at"]) == resolved_at.replace(
        tzinfo=None
    )
    assert incidents[1]["status"] == "open"
    assert incidents[1]["resolved_at"] is None


def test_incident_history_returns_empty_list_for_owned_service_without_incidents(
    client: TestClient,
) -> None:
    created = client.post("/services", json=create_payload()).json()

    response = client.get(f"/services/{created['id']}/incidents")

    assert response.status_code == 200
    assert response.json() == []


def test_incident_history_filters_by_status_and_defaults_to_both_states(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    created = client.post("/services", json=create_payload()).json()
    service_id = created["id"]
    opened_at = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    open_id = add_incident_record(
        session_factory,
        service_id,
        opened_at,
        title="Current outage",
    )
    resolved_id = add_incident_record(
        session_factory,
        service_id,
        opened_at + timedelta(minutes=1),
        status="resolved",
        resolved_at=opened_at + timedelta(minutes=4),
        title="Past outage",
    )

    all_response = client.get(f"/services/{service_id}/incidents")
    open_response = client.get(f"/services/{service_id}/incidents?status=open")
    resolved_response = client.get(f"/services/{service_id}/incidents?status=resolved")

    assert all_response.status_code == 200
    assert [incident["id"] for incident in all_response.json()] == [resolved_id, open_id]
    assert open_response.status_code == 200
    assert [incident["id"] for incident in open_response.json()] == [open_id]
    assert resolved_response.status_code == 200
    assert [incident["id"] for incident in resolved_response.json()] == [resolved_id]


@pytest.mark.parametrize(
    "query",
    ["status=closed", "limit=0", "limit=101", "offset=-1"],
)
def test_incident_history_rejects_invalid_query_values(
    client: TestClient,
    query: str,
) -> None:
    created = client.post("/services", json=create_payload()).json()

    response = client.get(f"/services/{created['id']}/incidents?{query}")

    assert response.status_code == 422


def test_incident_history_uses_default_limit_pagination_and_stable_ordering(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    created = client.post("/services", json=create_payload()).json()
    service_id = created["id"]
    base_time = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    records = [
        Incident(
            service_id=service_id,
            title=f"Resolved incident {index}",
            description=None,
            status="resolved",
            opened_at=base_time + timedelta(minutes=index),
            resolved_at=base_time + timedelta(minutes=index + 1),
        )
        for index in range(50)
    ]
    tied_opened_at = base_time + timedelta(hours=1)
    records.extend(
        Incident(
            service_id=service_id,
            title=f"Tied incident {index}",
            description=None,
            status="resolved",
            opened_at=tied_opened_at,
            resolved_at=tied_opened_at + timedelta(minutes=1),
        )
        for index in range(3)
    )
    with session_factory() as db:
        db.add_all(records)
        db.commit()
        expected_ids = [
            record.id
            for record in sorted(
                records,
                key=lambda incident: (incident.opened_at, incident.id),
                reverse=True,
            )
        ]

    default_response = client.get(f"/services/{service_id}/incidents")
    page_response = client.get(
        f"/services/{service_id}/incidents?limit=2&offset=1"
    )
    maximum_page_response = client.get(
        f"/services/{service_id}/incidents?limit=100"
    )

    assert default_response.status_code == 200
    assert len(default_response.json()) == 50
    assert [item["id"] for item in default_response.json()] == expected_ids[:50]
    assert [item["id"] for item in default_response.json()[:3]] == [
        records[52].id,
        records[51].id,
        records[50].id,
    ]
    assert page_response.status_code == 200
    assert [item["id"] for item in page_response.json()] == expected_ids[1:3]
    assert maximum_page_response.status_code == 200
    assert len(maximum_page_response.json()) == 53


def test_incident_history_enforces_ownership_and_service_isolation(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    owned_service = client.post(
        "/services",
        json=create_payload(name="Owned incident service"),
    ).json()
    other_owned_service_id = add_service_record(session_factory, "Second owned service")
    foreign_service_id = add_service_record(
        session_factory,
        "Foreign incident service",
        user_id=2,
    )
    opened_at = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    owned_incident_id = add_incident_record(
        session_factory,
        owned_service["id"],
        opened_at,
        title="Owned incident",
    )
    add_incident_record(
        session_factory,
        other_owned_service_id,
        opened_at,
        title="Other service incident",
    )
    add_incident_record(
        session_factory,
        foreign_service_id,
        opened_at,
        title="Private foreign incident",
    )

    owned_response = client.get(f"/services/{owned_service['id']}/incidents")
    client_owner_override_response = client.get(
        f"/services/{owned_service['id']}/incidents?owner_id=2"
    )
    missing_response = client.get("/services/999/incidents")
    foreign_response = client.get(f"/services/{foreign_service_id}/incidents")

    assert owned_response.status_code == 200
    assert [item["id"] for item in owned_response.json()] == [owned_incident_id]
    assert client_owner_override_response.status_code == 200
    assert [item["id"] for item in client_owner_override_response.json()] == [
        owned_incident_id
    ]
    assert "Private foreign incident" not in owned_response.text
    assert missing_response.status_code == foreign_response.status_code == 404
    assert missing_response.json() == foreign_response.json() == {
        "detail": "Service not found"
    }
    assert "Private foreign incident" not in foreign_response.text


def test_incident_history_query_failure_returns_generic_server_error(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created = client.post("/services", json=create_payload()).json()

    def fail_query(*args: Any, **kwargs: Any) -> list[Incident]:
        raise SQLAlchemyError("private incident query detail")

    monkeypatch.setattr(services_routes, "list_incidents", fail_query)

    response = client.get(f"/services/{created['id']}/incidents")

    assert response.status_code == 500
    assert response.json() == {"detail": "Unable to retrieve service incidents"}
    assert "private incident query detail" not in response.text


def test_incident_history_includes_automatic_and_manual_check_incidents(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_manual_monitoring(monkeypatch, session_factory, status_code=503)
    active_service = client.post(
        "/services",
        json=create_payload(name="Automatic incident service"),
    ).json()
    inactive_service = client.post(
        "/services",
        json=create_payload(name="Manual incident service", is_active=False),
    ).json()

    sweep_result = monitoring_service.run_monitoring_sweep(session_factory)
    manual_response = client.post(f"/services/{inactive_service['id']}/checks")
    automatic_history = client.get(
        f"/services/{active_service['id']}/incidents"
    )
    manual_history = client.get(
        f"/services/{inactive_service['id']}/incidents"
    )

    assert sweep_result.attempted == sweep_result.persisted == 1
    assert manual_response.status_code == 201
    assert automatic_history.status_code == manual_history.status_code == 200
    assert len(automatic_history.json()) == len(manual_history.json()) == 1
    assert automatic_history.json()[0]["status"] == "open"
    assert manual_history.json()[0]["status"] == "open"


def test_create_service_persists_service_for_authenticated_user(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    response = client.post("/services", json=create_payload())

    assert response.status_code == 201
    result = response.json()
    assert result == {
        "id": 1,
        "name": "Example service",
        "url": "https://example.com/",
        "description": None,
        "is_active": True,
        "created_at": result["created_at"],
        "updated_at": result["updated_at"],
    }
    with session_factory() as db:
        service = db.get(Service, result["id"])
        assert service is not None
        assert service.user_id == 1


@pytest.mark.parametrize(
    ("schema", "required_fields"),
    [
        (ServiceCreate, {"name": "Example service", "url": "https://example.com"}),
        (ServiceUpdate, {}),
    ],
    ids=["create", "update"],
)
@pytest.mark.parametrize("description_length", [1, 999, 1000])
def test_service_schemas_accept_descriptions_through_limit(
    schema: type[ServiceCreate] | type[ServiceUpdate],
    required_fields: dict[str, str],
    description_length: int,
) -> None:
    schema.model_validate({
        **required_fields,
        "description": "x" * description_length,
    })


@pytest.mark.parametrize(
    ("schema", "required_fields"),
    [
        (ServiceCreate, {"name": "Example service", "url": "https://example.com"}),
        (ServiceUpdate, {}),
    ],
    ids=["create", "update"],
)
def test_service_schemas_allow_omitted_or_null_descriptions(
    schema: type[ServiceCreate] | type[ServiceUpdate],
    required_fields: dict[str, str],
) -> None:
    assert schema.model_validate(required_fields).description is None
    assert schema.model_validate({**required_fields, "description": None}).description is None


@pytest.mark.parametrize(
    ("schema", "required_fields"),
    [
        (ServiceCreate, {"name": "Example service", "url": "https://example.com"}),
        (ServiceUpdate, {}),
    ],
    ids=["create", "update"],
)
def test_service_schemas_reject_descriptions_over_limit(
    schema: type[ServiceCreate] | type[ServiceUpdate],
    required_fields: dict[str, str],
) -> None:
    with pytest.raises(ValidationError):
        schema.model_validate({
            **required_fields,
            "description": "x" * 1001,
        })


def test_create_service_persists_description_at_limit(client: TestClient) -> None:
    description = "x" * 1000

    response = client.post("/services", json=create_payload(description=description))

    assert response.status_code == 201
    assert response.json()["description"] == description


def test_create_service_rejects_description_over_limit(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    description = "x" * 1001

    response = client.post("/services", json=create_payload(description=description))

    assert response.status_code == 422
    assert description not in response.text
    with session_factory() as db:
        assert db.scalars(select(Service)).all() == []


def test_patch_service_accepts_description_at_limit_and_null(client: TestClient) -> None:
    created = client.post("/services", json=create_payload(description="Initial")).json()
    description = "x" * 1000

    at_limit = client.patch(
        f"/services/{created['id']}",
        json={"description": description},
    )
    cleared = client.patch(
        f"/services/{created['id']}",
        json={"description": None},
    )

    assert at_limit.status_code == 200
    assert at_limit.json()["description"] == description
    assert cleared.status_code == 200
    assert cleared.json()["description"] is None


def test_patch_service_rejects_description_over_limit_without_changing_value(
    client: TestClient,
) -> None:
    created = client.post("/services", json=create_payload(description="Preserve this")).json()
    description = "x" * 1001

    response = client.patch(
        f"/services/{created['id']}",
        json={"description": description},
    )

    assert response.status_code == 422
    assert description not in response.text
    current = client.get(f"/services/{created['id']}")
    assert current.status_code == 200
    assert current.json()["description"] == "Preserve this"


def test_create_service_rejects_invalid_url(client: TestClient) -> None:
    response = client.post("/services", json=create_payload(url="not-a-url"))

    assert response.status_code == 422


@pytest.mark.parametrize(
    "url",
    [
        "https://credential-user-marker@example.com",
        "https://credential-user-marker:credential-password-marker@example.com",
        "https://:credential-password-marker@example.com",
    ],
)
def test_create_service_rejects_url_credentials_without_echoing_them(
    client: TestClient,
    url: str,
) -> None:
    response = client.post("/services", json=create_payload(url=url))

    assert response.status_code == 422
    assert "credential-user-marker" not in response.text
    assert "credential-password-marker" not in response.text


@pytest.mark.parametrize(
    "url",
    [
        "https://credential-user-marker@example.com",
        "https://credential-user-marker:credential-password-marker@example.com",
        "https://:credential-password-marker@example.com",
    ],
)
def test_patch_service_rejects_url_credentials_without_echoing_them(
    client: TestClient,
    url: str,
) -> None:
    created = client.post("/services", json=create_payload()).json()

    response = client.patch(f"/services/{created['id']}", json={"url": url})

    assert response.status_code == 422
    assert "credential-user-marker" not in response.text
    assert "credential-password-marker" not in response.text


@pytest.mark.parametrize(
    ("legacy_url", "expected_url", "username", "password"),
    [
        (
            "https://legacy-user-marker:legacy-password-marker@"
            "example.test:8443/health?region=west#status",
            "https://example.test:8443/health?region=west#status",
            "legacy-user-marker",
            "legacy-password-marker",
        ),
        (
            "https://ipv6-user-marker:ipv6-password-marker@"
            "[2001:db8::5]:9443/health?region=west#status",
            "https://[2001:db8::5]:9443/health?region=west#status",
            "ipv6-user-marker",
            "ipv6-password-marker",
        ),
    ],
)
@pytest.mark.parametrize("endpoint", ["list", "detail"])
def test_service_responses_sanitize_legacy_url_credentials(
    client: TestClient,
    session_factory: sessionmaker[Session],
    legacy_url: str,
    expected_url: str,
    username: str,
    password: str,
    endpoint: str,
) -> None:
    with session_factory() as db:
        legacy_service = Service(
            user_id=1,
            name="Legacy service",
            url=legacy_url,
        )
        db.add(legacy_service)
        db.commit()
        service_id = legacy_service.id

    response = (
        client.get("/services")
        if endpoint == "list"
        else client.get(f"/services/{service_id}")
    )

    assert response.status_code == 200
    body = response.json()
    service_data = body[0] if endpoint == "list" else body
    assert service_data["id"] == service_id
    assert service_data["url"] == expected_url
    assert set(service_data) == {
        "id",
        "name",
        "url",
        "description",
        "is_active",
        "created_at",
        "updated_at",
    }
    assert username not in response.text
    assert password not in response.text

    with session_factory() as db:
        stored_service = db.get(Service, service_id)
        assert stored_service is not None
        assert stored_service.url == legacy_url


def test_create_service_rejects_client_supplied_owner_id(client: TestClient) -> None:
    response = client.post("/services", json=create_payload(user_id=2))

    assert response.status_code == 422


def test_list_services_and_filter_by_active_status(client: TestClient) -> None:
    client.post("/services", json=create_payload(name="Active service"))
    client.post(
        "/services",
        json=create_payload(name="Inactive service", is_active=False),
    )

    all_services = client.get("/services")
    active_services = client.get("/services?is_active=true")
    inactive_services = client.get("/services?is_active=false")

    assert all_services.status_code == 200
    assert [item["name"] for item in all_services.json()] == [
        "Active service",
        "Inactive service",
    ]
    assert [item["name"] for item in active_services.json()] == ["Active service"]
    assert [item["name"] for item in inactive_services.json()] == ["Inactive service"]


def test_list_services_returns_empty_list(client: TestClient) -> None:
    response = client.get("/services")

    assert response.status_code == 200
    assert response.json() == []


def test_get_existing_service(client: TestClient) -> None:
    created = client.post("/services", json=create_payload()).json()

    response = client.get(f"/services/{created['id']}")

    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_get_nonexistent_service_returns_404(client: TestClient) -> None:
    response = client.get("/services/999")

    assert response.status_code == 404
    assert response.json() == {"detail": "Service not found"}


def test_service_owned_by_another_user_is_not_accessible(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        other_user = User(
            id=2,
            name="Another owner",
            email="other@example.test",
            password_hash="test-only-placeholder",
        )
        db.add(other_user)
        db.flush()
        other_service = Service(
            user_id=other_user.id,
            name="Private service",
            url="https://private.example.test",
        )
        db.add(other_service)
        db.commit()
        service_id = other_service.id

    response = client.get(f"/services/{service_id}")

    assert response.status_code == 404


def test_patch_updates_only_supplied_fields(client: TestClient) -> None:
    created = client.post("/services", json=create_payload()).json()

    response = client.patch(
        f"/services/{created['id']}",
        json={"description": "Updated description", "is_active": False},
    )

    assert response.status_code == 200
    result = response.json()
    assert result == {
        "id": created["id"],
        "name": "Example service",
        "url": "https://example.com/",
        "description": "Updated description",
        "is_active": False,
        "created_at": created["created_at"],
        "updated_at": result["updated_at"],
    }


def test_patch_nonexistent_service_returns_404(client: TestClient) -> None:
    response = client.patch("/services/999", json={"name": "Updated"})

    assert response.status_code == 404


def test_delete_existing_service(client: TestClient) -> None:
    created = client.post("/services", json=create_payload()).json()

    response = client.delete(f"/services/{created['id']}")

    assert response.status_code == 204
    assert client.get(f"/services/{created['id']}").status_code == 404


def test_delete_nonexistent_service_returns_404(client: TestClient) -> None:
    response = client.delete("/services/999")

    assert response.status_code == 404


def test_service_routes_require_valid_bearer_authentication(
    client: TestClient,
) -> None:
    with TestClient(client.app) as anonymous_client:
        missing_token = anonymous_client.get("/services")

    invalid_token = client.get(
        "/services",
        headers={"Authorization": "Bearer invalid-token"},
    )
    expired_token = jwt.encode(
        {
            "sub": "1",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )
    expired = client.get(
        "/services",
        headers={"Authorization": f"Bearer {expired_token}"},
    )

    for response in (missing_token, invalid_token, expired):
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.json() == {"detail": "Could not validate credentials"}


def test_authenticated_users_create_and_list_only_their_services(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    add_user_record(session_factory, 2)

    user_a_response = client.post(
        "/services",
        json=create_payload(name="User A service"),
    )
    assert user_a_response.status_code == 201
    user_a_service_id = user_a_response.json()["id"]

    user_b_headers = auth_headers(2)
    forged_owner_response = client.post(
        "/services",
        headers=user_b_headers,
        json=create_payload(name="Forged owner", user_id=1),
    )
    assert forged_owner_response.status_code == 422

    user_b_response = client.post(
        "/services",
        headers=user_b_headers,
        json=create_payload(name="User B service"),
    )
    assert user_b_response.status_code == 201
    user_b_service_id = user_b_response.json()["id"]

    with session_factory() as db:
        user_a_service = db.get(Service, user_a_service_id)
        user_b_service = db.get(Service, user_b_service_id)
        assert user_a_service is not None and user_a_service.user_id == 1
        assert user_b_service is not None and user_b_service.user_id == 2

    user_a_listing = client.get("/services")
    user_b_listing = client.get("/services", headers=user_b_headers)
    assert [service["id"] for service in user_a_listing.json()] == [user_a_service_id]
    assert [service["id"] for service in user_b_listing.json()] == [user_b_service_id]


def test_users_cannot_retrieve_update_or_delete_another_users_service(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    add_user_record(session_factory, 2)
    user_a_service = client.post(
        "/services",
        json=create_payload(name="Private to user A"),
    ).json()
    user_b_headers = auth_headers(2)
    service_id = user_a_service["id"]

    assert client.get(
        f"/services/{service_id}",
        headers=user_b_headers,
    ).status_code == 404
    assert client.patch(
        f"/services/{service_id}",
        headers=user_b_headers,
        json={"name": "Attempted update"},
    ).status_code == 404
    assert client.delete(
        f"/services/{service_id}",
        headers=user_b_headers,
    ).status_code == 404

    assert client.get(f"/services/{service_id}").status_code == 200
    assert client.patch(
        f"/services/{service_id}",
        json={"description": "Updated by user A"},
    ).status_code == 200
    assert client.delete(f"/services/{service_id}").status_code == 204

    with session_factory() as db:
        assert db.get(Service, service_id) is None


def test_service_checks_and_histories_are_scoped_to_authenticated_owner(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    add_user_record(session_factory, 2)
    service = client.post(
        "/services",
        json=create_payload(name="User A monitored service"),
    ).json()
    checked_at = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    check_id = add_service_check(session_factory, service["id"], checked_at)
    incident_id = add_incident_record(
        session_factory,
        service["id"],
        checked_at,
    )
    requested_urls = mock_manual_monitoring(monkeypatch, session_factory)
    user_b_headers = auth_headers(2)

    user_b_manual_check = client.post(
        f"/services/{service['id']}/checks",
        headers=user_b_headers,
    )
    user_b_checks = client.get(
        f"/services/{service['id']}/checks",
        headers=user_b_headers,
    )
    user_b_incidents = client.get(
        f"/services/{service['id']}/incidents",
        headers=user_b_headers,
    )
    assert user_b_manual_check.status_code == 404
    assert user_b_checks.status_code == user_b_incidents.status_code == 404
    assert requested_urls == []

    user_a_manual_check = client.post(f"/services/{service['id']}/checks")
    user_a_checks = client.get(f"/services/{service['id']}/checks")
    user_a_incidents = client.get(f"/services/{service['id']}/incidents")
    assert user_a_manual_check.status_code == 201
    assert len(requested_urls) == 1
    assert user_a_checks.status_code == user_a_incidents.status_code == 200
    assert check_id in [check["id"] for check in user_a_checks.json()]
    assert [incident["id"] for incident in user_a_incidents.json()] == [incident_id]
