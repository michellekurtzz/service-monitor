"""Tests for the partial unique incident index migration on isolated SQLite."""

# Pytest injects the migration connection fixture by name; test names are descriptive.
# pylint: disable=missing-function-docstring,redefined-outer-name

from collections.abc import Callable, Generator
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError


MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "a32f9c7d1e84_add_unique_open_incident_per_service.py"
)
MIGRATION_SPEC = spec_from_file_location("incident_index_migration", MIGRATION_PATH)
if MIGRATION_SPEC is None or MIGRATION_SPEC.loader is None:
    raise RuntimeError(f"Unable to load migration at {MIGRATION_PATH}")

migration = module_from_spec(MIGRATION_SPEC)
MIGRATION_SPEC.loader.exec_module(migration)


@pytest.fixture
def pre_migration_connection() -> Generator[Connection, None, None]:
    """Provide an in-memory incident schema with only its existing history index."""

    engine = create_engine("sqlite+pysqlite://")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE services (id INTEGER PRIMARY KEY)")
            connection.exec_driver_sql(
                "CREATE TABLE incidents ("
                "id INTEGER PRIMARY KEY, "
                "service_id INTEGER NOT NULL REFERENCES services(id), "
                "title VARCHAR(200) NOT NULL, "
                "description TEXT, "
                "status VARCHAR(20) NOT NULL DEFAULT 'open' "
                "CHECK (status IN ('open', 'resolved')), "
                "opened_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                "resolved_at DATETIME, "
                "CHECK ((status = 'open' AND resolved_at IS NULL) "
                "OR (status = 'resolved' AND resolved_at IS NOT NULL))"
                ")"
            )
            connection.exec_driver_sql(
                "CREATE INDEX ix_incidents_service_opened_at "
                "ON incidents (service_id, opened_at DESC)"
            )

        with engine.connect() as connection:
            yield connection
    finally:
        engine.dispose()


def run_migration_function(connection: Connection, function: Callable[[], None]) -> None:
    """Run a real migration function with Alembic operations bound to SQLite."""

    with Operations.context(MigrationContext.configure(connection)):
        function()


def incident_rows(connection: Connection) -> list[tuple[object, ...]]:
    """Return persisted incident fields in a stable order for preservation checks."""

    rows = connection.execute(
        text(
            "SELECT id, service_id, title, description, status, opened_at, resolved_at "
            "FROM incidents ORDER BY id"
        )
    ).all()
    return [tuple(row) for row in rows]


def index_names(connection: Connection) -> set[str]:
    """Return index names present on the incidents table."""

    return {index["name"] for index in inspect(connection).get_indexes("incidents")}


def insert_incident(
    connection: Connection,
    *,
    service_id: int,
    title: str,
    status: str,
    resolved_at: str | None = None,
) -> None:
    """Insert a row in the pre-migration test schema."""

    connection.execute(
        text(
            "INSERT INTO incidents (service_id, title, status, resolved_at) "
            "VALUES (:service_id, :title, :status, :resolved_at)"
        ),
        {
            "service_id": service_id,
            "title": title,
            "status": status,
            "resolved_at": resolved_at,
        },
    )


def test_upgrade_rejects_duplicate_open_incidents_without_changing_data(
    pre_migration_connection: Connection,
) -> None:
    connection = pre_migration_connection
    connection.execute(text("INSERT INTO services (id) VALUES (1)"))
    insert_incident(
        connection,
        service_id=1,
        title="First outage",
        status="open",
    )
    insert_incident(
        connection,
        service_id=1,
        title="Second outage",
        status="open",
    )
    connection.commit()

    rows_before = incident_rows(connection)
    assert migration.INDEX_NAME not in index_names(connection)

    with pytest.raises(RuntimeError, match="Review and resolve duplicate open incidents"):
        run_migration_function(connection, migration.upgrade)

    assert incident_rows(connection) == rows_before
    assert migration.INDEX_NAME not in index_names(connection)
    assert "ix_incidents_service_opened_at" in index_names(connection)


def test_upgrade_creates_partial_unique_index_and_preserves_history_index(
    pre_migration_connection: Connection,
) -> None:
    connection = pre_migration_connection
    connection.execute(text("INSERT INTO services (id) VALUES (1), (2)"))
    connection.commit()

    run_migration_function(connection, migration.upgrade)
    connection.commit()

    indexes = inspect(connection).get_indexes("incidents")
    index = next(
        item for item in indexes if item["name"] == migration.INDEX_NAME
    )
    assert bool(index["unique"])
    assert index["column_names"] == ["service_id"]
    index_sql = connection.execute(
        text("SELECT sql FROM sqlite_master WHERE type = 'index' AND name = :name"),
        {"name": migration.INDEX_NAME},
    ).scalar_one()
    assert "WHERE status = 'open'" in index_sql
    assert "ix_incidents_service_opened_at" in index_names(connection)

    insert_incident(
        connection,
        service_id=1,
        title="First resolved outage",
        status="resolved",
        resolved_at="2026-12-01 10:05:00",
    )
    insert_incident(
        connection,
        service_id=1,
        title="Second resolved outage",
        status="resolved",
        resolved_at="2026-12-01 11:05:00",
    )
    insert_incident(
        connection,
        service_id=1,
        title="Open outage",
        status="open",
    )
    connection.commit()

    with pytest.raises(IntegrityError):
        insert_incident(
            connection,
            service_id=1,
            title="Duplicate open outage",
            status="open",
        )
        connection.commit()
    connection.rollback()

    assert len(incident_rows(connection)) == 3


def test_downgrade_drops_only_partial_index_and_preserves_incidents(
    pre_migration_connection: Connection,
) -> None:
    connection = pre_migration_connection
    connection.execute(text("INSERT INTO services (id) VALUES (1)"))
    insert_incident(
        connection,
        service_id=1,
        title="Resolved outage",
        status="resolved",
        resolved_at="2026-12-01 10:05:00",
    )
    insert_incident(
        connection,
        service_id=1,
        title="Current outage",
        status="open",
    )
    connection.commit()

    run_migration_function(connection, migration.upgrade)
    connection.commit()
    rows_before_downgrade = incident_rows(connection)

    run_migration_function(connection, migration.downgrade)
    connection.commit()

    assert migration.INDEX_NAME not in index_names(connection)
    assert "ix_incidents_service_opened_at" in index_names(connection)
    assert incident_rows(connection) == rows_before_downgrade
