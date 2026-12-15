"""Tests for incident lifecycle transitions using isolated SQLite."""

# Pytest injects fixtures by name; SQLAlchemy 2 sessionmaker is generic, although
# Astroid cannot infer its subscription. Descriptive test names replace docstrings.
# Explicit True/False comparisons assert the exact boolean values of incident states.
# pylint: disable=missing-function-docstring,redefined-outer-name,unsubscriptable-object,use-implicit-booleaness-not-comparison

from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.models import Incident, Service, ServiceCheck, User
from app.services.incident_service import update_incident_for_check


@pytest.fixture
def session_factory() -> Generator[sessionmaker[Session], None, None]:
    """Create an isolated in-memory database for incident lifecycle tests."""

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
                name="Incident test owner",
                email="incident-owner@example.test",
                password_hash="test-only-placeholder",
            )
        )
        db.commit()

    yield factory

    Base.metadata.drop_all(engine)
    engine.dispose()


def add_service(session_factory: sessionmaker[Session], name: str) -> int:
    """Persist a service and return its ID."""

    with session_factory() as db:
        service = Service(
            user_id=1,
            name=name,
            url="https://example.test/",
        )
        db.add(service)
        db.commit()
        return service.id


def add_check(
    db: Session,
    service_id: int,
    *,
    is_available: bool,
    checked_at: datetime,
    error_message: str | None = None,
) -> ServiceCheck:
    """Persist a check in the caller's transaction and return it."""

    check = ServiceCheck(
        service_id=service_id,
        is_available=is_available,
        status_code=200 if is_available else 503,
        response_time_ms=25,
        error_message=error_message,
        checked_at=checked_at,
    )
    db.add(check)
    db.flush()
    return check


def read_incidents(
    session_factory: sessionmaker[Session],
    service_id: int,
) -> list[Incident]:
    """Return one service's incidents ordered by ID."""

    with session_factory() as db:
        return list(
            db.scalars(
                select(Incident)
                .where(Incident.service_id == service_id)
                .order_by(Incident.id)
            ).all()
        )


def utc_value(value: datetime) -> datetime:
    """Normalize SQLite's naive datetime values for timestamp comparisons."""

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def test_first_unavailable_check_opens_incident_at_check_timestamp(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "First outage")
    checked_at = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)

    with session_factory() as db:
        check = add_check(
            db,
            service_id,
            is_available=False,
            checked_at=checked_at,
            error_message="Private URL and raw request detail",
        )
        update_incident_for_check(db, check)
        db.commit()

    [incident] = read_incidents(session_factory, service_id)
    assert incident.status == "open"
    assert utc_value(incident.opened_at) == checked_at
    assert incident.title == "Service unavailable"
    assert incident.description == "Opened after an unavailable service check."
    assert "Private URL" not in incident.description
    assert "raw request detail" not in incident.description


def test_subsequent_unavailable_check_preserves_open_incident(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "Repeated outage")
    first_checked_at = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    second_checked_at = first_checked_at + timedelta(minutes=5)

    with session_factory() as db:
        first_check = add_check(
            db,
            service_id,
            is_available=False,
            checked_at=first_checked_at,
        )
        update_incident_for_check(db, first_check)
        db.flush()
        incident = db.scalar(
            select(Incident).where(
                Incident.service_id == service_id,
                Incident.status == "open",
            )
        )
        assert incident is not None
        original_values = (incident.opened_at, incident.title, incident.description)
        db.commit()

        second_check = add_check(
            db,
            service_id,
            is_available=False,
            checked_at=second_checked_at,
        )
        update_incident_for_check(db, second_check)
        db.commit()

    [incident] = read_incidents(session_factory, service_id)
    assert len(read_incidents(session_factory, service_id)) == 1
    assert (incident.opened_at, incident.title, incident.description) == original_values
    assert incident.status == "open"
    assert incident.resolved_at is None


