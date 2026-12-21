"""Tests for automatic and manual monitoring with mocked HTTP and isolated SQLite."""

# Pytest injects fixtures by name; SQLAlchemy 2 sessionmaker is generic, although
# Astroid cannot infer its subscription. Test names and helper classes are descriptive.
# Explicit True/False comparisons assert the exact boolean values returned by the checks.
# pylint: disable=missing-function-docstring,missing-class-docstring,redefined-outer-name,unsubscriptable-object,use-implicit-booleaness-not-comparison

import logging
import os
import socket
from collections.abc import Callable, Generator
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import httpx2
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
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
    from app.database.base import Base
    from app.models import Incident, Service, ServiceCheck, User
    from app.services import monitoring_service
    from app.services.monitoring_service import (
        run_monitoring_sweep,
        run_single_service_check,
    )


@pytest.fixture(autouse=True)
def use_synthetic_public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve test hostnames to a synthetic public address without networking."""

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

    monkeypatch.setattr(monitoring_service.socket, "getaddrinfo", resolve_public_address)


@pytest.fixture
def session_factory() -> Generator[sessionmaker[Session], None, None]:
    """Create a fresh in-memory database and a local user for service rows."""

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
                email="monitor-owner@example.test",
                password_hash="test-only-placeholder",
            )
        )
        db.commit()

    yield factory

    Base.metadata.drop_all(engine)
    engine.dispose()


def add_service(
    session_factory: sessionmaker[Session],
    name: str,
    url: str = "https://example.test/",
    *,
    is_active: bool = True,
) -> int:
    """Insert a service in the isolated test database and return its ID."""

    with session_factory() as db:
        service = Service(
            user_id=1,
            name=name,
            url=url,
            is_active=is_active,
        )
        db.add(service)
        db.commit()
        return service.id


def read_checks(session_factory: sessionmaker[Session]) -> list[ServiceCheck]:
    """Return saved checks ordered by service ID for test assertions."""

    with session_factory() as db:
        return list(
            db.scalars(select(ServiceCheck).order_by(ServiceCheck.service_id)).all()
        )


def read_incidents(session_factory: sessionmaker[Session]) -> list[Incident]:
    """Return persisted incidents ordered by ID for lifecycle assertions."""

    with session_factory() as db:
        return list(db.scalars(select(Incident).order_by(Incident.id)).all())


def test_partial_unique_index_rejects_second_open_incident_for_service(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "One open incident")

    with session_factory() as db:
        db.add(Incident(service_id=service_id, title="First outage", status="open"))
        db.commit()

        db.add(Incident(service_id=service_id, title="Second outage", status="open"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        incidents = db.scalars(
            select(Incident).where(Incident.service_id == service_id)
        ).all()

    assert len(incidents) == 1
    assert incidents[0].status == "open"


def test_partial_unique_index_allows_resolved_history_and_a_new_open_incident(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "Incident recovery")
    first_opened_at = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    first_resolved_at = first_opened_at + timedelta(minutes=5)
    second_opened_at = first_resolved_at + timedelta(minutes=10)
    second_resolved_at = second_opened_at + timedelta(minutes=5)
    third_opened_at = second_resolved_at + timedelta(minutes=10)

    with session_factory() as db:
        first_incident = Incident(
            service_id=service_id,
            title="First outage",
            status="open",
            opened_at=first_opened_at,
        )
        db.add(first_incident)
        db.commit()

        first_incident.status = "resolved"
        first_incident.resolved_at = first_resolved_at
        db.commit()

        db.add_all(
            [
                Incident(
                    service_id=service_id,
                    title="Second resolved outage",
                    status="resolved",
                    opened_at=second_opened_at,
                    resolved_at=second_resolved_at,
                ),
                Incident(
                    service_id=service_id,
                    title="Later outage",
                    status="open",
                    opened_at=third_opened_at,
                ),
            ]
        )
        db.commit()

        incidents = db.scalars(
            select(Incident).where(Incident.service_id == service_id)
        ).all()

    assert [incident.status for incident in incidents].count("resolved") == 2
    assert [incident.status for incident in incidents].count("open") == 1


def test_partial_unique_index_allows_open_incidents_for_different_services(
    session_factory: sessionmaker[Session],
) -> None:
    first_service_id = add_service(session_factory, "First open service")
    second_service_id = add_service(session_factory, "Second open service")

    with session_factory() as db:
        db.add_all(
            [
                Incident(
                    service_id=first_service_id,
                    title="First service outage",
                    status="open",
                ),
                Incident(
                    service_id=second_service_id,
                    title="Second service outage",
                    status="open",
                ),
            ]
        )
        db.commit()

        incidents = db.scalars(
            select(Incident).where(Incident.status == "open")
        ).all()

    assert {incident.service_id for incident in incidents} == {
        first_service_id,
        second_service_id,
    }


def transport_for(
    handler: Callable[[httpx2.Request], httpx2.Response],
) -> httpx2.MockTransport:
    """Create the installed httpx2 package's mocked transport."""

    return httpx2.MockTransport(handler)


