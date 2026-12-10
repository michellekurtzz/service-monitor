"""Tests for the service CRUD API using an isolated in-memory database."""

import os
import socket
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import patch

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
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
    from app.api.routes.services import get_development_owner_id
    from app.database.base import Base
    from app.database.session import get_db
    from app.models import Service, ServiceCheck, User
    from app.services import monitoring_service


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
) -> Generator[TestClient, None, None]:
    """Override database and owner dependencies with isolated test values."""

    api_test_app.dependency_overrides.clear()

    def override_get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api_test_app.dependency_overrides[get_db] = override_get_db
    api_test_app.dependency_overrides[get_development_owner_id] = lambda: 1
    with TestClient(api_test_app) as test_client:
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
        hostname: str,
        port: int | str | None,
        *,
        type: int,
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
    assert requested_urls == [created["url"]]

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
    assert requested_urls == [created["url"]]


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
    mock_manual_monitoring(monkeypatch, session_factory)
    created = client.post("/services", json=create_payload()).json()

    class FailCommitSession(Session):
        def commit(self) -> None:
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


def test_create_service_persists_service_for_development_owner(client: TestClient) -> None:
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
            "https://legacy-user-marker:legacy-password-marker@example.test:8443/health?region=west#status",
            "https://example.test:8443/health?region=west#status",
            "legacy-user-marker",
            "legacy-password-marker",
        ),
        (
            "https://ipv6-user-marker:ipv6-password-marker@[2001:db8::5]:9443/health?region=west#status",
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
