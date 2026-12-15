"""Run one monitoring sweep and persist a result for each active service."""

import ipaddress
import logging
import socket
from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite
from time import monotonic
from typing import Literal, overload
from urllib.parse import urlsplit

from httpx2 import (
    BaseTransport,
    Client,
    ConnectError,
    HTTPError,
    InvalidURL,
    Timeout,
    TimeoutException,
)
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.session import SessionLocal
from app.models import Service, ServiceCheck
from app.schemas.service_check import ServiceCheckRead
from app.services.incident_service import update_incident_for_check


@dataclass(frozen=True)
class MonitoringSweepResult:
    """Summary of attempted checks and successfully persisted results."""

    attempted: int
    persisted: int
    available: int
    unavailable: int
    persistence_failures: int


@dataclass(frozen=True)
class _CheckOutcome:
    """The result of one HTTP request, ready to persist as a service check."""

    is_available: bool
    status_code: int | None
    response_time_ms: int | None
    error_message: str | None


SessionFactory = Callable[[], Session]
logger = logging.getLogger(__name__)


def run_monitoring_sweep(
    session_factory: SessionFactory = SessionLocal,
    *,
    timeout_seconds: float | None = None,
    transport: BaseTransport | None = None,
) -> MonitoringSweepResult:
    """Check all active services once without relying on a FastAPI request."""

    timeout = _validated_timeout(timeout_seconds)

    sweep_started_at = monotonic()
    try:
        active_services = _get_active_services(session_factory)
    except Exception as error:
        logger.error(
            "Monitoring sweep failed while loading active services: "
            "exception_type=%s duration_ms=%d",
            type(error).__name__,
            _elapsed_milliseconds(sweep_started_at),
        )
        raise

    available_count = 0
    unavailable_count = 0
    persisted_count = 0
    persistence_failures = 0

    if active_services:
        with _monitoring_client(timeout, transport) as client:
            for service_id, url in active_services:
                outcome = _check_url(client, service_id, url, timeout)
                if outcome.is_available:
                    available_count += 1
                else:
                    unavailable_count += 1

                try:
                    _persist_check(session_factory, _service_check(service_id, outcome))
                # Isolate persistence failures so later services are still checked.
                except Exception as error:  # pylint: disable=broad-exception-caught
                    persistence_failures += 1
                    logger.error(
                        "Failed to persist monitoring result: service_id=%s "
                        "exception_type=%s",
                        service_id,
                        type(error).__name__,
                    )
                else:
                    persisted_count += 1

    result = MonitoringSweepResult(
        attempted=len(active_services),
        persisted=persisted_count,
        available=available_count,
        unavailable=unavailable_count,
        persistence_failures=persistence_failures,
    )
    duration_ms = _elapsed_milliseconds(sweep_started_at)
    logger.info(
        "Monitoring sweep completed: attempted=%d successful=%d failed=%d "
        "persisted=%d persistence_failures=%d duration_ms=%d",
        result.attempted,
        result.available,
        result.unavailable,
        result.persisted,
        result.persistence_failures,
        duration_ms,
    )
    return result


def run_single_service_check(
    service_id: int,
    url: str,
    session_factory: SessionFactory | None = None,
    *,
    timeout_seconds: float | None = None,
    transport: BaseTransport | None = None,
) -> ServiceCheckRead:
    """Check and persist one service, whether or not automatic monitoring is active."""

    timeout = _validated_timeout(timeout_seconds)
    factory = SessionLocal if session_factory is None else session_factory
    with _monitoring_client(timeout, transport) as client:
        outcome = _check_url(client, service_id, url, timeout)

    return _persist_check(
        factory,
        _service_check(service_id, outcome),
        create_response_snapshot=True,
    )


def _monitoring_client(timeout_seconds: float, transport: BaseTransport | None) -> Client:
    """Create the HTTP client with the shared monitoring timeout and redirect policy."""

    return Client(
        transport=transport,
        timeout=Timeout(timeout_seconds),
        follow_redirects=False,
    )


def _validated_timeout(timeout_seconds: float | None) -> float:
    """Return the configured or supplied finite, positive request timeout."""

    timeout = settings.monitoring_timeout_seconds if timeout_seconds is None else timeout_seconds
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout_seconds must be a finite value greater than zero")
    return timeout


def _service_check(service_id: int, outcome: _CheckOutcome) -> ServiceCheck:
    """Build the persisted model from a shared monitoring outcome."""

    return ServiceCheck(
        service_id=service_id,
        is_available=outcome.is_available,
        status_code=outcome.status_code,
        response_time_ms=outcome.response_time_ms,
        error_message=outcome.error_message,
    )