def test_successful_check_resolves_open_incident_at_check_timestamp(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "Recovered service")
    opened_at = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    recovered_at = opened_at + timedelta(minutes=7)

    with session_factory() as db:
        unavailable_check = add_check(
            db,
            service_id,
            is_available=False,
            checked_at=opened_at,
        )
        update_incident_for_check(db, unavailable_check)
        db.commit()

        successful_check = add_check(
            db,
            service_id,
            is_available=True,
            checked_at=recovered_at,
        )
        update_incident_for_check(db, successful_check)
        db.commit()

    [incident] = read_incidents(session_factory, service_id)
    assert incident.status == "resolved"
    assert utc_value(incident.opened_at) == opened_at
    assert utc_value(incident.resolved_at) == recovered_at


def test_successful_check_without_open_incident_creates_nothing(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "No outage")

    with session_factory() as db:
        check = add_check(
            db,
            service_id,
            is_available=True,
            checked_at=datetime(2026, 12, 1, 10, tzinfo=timezone.utc),
        )
        update_incident_for_check(db, check)
        db.commit()

    assert read_incidents(session_factory, service_id) == []


def test_outage_after_recovery_opens_new_incident_and_preserves_resolved_one(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "Outage after recovery")
    first_opened_at = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    recovered_at = first_opened_at + timedelta(minutes=5)
    second_opened_at = recovered_at + timedelta(minutes=8)

    with session_factory() as db:
        first_outage = add_check(
            db,
            service_id,
            is_available=False,
            checked_at=first_opened_at,
        )
        update_incident_for_check(db, first_outage)
        db.commit()

        recovery = add_check(
            db,
            service_id,
            is_available=True,
            checked_at=recovered_at,
        )
        update_incident_for_check(db, recovery)
        db.commit()

        first_incident = db.scalar(
            select(Incident).where(Incident.service_id == service_id)
        )
        assert first_incident is not None
        resolved_snapshot = (
            first_incident.id,
            first_incident.status,
            first_incident.opened_at,
            first_incident.resolved_at,
            first_incident.title,
            first_incident.description,
        )

        second_outage = add_check(
            db,
            service_id,
            is_available=False,
            checked_at=second_opened_at,
        )
        update_incident_for_check(db, second_outage)
        db.commit()

        current_incidents = list(
            db.scalars(
                select(Incident)
                .where(Incident.service_id == service_id)
                .order_by(Incident.id)
            ).all()
        )

    assert len(current_incidents) == 2
    previous, current = current_incidents
    assert (
        previous.id,
        previous.status,
        previous.opened_at,
        previous.resolved_at,
        previous.title,
        previous.description,
    ) == resolved_snapshot
    assert previous.status == "resolved"
    assert current.status == "open"
    assert utc_value(current.opened_at) == second_opened_at


def test_multiple_outage_and_recovery_cycles_create_separate_incidents(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "Repeated recovery cycles")
    first_outage_at = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    first_recovery_at = first_outage_at + timedelta(minutes=3)
    second_outage_at = first_recovery_at + timedelta(minutes=4)
    second_recovery_at = second_outage_at + timedelta(minutes=6)

    with session_factory() as db:
        for is_available, checked_at in (
            (False, first_outage_at),
            (True, first_recovery_at),
            (False, second_outage_at),
            (True, second_recovery_at),
        ):
            check = add_check(
                db,
                service_id,
                is_available=is_available,
                checked_at=checked_at,
            )
            update_incident_for_check(db, check)
            db.commit()

    incidents = read_incidents(session_factory, service_id)
    assert len(incidents) == 2
    assert [incident.status for incident in incidents] == ["resolved", "resolved"]
    assert [utc_value(incident.opened_at) for incident in incidents] == [
        first_outage_at,
        second_outage_at,
    ]
    assert [utc_value(incident.resolved_at) for incident in incidents] == [
        first_recovery_at,
        second_recovery_at,
    ]


def test_lifecycle_changes_roll_back_with_callers_transaction(
    session_factory: sessionmaker[Session],
) -> None:
    service_id = add_service(session_factory, "Caller-owned transaction")

    with session_factory() as db:
        check = add_check(
            db,
            service_id,
            is_available=False,
            checked_at=datetime(2026, 12, 1, 10, tzinfo=timezone.utc),
        )
        update_incident_for_check(db, check)
        db.rollback()

    with session_factory() as db:
        assert db.scalars(select(ServiceCheck)).all() == []
        assert db.scalars(select(Incident)).all() == []
