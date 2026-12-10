"""Run one monitoring sweep and persist a result for each active service."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite
from time import monotonic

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

    timeout = settings.monitoring_timeout_seconds if timeout_seconds is None else timeout_seconds
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout_seconds must be a finite value greater than zero")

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
        with Client(
            transport=transport,
            timeout=Timeout(timeout),
            follow_redirects=False,
        ) as client:
            for service_id, url in active_services:
                outcome = _check_url(client, service_id, url, timeout)
                if outcome.is_available:
                    available_count += 1
                else:
                    unavailable_count += 1

                try:
                    check = ServiceCheck(
                        service_id=service_id,
                        is_available=outcome.is_available,
                        status_code=outcome.status_code,
                        response_time_ms=outcome.response_time_ms,
                        error_message=outcome.error_message,
                    )
                    _persist_check(session_factory, check)
                except Exception as error:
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


def _get_active_services(session_factory: SessionFactory) -> list[tuple[int, str]]:
    """Load service IDs and URLs, then release the read session before requests."""

    db = session_factory()
    try:
        statement = (
            select(Service.id, Service.url)
            .where(Service.is_active.is_(True))
            .order_by(Service.id)
        )
        return [(service_id, url) for service_id, url in db.execute(statement).all()]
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
    """Send one GET request and translate its outcome into stored check fields."""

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
    except Exception as error:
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


def _persist_check(session_factory: SessionFactory, check: ServiceCheck) -> None:
    """Persist one result in its own transaction and roll back failures."""

    db = session_factory()
    try:
        db.add(check)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