def test_persistence_locks_service_row_with_for_update() -> None:
    db = Mock(spec=Session)

    monitoring_service._lock_service_row(db, 42)  # pylint: disable=protected-access

    statement = db.execute.call_args.args[0]
    compiled_sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "FROM services" in compiled_sql
    assert "services.id =" in compiled_sql
    assert "FOR UPDATE" in compiled_sql


def test_monitoring_sweep_updates_incident_lifecycle(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "Automatic incident lifecycle")

    def run_check(status_code: int) -> None:
        result = run_monitoring_sweep(
            session_factory,
            transport=transport_for(
                lambda request: httpx2.Response(status_code, request=request),
            ),
        )
        assert result.persisted == 1
        assert result.persistence_failures == 0

    run_check(503)
    [first_incident] = read_incidents(session_factory)
    assert first_incident.service_id == service_id
    assert first_incident.status == "open"
    first_opened_at = first_incident.opened_at

    run_check(502)
    [still_open] = read_incidents(session_factory)
    assert still_open.id == first_incident.id
    assert still_open.status == "open"
    assert still_open.opened_at == first_opened_at

    run_check(200)
    [resolved] = read_incidents(session_factory)
    assert resolved.id == first_incident.id
    assert resolved.status == "resolved"
    assert resolved.resolved_at is not None

    first_resolved_at = resolved.resolved_at
    run_check(503)
    incidents = read_incidents(session_factory)
    assert len(incidents) == 2
    assert incidents[0].id == first_incident.id
    assert incidents[0].status == "resolved"
    assert incidents[0].resolved_at == first_resolved_at
    assert incidents[1].service_id == service_id
    assert incidents[1].status == "open"
    assert len(read_checks(session_factory)) == 4


