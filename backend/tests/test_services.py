"""Tests for the service CRUD API using an isolated in-memory database."""

import os
from collections.abc import Generator
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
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
    from app.models import Service, User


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
