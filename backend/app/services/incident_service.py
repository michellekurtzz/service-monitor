"""Query incident history and apply check-driven lifecycle transitions."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Incident, Service, ServiceCheck


def list_incidents(
    db: Session,
    service_id: int,
    owner_id: int,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Incident]:
    """Return a page of incident history for an owned service."""

    statement = (
        select(Incident)
        .join(Service, Incident.service_id == Service.id)
        .where(
            Incident.service_id == service_id,
            Service.user_id == owner_id,
        )
    )
    if status is not None:
        statement = statement.where(Incident.status == status)

    statement = statement.order_by(
        Incident.opened_at.desc(),
        Incident.id.desc(),
    )
    return list(db.scalars(statement.limit(limit).offset(offset)).all())


def update_incident_for_check(db: Session, check: ServiceCheck) -> None:
    """Open or resolve an incident using a persisted check in the caller's transaction."""

    if check.checked_at is None:
        raise ValueError("Persisted service check has no checked_at timestamp")

    open_incident = db.execute(
        select(Incident).where(
            Incident.service_id == check.service_id,
            Incident.status == "open",
        )
    ).scalar_one_or_none()

    if check.is_available:
        if open_incident is not None:
            open_incident.status = "resolved"
            open_incident.resolved_at = check.checked_at
        return

    if open_incident is None:
        db.add(
            Incident(
                service_id=check.service_id,
                title="Service unavailable",
                description="Opened after an unavailable service check.",
                status="open",
                opened_at=check.checked_at,
            )
        )
