"""Database operations for user-owned registered services."""

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import Service
from app.schemas import ServiceCreate, ServiceRead, ServiceUpdate


def list_services(
    db: Session,
    owner_id: int,
    is_active: bool | None = None,
) -> list[Service]:
    """Return services belonging to the configured development owner."""

    statement = select(Service).where(Service.user_id == owner_id)
    if is_active is not None:
        statement = statement.where(Service.is_active.is_(is_active))
    return list(db.scalars(statement.order_by(Service.id)).all())


def get_service(db: Session, service_id: int, owner_id: int) -> Service | None:
    """Return one service only when it belongs to the configured owner."""

    statement = select(Service).where(
        Service.id == service_id,
        Service.user_id == owner_id,
    )
    return db.scalar(statement)


def create_service(db: Session, owner_id: int, payload: ServiceCreate) -> ServiceRead:
    """Persist a service for its owner and return its database-generated fields."""

    service = Service(
        user_id=owner_id,
        name=payload.name,
        url=str(payload.url),
        description=payload.description,
        is_active=payload.is_active,
    )
    return _save_and_serialize(db, service)


def update_service(
    db: Session,
    service: Service,
    payload: ServiceUpdate,
) -> ServiceRead:
    """Apply only supplied request fields and return the updated service."""

    updates = payload.model_dump(exclude_unset=True)
    if "url" in updates and updates["url"] is not None:
        updates["url"] = str(updates["url"])
    for field, value in updates.items():
        setattr(service, field, value)
    return _save_and_serialize(db, service)


def delete_service(db: Session, service: Service) -> None:
    """Delete a service and commit its cascading database deletion."""

    try:
        db.delete(service)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise


def _save_and_serialize(db: Session, service: Service) -> ServiceRead:
    """Persist a service and snapshot its response before commit expires it."""

    try:
        db.add(service)
        db.flush()
        db.refresh(service)
        response = ServiceRead.model_validate(service)
        db.commit()
        return response
    except SQLAlchemyError:
        db.rollback()
        raise
