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
    URL,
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
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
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

    for service_id, url in active_services:
        outcome = _check_url(service_id, url, timeout, transport)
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
    logger.info(
        "Monitoring sweep completed: attempted=%d successful=%d failed=%d "
        "persisted=%d persistence_failures=%d duration_ms=%d",
        result.attempted,
        result.available,
        result.unavailable,
        result.persisted,
        result.persistence_failures,
        _elapsed_milliseconds(sweep_started_at),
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
    outcome = _check_url(service_id, url, timeout, transport)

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
        verify=True,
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
        # Copy the selected scalar values into tuples for use after the session closes.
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
    service_id: int,
    url: str,
    timeout_seconds: float,
    transport: BaseTransport | None,
) -> _CheckOutcome:
    """Pin one validated destination and convert its response into a check outcome."""

    addresses = _validated_destination_addresses(url)
    if addresses is None:
        logger.warning(
            "Monitoring destination rejected: service_id=%s reason=not_public",
            service_id,
        )
        return _request_failure(monotonic(), "Monitoring destination is not public")

    started_at = monotonic()
    try:
        status_code = _send_pinned_request(
            url,
            addresses[0],
            timeout_seconds,
            transport,
        )
    except TimeoutException:
        error_message = "Request timed out"
    except ConnectError:
        error_message = "Connection failed"
    except InvalidURL:
        error_message = "Invalid service URL"
    except HTTPError:
        error_message = "HTTP request failed"
    # Normalize unexpected HTTP client or transport errors as persisted check results.
    except Exception as error:  # pylint: disable=broad-exception-caught
        logger.warning(
            "Unexpected HTTP request failure: service_id=%s exception_type=%s",
            service_id,
            type(error).__name__,
        )
        error_message = "Unexpected request failure"

    else:
        error_message = None

    if error_message is not None:
        return _request_failure(started_at, error_message)

    response_time_ms = _elapsed_milliseconds(started_at)
    is_available = 200 <= status_code <= 399
    error_message = None if is_available else f"HTTP status {status_code}"
    return _CheckOutcome(
        is_available=is_available,
        status_code=status_code,
        response_time_ms=response_time_ms,
        error_message=error_message,
    )


def _send_pinned_request(
    url: str,
    validated_ip: IPAddress,
    timeout_seconds: float,
    transport: BaseTransport | None,
) -> int:
    """Send one pinned request using public HTTPX2 URL and request interfaces."""

    original_url = URL(url)
    try:
        ipaddress.ip_address(original_url.host)
    except ValueError:
        is_ip_literal = False
    else:
        is_ip_literal = True

    extensions = (
        {"sni_hostname": original_url.host}
        if original_url.scheme == "https" and not is_ip_literal
        else None
    )
    pinned_url = original_url.copy_with(host=str(validated_ip))
    with _monitoring_client(timeout_seconds, transport) as client:
        with client.stream(
            "GET",
            pinned_url,
            headers={"Host": original_url.netloc.decode("ascii")},
            extensions=extensions,
            timeout=timeout_seconds,
            follow_redirects=False,
        ) as response:
            return response.status_code


def _validated_destination_addresses(url: str) -> tuple[IPAddress, ...] | None:
    """Return every permitted HTTP(S) destination address, or ``None``.

    Hostname resolution is synchronous and has no independent hard deadline.
    The HTTP request timeout applies after resolution and does not bound DNS time.
    """

    try:
        parsed_url = urlsplit(url)
        if parsed_url.scheme.lower() not in {"http", "https"}:
            return None
        if parsed_url.username is not None or parsed_url.password is not None:
            return None
        hostname = parsed_url.hostname
        if not hostname or "%" in hostname:
            return None

        try:
            addresses = (ipaddress.ip_address(hostname),)
        except ValueError:
            records = socket.getaddrinfo(
                hostname,
                parsed_url.port,
                type=socket.SOCK_STREAM,
            )
            addresses = tuple(
                ipaddress.ip_address(record[4][0])
                for record in records
            )

        if not addresses or not all(_is_public_ip_address(address) for address in addresses):
            return None
        return addresses
    except (OSError, TypeError, ValueError, IndexError):
        return None


def _is_public_ip_address(address: IPAddress) -> bool:
    """Reject scoped and non-global addresses from all destination families."""

    if isinstance(address, ipaddress.IPv6Address) and address.scope_id is not None:
        return False
    return (
        address.is_global
        and not address.is_loopback
        and not address.is_private
        and not address.is_link_local
        and not address.is_unspecified
        and not address.is_multicast
        and not address.is_reserved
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