def test_incident_creation_failure_rolls_back_check_and_sweep_continues(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    first_service_id = add_service(session_factory, "Incident failure")
    second_service_id = add_service(session_factory, "Following service")
    update_incident = monitoring_service.update_incident_for_check

    def fail_after_first_incident_is_added(db: Session, check: ServiceCheck) -> None:
        update_incident(db, check)
        if check.service_id == first_service_id:
            raise SQLAlchemyError("private incident persistence detail")

    monkeypatch.setattr(
        monitoring_service,
        "update_incident_for_check",
        fail_after_first_incident_is_added,
    )

    with caplog.at_level(logging.ERROR, logger="app.services.monitoring_service"):
        result = run_monitoring_sweep(
            session_factory,
            transport=transport_for(
                lambda request: httpx2.Response(503, request=request),
            ),
        )

    assert result.attempted == 2
    assert result.persisted == 1
    assert result.persistence_failures == 1
    assert [check.service_id for check in read_checks(session_factory)] == [
        second_service_id
    ]
    incidents = read_incidents(session_factory)
    assert [incident.service_id for incident in incidents] == [second_service_id]
    assert f"service_id={first_service_id}" in caplog.text
    assert "exception_type=SQLAlchemyError" in caplog.text
    assert "private incident persistence detail" not in caplog.text


def test_incident_resolution_failure_rolls_back_check_and_incident_update(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service_id = add_service(session_factory, "Incident recovery failure")
    run_monitoring_sweep(
        session_factory,
        transport=transport_for(
            lambda request: httpx2.Response(503, request=request),
        ),
    )
    [open_incident] = read_incidents(session_factory)
    update_incident = monitoring_service.update_incident_for_check

    def fail_after_resolution(db: Session, check: ServiceCheck) -> None:
        update_incident(db, check)
        if check.is_available:
            raise SQLAlchemyError("private incident resolution detail")

    monkeypatch.setattr(monitoring_service, "update_incident_for_check", fail_after_resolution)

    result = run_monitoring_sweep(
        session_factory,
        transport=transport_for(
            lambda request: httpx2.Response(200, request=request),
        ),
    )

    assert result.persisted == 0
    assert result.persistence_failures == 1
    assert len(read_checks(session_factory)) == 1
    [unchanged_incident] = read_incidents(session_factory)
    assert unchanged_incident.id == open_incident.id
    assert unchanged_incident.service_id == service_id
    assert unchanged_incident.status == "open"
    assert unchanged_incident.resolved_at is None


def test_successful_response_is_persisted(
    session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    service_id = add_service(session_factory, "Available")

    with caplog.at_level(logging.INFO, logger="app.services.monitoring_service"):
        result = run_monitoring_sweep(
            session_factory,
            timeout_seconds=2.5,
            transport=transport_for(
                lambda request: httpx2.Response(200, request=request),
            ),
        )

    [check] = read_checks(session_factory)
    assert result.attempted == result.persisted == result.available == 1
    assert (
        "attempted=1 successful=1 failed=0 persisted=1 "
        "persistence_failures=0 duration_ms="
    ) in caplog.text
    assert check.service_id == service_id
    assert check.is_available is True
    assert check.status_code == 200
    assert check.response_time_ms is not None and check.response_time_ms >= 0
    assert check.error_message is None


def test_single_service_check_returns_persisted_record_with_generated_fields(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "Manual available")
    expiring_factory = sessionmaker(
        bind=session_factory.kw["bind"],
        autoflush=False,
        expire_on_commit=True,
    )

    check = run_single_service_check(
        service_id,
        "https://example.test/",
        expiring_factory,
        transport=transport_for(
            lambda request: httpx2.Response(200, request=request),
        ),
    )

    [persisted_check] = read_checks(session_factory)
    assert check.id == persisted_check.id
    assert check.checked_at is not None
    assert check.service_id == service_id
    assert check.is_available is True
    assert check.status_code == 200
    assert check.error_message is None


@pytest.mark.parametrize(
    ("status_code", "expected_available"),
    [(200, True), (500, False)],
)
def test_single_service_check_persists_destination_status(
    session_factory: sessionmaker[Session],
    status_code: int,
    expected_available: bool,
) -> None:
    service_id = add_service(session_factory, f"Manual status {status_code}")

    check = run_single_service_check(
        service_id,
        "https://example.test/",
        session_factory,
        transport=transport_for(
            lambda request: httpx2.Response(status_code, request=request),
        ),
    )

    assert check.status_code == status_code
    assert check.is_available is expected_available
    assert check.error_message == (
        None if expected_available else f"HTTP status {status_code}"
    )


@pytest.mark.parametrize(
    ("failure", "expected_message"),
    [("timeout", "Request timed out"), ("connection", "Connection failed")],
)
def test_single_service_check_persists_request_failures(
    session_factory: sessionmaker[Session],
    failure: str,
    expected_message: str,
) -> None:
    service_id = add_service(session_factory, f"Manual {failure}")

    def fail_request(request: httpx2.Request) -> httpx2.Response:
        if failure == "timeout":
            raise httpx2.ReadTimeout("private request detail", request=request)
        raise httpx2.ConnectError("private request detail", request=request)

    check = run_single_service_check(
        service_id,
        "https://example.test/",
        session_factory,
        transport=transport_for(fail_request),
    )

    assert check.is_available is False
    assert check.status_code is None
    assert check.error_message == expected_message
    assert "private request detail" not in check.error_message


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8080/health",
        "https://manual-user-marker:manual-password-marker@example.test/health",
    ],
)
def test_single_service_check_rejects_unsafe_destination_before_request(
    session_factory: sessionmaker[Session],
    url: str,
) -> None:
    service_id = add_service(session_factory, "Manual rejected URL", url)
    requested_urls: list[str] = []

    check = run_single_service_check(
        service_id,
        url,
        session_factory,
        transport=transport_for(
            lambda request: (
                requested_urls.append(str(request.url))
                or httpx2.Response(200, request=request)
            ),
        ),
    )

    assert requested_urls == []
    assert check.is_available is False
    assert check.status_code is None
    assert check.error_message == "Monitoring destination is not public"
    assert "manual-user-marker" not in check.error_message
    assert "manual-password-marker" not in check.error_message


def test_single_service_check_propagates_persistence_failure(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "Manual persistence failure")

    class FailCommitSession(Session):
        def commit(self) -> None:
            raise SQLAlchemyError("private database detail")

    failing_factory = sessionmaker(
        bind=session_factory.kw["bind"],
        class_=FailCommitSession,
        autoflush=False,
        expire_on_commit=False,
    )

    with pytest.raises(SQLAlchemyError, match="private database detail"):
        run_single_service_check(
            service_id,
            "https://example.test/",
            failing_factory,
            transport=transport_for(
                lambda request: httpx2.Response(200, request=request),
            ),
        )


def test_configured_timeout_is_applied_to_the_http_request(
    session_factory: sessionmaker[Session],
) -> None:
    add_service(session_factory, "Timeout configuration")
    received_timeouts: list[dict[str, float]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        received_timeouts.append(request.extensions["timeout"])
        return httpx2.Response(200, request=request)

    run_monitoring_sweep(
        session_factory,
        timeout_seconds=1.75,
        transport=transport_for(handler),
    )

    assert received_timeouts == [
        {"connect": 1.75, "read": 1.75, "write": 1.75, "pool": 1.75}
    ]


def test_http_error_response_is_persisted_as_unavailable(
    session_factory: sessionmaker[Session],
) -> None:
    add_service(session_factory, "Unavailable")

    result = run_monitoring_sweep(
        session_factory,
        transport=transport_for(
            lambda request: httpx2.Response(503, request=request),
        ),
    )

    [check] = read_checks(session_factory)
    assert result.unavailable == 1
    assert check.is_available is False
    assert check.status_code == 503
    assert check.response_time_ms is not None
    assert check.error_message == "HTTP status 503"


@pytest.mark.parametrize(
    ("status_code", "expected_available"),
    [(200, True), (399, True), (400, False)],
)
def test_http_status_boundaries_use_existing_availability_classification(
    session_factory: sessionmaker[Session],
    status_code: int,
    expected_available: bool,
) -> None:
    add_service(session_factory, f"Status {status_code}")

    result = run_monitoring_sweep(
        session_factory,
        transport=transport_for(
            lambda request: httpx2.Response(status_code, request=request),
        ),
    )

    [check] = read_checks(session_factory)
    assert result.attempted == result.persisted == 1
    assert result.available == int(expected_available)
    assert result.unavailable == int(not expected_available)
    assert check.status_code == status_code
    assert check.is_available is expected_available
    assert check.error_message == (
        None if expected_available else f"HTTP status {status_code}"
    )


def test_timeout_is_persisted_without_status_code(
    session_factory: sessionmaker[Session],
) -> None:
    add_service(session_factory, "Timeout")

    def timeout_handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("private transport detail", request=request)

    result = run_monitoring_sweep(session_factory, transport=transport_for(timeout_handler))

    [check] = read_checks(session_factory)
    assert result.unavailable == 1
    assert check.is_available is False
    assert check.status_code is None
    assert check.response_time_ms is not None
    assert check.error_message == "Request timed out"


def test_connection_error_is_persisted_without_status_code(
    session_factory: sessionmaker[Session],
) -> None:
    add_service(session_factory, "Connection error")

    def connection_error_handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("private transport detail", request=request)

    result = run_monitoring_sweep(
        session_factory,
        transport=transport_for(connection_error_handler),
    )

    [check] = read_checks(session_factory)
    assert result.unavailable == 1
    assert check.is_available is False
    assert check.status_code is None
    assert check.response_time_ms is not None
    assert check.error_message == "Connection failed"


def test_unexpected_request_exception_does_not_stop_later_services(
    session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    first_id = add_service(session_factory, "Unexpected request")
    second_id = add_service(session_factory, "Following request")

    first_request = True

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal first_request
        if first_request:
            first_request = False
            raise RuntimeError("private request detail")
        return httpx2.Response(200, request=request)

    with caplog.at_level(logging.WARNING, logger="app.services.monitoring_service"):
        result = run_monitoring_sweep(
            session_factory,
            transport=transport_for(handler),
        )

    first_check, second_check = read_checks(session_factory)
    assert result.attempted == result.persisted == 2
    assert result.unavailable == 1
    assert result.available == 1
    assert [first_check.service_id, second_check.service_id] == [first_id, second_id]
    assert first_check.is_available is False
    assert first_check.status_code is None
    assert first_check.error_message == "Unexpected request failure"
    assert "private request detail" not in first_check.error_message
    assert f"service_id={first_id}" in caplog.text
    assert "exception_type=RuntimeError" in caplog.text
    assert "private request detail" not in caplog.text
    assert "https://example.test/" not in caplog.text
    assert second_check.is_available is True


def test_unexpected_response_processing_exception_is_safe_and_isolated(
    session_factory: sessionmaker[Session],
) -> None:
    first_id = add_service(session_factory, "Unexpected response")
    second_id = add_service(session_factory, "Following response")

    class BadResponse(httpx2.Response):
        @property
        def status_code(self) -> int:
            raise RuntimeError("private response detail")

        @status_code.setter
        def status_code(self, value: int) -> None:
            self._stored_status_code = value

    first_request = True

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal first_request
        if first_request:
            first_request = False
            return BadResponse(200, request=request)
        return httpx2.Response(200, request=request)

    result = run_monitoring_sweep(
        session_factory,
        transport=transport_for(handler),
    )

    first_check, second_check = read_checks(session_factory)
    assert result.attempted == result.persisted == 2
    assert result.unavailable == 1
    assert result.available == 1
    assert [first_check.service_id, second_check.service_id] == [first_id, second_id]
    assert first_check.is_available is False
    assert first_check.status_code is None
    assert first_check.error_message == "Unexpected request failure"
    assert "private response detail" not in first_check.error_message
    assert second_check.is_available is True


def test_inactive_services_are_not_requested_or_checked(
    session_factory: sessionmaker[Session],
) -> None:
    active_id = add_service(session_factory, "Active")
    add_service(session_factory, "Inactive", is_active=False)
    requested_urls: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requested_urls.append(str(request.url))
        return httpx2.Response(200, request=request)

    result = run_monitoring_sweep(
        session_factory,
        transport=transport_for(handler),
    )

    [check] = read_checks(session_factory)
    assert result.attempted == 1
    assert requested_urls == ["https://8.8.8.8/"]
    assert check.service_id == active_id


def test_empty_active_service_list_skips_requests_and_persistence(
    session_factory: sessionmaker[Session],
) -> None:
    requested_urls: list[str] = []

    class TrackingSession(Session):
        def __init__(self) -> None:
            super().__init__(
                bind=session_factory.kw["bind"],
                autoflush=False,
                expire_on_commit=False,
            )
            self.close_calls = 0

        def close(self) -> None:
            self.close_calls += 1
            super().close()

    sessions: list[TrackingSession] = []

    def tracking_factory() -> Session:
        session = TrackingSession()
        sessions.append(session)
        return session

    result = run_monitoring_sweep(
        tracking_factory,
        transport=transport_for(
            lambda request: (
                requested_urls.append(str(request.url))
                or httpx2.Response(200, request=request)
            ),
        ),
    )

    assert result.attempted == 0
    assert result.persisted == 0
    assert result.available == 0
    assert result.unavailable == 0
    assert result.persistence_failures == 0
    assert requested_urls == []
    assert len(sessions) == 1
    assert sessions[0].close_calls == 1
    assert read_checks(session_factory) == []


def test_non_public_destination_is_rejected_before_http_request(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(
        session_factory,
        "Loopback",
        "http://127.0.0.1:8080/health",
    )
    requested_urls: list[str] = []

    result = run_monitoring_sweep(
        session_factory,
        transport=transport_for(
            lambda request: (
                requested_urls.append(str(request.url))
                or httpx2.Response(200, request=request)
            ),
        ),
    )

    [check] = read_checks(session_factory)
    assert result.attempted == result.persisted == 1
    assert result.unavailable == 1
    assert requested_urls == []
    assert check.service_id == service_id
    assert check.is_available is False
    assert check.status_code is None
    assert check.error_message == "Monitoring destination is not public"


def test_legacy_url_credentials_are_rejected_without_request_or_leaking_values(
    session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    service_id = add_service(
        session_factory,
        "Legacy credentials",
        "https://legacy-user-marker:legacy-password-marker@example.test/health",
    )
    requested_urls: list[str] = []

    with caplog.at_level(logging.WARNING, logger="app.services.monitoring_service"):
        result = run_monitoring_sweep(
            session_factory,
            transport=transport_for(
                lambda request: (
                    requested_urls.append(str(request.url))
                    or httpx2.Response(200, request=request)
                ),
            ),
        )

    [check] = read_checks(session_factory)
    assert result.attempted == result.persisted == 1
    assert result.available == 0
    assert result.unavailable == 1
    assert requested_urls == []
    assert check.service_id == service_id
    assert check.is_available is False
    assert check.status_code is None
    assert check.error_message == "Monitoring destination is not public"
    assert "legacy-user-marker" not in check.error_message
    assert "legacy-password-marker" not in check.error_message
    assert "legacy-user-marker" not in caplog.text
    assert "legacy-password-marker" not in caplog.text


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "::1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "fe80::1",
        "0.0.0.0",
        "ff02::1",
        "240.0.0.1",
        "192.0.2.1",
        "fe80::1%25eth0",
    ],
)
def test_non_global_ip_addresses_are_rejected(address: str) -> None:
    url_host = f"[{address}]" if ":" in address else address
    assert monitoring_service._validated_destination_addresses(  # pylint: disable=protected-access
        f"http://{url_host}/"
    ) is None


@pytest.mark.parametrize(
    "url",
    [
        "http://8.8.8.8/health",
        "https://[2606:4700:4700::1111]/health",
        "http://public.example.test/health",
        "https://public.example.test/health",
    ],
)
def test_public_ip_and_http_urls_return_validated_addresses(url: str) -> None:
    # The test targets the SSRF validation boundary directly.
    addresses = monitoring_service._validated_destination_addresses(  # pylint: disable=protected-access
        url
    )
    assert addresses is not None
    assert len(addresses) == 1
    assert addresses[0].is_global


def test_hostname_is_rejected_if_dns_returns_any_non_global_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def resolve_mixed_addresses(
        _hostname: str,
        _port: int | str | None,
        *,
        type: int,  # pylint: disable=redefined-builtin
    ) -> list[tuple[int, int, int, str, tuple[str, int | str]]]:
        return [
            (socket.AF_INET, type, socket.IPPROTO_TCP, "", ("8.8.8.8", 443)),
            (socket.AF_INET, type, socket.IPPROTO_TCP, "", ("10.0.0.8", 443)),
        ]

    monkeypatch.setattr(monitoring_service.socket, "getaddrinfo", resolve_mixed_addresses)

    assert monitoring_service._validated_destination_addresses(  # pylint: disable=protected-access
        "https://mixed.example.test/"
    ) is None


def test_sweep_rejects_hostname_with_mixed_public_and_private_dns_results(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service_id = add_service(session_factory, "Mixed DNS", "https://mixed.example.test/")
    requested_urls: list[str] = []

    def resolve_mixed_addresses(
        _hostname: str,
        _port: int | str | None,
        *,
        type: int,  # pylint: disable=redefined-builtin
    ) -> list[tuple[int, int, int, str, tuple[str, int | str]]]:
        return [
            (socket.AF_INET, type, socket.IPPROTO_TCP, "", ("8.8.8.8", 443)),
            (socket.AF_INET, type, socket.IPPROTO_TCP, "", ("10.0.0.8", 443)),
        ]

    monkeypatch.setattr(monitoring_service.socket, "getaddrinfo", resolve_mixed_addresses)

    result = run_monitoring_sweep(
        session_factory,
        transport=transport_for(
            lambda request: (
                requested_urls.append(str(request.url))
                or httpx2.Response(200, request=request)
            ),
        ),
    )

    [check] = read_checks(session_factory)
    assert result.attempted == result.persisted == 1
    assert result.available == 0
    assert result.unavailable == 1
    assert requested_urls == []
    assert check.service_id == service_id
    assert check.is_available is False
    assert check.error_message == "Monitoring destination is not public"


@pytest.mark.parametrize("failure", ["empty", "dns_error"])
def test_hostname_is_rejected_when_dns_fails_or_returns_no_addresses(
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    # Retain type to match the socket.getaddrinfo signature used by this monkeypatch.
    def resolve_no_addresses(
        _hostname: str,
        _port: int | str | None,
        *,
        type: int,  # pylint: disable=redefined-builtin,unused-argument
    ) -> list[tuple[int, int, int, str, tuple[str, int | str]]]:
        if failure == "dns_error":
            raise socket.gaierror("synthetic resolver failure")
        return []

    monkeypatch.setattr(monitoring_service.socket, "getaddrinfo", resolve_no_addresses)

    assert monitoring_service._validated_destination_addresses(  # pylint: disable=protected-access
        "https://empty.example.test/"
    ) is None


def test_redirect_is_not_followed_and_3xx_is_available(
    session_factory: sessionmaker[Session],
) -> None:
    add_service(session_factory, "Redirect")
    requested_urls: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requested_urls.append(str(request.url))
        return httpx2.Response(
            302,
            headers={"Location": "https://destination.example/"},
            request=request,
        )

    result = run_monitoring_sweep(
        session_factory,
        transport=transport_for(handler),
    )

    [check] = read_checks(session_factory)
    assert requested_urls == ["https://8.8.8.8/"]
    assert result.available == 1
    assert check.status_code == 302
    assert check.is_available is True
    assert check.error_message is None


def test_failed_persistence_rolls_back_and_sweep_continues(
    session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    first_id = add_service(session_factory, "First")
    second_id = add_service(session_factory, "Second")
    should_fail = True

    class FailOneCommitSession(Session):
        def commit(self) -> None:
            nonlocal should_fail
            if should_fail and any(
                isinstance(item, ServiceCheck) and item.service_id == first_id
                for item in self.identity_map.values()
            ):
                should_fail = False
                raise SQLAlchemyError("private database detail")
            super().commit()

    failing_factory = sessionmaker(
        bind=session_factory.kw["bind"],
        class_=FailOneCommitSession,
        autoflush=False,
        expire_on_commit=False,
    )
    with caplog.at_level(logging.ERROR, logger="app.services.monitoring_service"):
        result = run_monitoring_sweep(
            failing_factory,
            transport=transport_for(
                lambda request: httpx2.Response(200, request=request),
            ),
        )

    checks = read_checks(session_factory)
    assert result.attempted == 2
    assert result.persisted == 1
    assert result.persistence_failures == 1
    assert [check.service_id for check in checks] == [second_id]
    assert f"service_id={first_id}" in caplog.text
    assert "exception_type=SQLAlchemyError" in caplog.text
    assert "private database detail" not in caplog.text


def test_active_service_query_failure_rolls_back_closes_and_propagates(
    session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    rollback_calls = 0
    close_calls = 0

    class FailQuerySession(Session):
        def execute(self, *args: object, **kwargs: object) -> object:
            raise SQLAlchemyError("private query detail")

        def rollback(self) -> None:
            nonlocal rollback_calls
            rollback_calls += 1
            super().rollback()

        def close(self) -> None:
            nonlocal close_calls
            close_calls += 1
            super().close()

    failing_factory = sessionmaker(
        bind=session_factory.kw["bind"],
        class_=FailQuerySession,
        autoflush=False,
        expire_on_commit=False,
    )

    with caplog.at_level(logging.ERROR, logger="app.services.monitoring_service"):
        with pytest.raises(SQLAlchemyError, match="private query detail"):
            run_monitoring_sweep(failing_factory)

    assert rollback_calls == 1
    assert close_calls == 1
    assert "exception_type=SQLAlchemyError" in caplog.text
    assert "private query detail" not in caplog.text


def test_unexpected_persistence_exception_rolls_back_and_continues(
    session_factory: sessionmaker[Session],
) -> None:
    first_id = add_service(session_factory, "First unexpected persistence")
    second_id = add_service(session_factory, "Second unexpected persistence")
    should_fail = True
    rollback_calls = 0
    close_calls = 0

    class FailOneUnexpectedCommitSession(Session):
        def commit(self) -> None:
            nonlocal should_fail
            if should_fail and any(
                isinstance(item, ServiceCheck) and item.service_id == first_id
                for item in self.identity_map.values()
            ):
                should_fail = False
                raise RuntimeError("private persistence detail")
            super().commit()

        def rollback(self) -> None:
            nonlocal rollback_calls
            rollback_calls += 1
            super().rollback()

        def close(self) -> None:
            nonlocal close_calls
            close_calls += 1
            super().close()

    failing_factory = sessionmaker(
        bind=session_factory.kw["bind"],
        class_=FailOneUnexpectedCommitSession,
        autoflush=False,
        expire_on_commit=False,
    )
    result = run_monitoring_sweep(
        failing_factory,
        transport=transport_for(
            lambda request: httpx2.Response(200, request=request),
        ),
    )

    checks = read_checks(session_factory)
    assert result.attempted == 2
    assert result.persisted == 1
    assert result.persistence_failures == 1
    assert rollback_calls == 1
    assert close_calls == 3
    assert [check.service_id for check in checks] == [second_id]