def _get_active_services(session_factory: SessionFactory) -> list[tuple[int, str]]:
    """Convert each result row to a plain `(service_id, url)` tuple before closing the session."""

    db = session_factory()
    try:
        statement = (
            select(Service.id, Service.url)
            .where(Service.is_active.is_(True))
            .order_by(Service.id)
        )
        # Project Row objects into detached value tuples for use after session close.
        # pylint: disable-next=unnecessary-comprehension
        return [
            (service_id, url)
            for service_id, url in db.execute(statement).all()
        ]
    except SQLAlchemyError:
        db.rollback()
        raise
    finally:
        db.close()


def _check_url(
    client: Client,
    service_id: int,
    url: str,
    timeout_seconds: float,
) -> _CheckOutcome:
    """Send one GET request and convert its response or failure into a check outcome."""

    if not _is_public_destination(url):
        logger.warning(
            "Monitoring destination rejected: service_id=%s reason=not_public",
            service_id,
        )
        return _request_failure(monotonic(), "Monitoring destination is not public")

    started_at = monotonic()
    try:
        with client.stream(
            "GET",
            url,
            timeout=timeout_seconds,
            follow_redirects=False,
        ) as response:
            status_code = response.status_code
    except TimeoutException:
        return _request_failure(started_at, "Request timed out")
    except ConnectError:
        return _request_failure(started_at, "Connection failed")
    except InvalidURL:
        return _request_failure(started_at, "Invalid service URL")
    except HTTPError:
        return _request_failure(started_at, "HTTP request failed")
    # Normalize unexpected HTTP client or transport errors as persisted check results.
    except Exception as error:  # pylint: disable=broad-exception-caught
        logger.warning(
            "Unexpected HTTP request failure: service_id=%s exception_type=%s",
            service_id,
            type(error).__name__,
        )
        return _request_failure(started_at, "Unexpected request failure")

    response_time_ms = _elapsed_milliseconds(started_at)
    is_available = 200 <= status_code <= 399
    error_message = None if is_available else f"HTTP status {status_code}"
    return _CheckOutcome(
        is_available=is_available,
        status_code=status_code,
        response_time_ms=response_time_ms,
        error_message=error_message,
    )


def _is_public_destination(url: str) -> bool:
    """Allow HTTP(S) only when every resolved destination address is global.

    This is an initial SSRF check; the HTTP client's later DNS lookup is not
    pinned to these results, so DNS rebinding is not fully prevented.
    """

    try:
        parsed_url = urlsplit(url)
        if parsed_url.scheme.lower() not in {"http", "https"}:
            return False
        if parsed_url.username is not None or parsed_url.password is not None:
            return False
        hostname = parsed_url.hostname
        if not hostname:
            return False

        try:
            addresses = [ipaddress.ip_address(hostname)]
        except ValueError:
            records = socket.getaddrinfo(
                hostname,
                parsed_url.port,
                type=socket.SOCK_STREAM,
            )
            addresses = [ipaddress.ip_address(record[4][0]) for record in records]

        return bool(addresses) and all(
            address.is_global
            and not address.is_loopback
            and not address.is_private
            and not address.is_link_local
            and not address.is_unspecified
            and not address.is_multicast
            and not address.is_reserved
            for address in addresses
        )
    except (OSError, TypeError, ValueError, IndexError):
        return False


def _request_failure(started_at: float, message: str) -> _CheckOutcome:
    """Build an unavailable result when no HTTP response was received."""

    return _CheckOutcome(
        is_available=False,
        status_code=None,
        response_time_ms=_elapsed_milliseconds(started_at),
        error_message=message,
    )


def _elapsed_milliseconds(started_at: float) -> int:
    """Return nonnegative elapsed request time in whole milliseconds."""

    return max(0, round((monotonic() - started_at) * 1000))


def _lock_service_row(db: Session, service_id: int) -> None:
    """Lock a service row while its check and incident transition are persisted."""

    db.execute(
        select(Service.id)
        .where(Service.id == service_id)
        .with_for_update()
    )


@overload
def _persist_check(
    session_factory: SessionFactory,
    check: ServiceCheck,
    *,
    create_response_snapshot: Literal[True],
) -> ServiceCheckRead: ...


@overload
def _persist_check(
    session_factory: SessionFactory,
    check: ServiceCheck,
    *,
    create_response_snapshot: Literal[False] = False,
) -> ServiceCheck: ...


def _persist_check(
    session_factory: SessionFactory,
    check: ServiceCheck,
    *,
    create_response_snapshot: bool = False,
) -> ServiceCheck | ServiceCheckRead:
    """Persist a check and its incident transition in one transaction."""

    db = session_factory()
    try:
        _lock_service_row(db, check.service_id)
        db.add(check)
        db.flush()
        if check.checked_at is None:
            db.refresh(check, attribute_names=["checked_at"])
        update_incident_for_check(db, check)
        response_snapshot = None
        if create_response_snapshot:
            db.refresh(check)
            response_snapshot = ServiceCheckRead.model_validate(check)
        db.commit()
        return check if response_snapshot is None else response_snapshot
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
