"""Read persisted monitoring history for owned services."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Service, ServiceCheck


def list_service_checks(
    db: Session,
    service_id: int,
    owner_id: int,
    *,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    is_available: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[ServiceCheck]:
    """Return a page of checks after enforcing service ownership in the query."""

    statement = (
        select(ServiceCheck)
        .join(Service, ServiceCheck.service_id == Service.id)
        .where(
            ServiceCheck.service_id == service_id,
            Service.user_id == owner_id,
        )
    )
    if start_date is not None:
        statement = statement.where(ServiceCheck.checked_at >= start_date)
    if end_date is not None:
        statement = statement.where(ServiceCheck.checked_at < end_date)
    if is_available is not None:
        statement = statement.where(ServiceCheck.is_available.is_(is_available))

    statement = statement.order_by(
        ServiceCheck.checked_at.desc(),
        ServiceCheck.id.desc(),
    )
    return list(db.scalars(statement.limit(limit).offset(offset)).all())
