"""CRUD endpoints for services owned by the development account."""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import AwareDatetime
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.session import get_db
from app.models import Service, User
from app.schemas import (
    IncidentRead,
    ServiceCheckRead,
    ServiceCreate,
    ServiceRead,
    ServiceUpdate,
)
from app.services.incident_service import list_incidents
from app.services.monitoring_service import run_single_service_check
from app.services.service_check_service import list_service_checks
from app.services.service_service import (
    create_service as create_service_record,
    delete_service as delete_service_record,
    get_service,
    list_services,
    update_service as update_service_record,
)

router = APIRouter()
DatabaseSession = Annotated[Session, Depends(get_db)]
logger = logging.getLogger(__name__)


def get_development_owner_id(db: DatabaseSession) -> int:
    """Resolve the one server-configured owner used until authentication exists."""

    owner_id = settings.service_monitor_dev_user_id
    if owner_id is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Development service owner is not configured",
        )
    try:
        owner_exists = db.get(User, owner_id) is not None
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Development service owner is unavailable",
        ) from None
    if not owner_exists:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Development service owner is not configured",
        )
    return owner_id


DevelopmentOwnerId = Annotated[int, Depends(get_development_owner_id)]


@router.post("", response_model=ServiceRead, status_code=status.HTTP_201_CREATED)
def create_service(
    payload: ServiceCreate,
    db: DatabaseSession,
    owner_id: DevelopmentOwnerId,
) -> ServiceRead:
    """Create a service belonging to the configured development owner."""

    try:
        return create_service_record(db, owner_id, payload)
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to create service",
        ) from None


@router.get("", response_model=list[ServiceRead])
def read_services(
    db: DatabaseSession,
    owner_id: DevelopmentOwnerId,
    is_active: Annotated[bool | None, Query()] = None,
) -> list[Service]:
    """List services owned by the configured development account."""

    try:
        return list_services(db, owner_id, is_active)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to retrieve services",
        ) from None


@router.get("/{service_id}", response_model=ServiceRead)
def read_service(
    service_id: int,
    db: DatabaseSession,
    owner_id: DevelopmentOwnerId,
) -> Service:
    """Retrieve a service owned by the configured development account."""

    try:
        service = get_service(db, service_id, owner_id)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to retrieve service",
        ) from None
    if service is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")
    return service


@router.get("/{service_id}/checks", response_model=list[ServiceCheckRead])
def read_service_checks(
    service_id: int,
    db: DatabaseSession,
    owner_id: DevelopmentOwnerId,
    start_date: Annotated[AwareDatetime | None, Query()] = None,
    end_date: Annotated[AwareDatetime | None, Query()] = None,
    is_available: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ServiceCheckRead]:
    """Return recent checks for one service belonging to the development owner."""

    if start_date is not None and end_date is not None and start_date >= end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_date must be earlier than end_date",
        )

    try:
        service = get_service(db, service_id, owner_id)
        if service is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Service not found",
            )
        return list_service_checks(
            db,
            service_id,
            owner_id,
            start_date=start_date,
            end_date=end_date,
            is_available=is_available,
            limit=limit,
            offset=offset,
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to retrieve service checks",
        ) from None


@router.get("/{service_id}/incidents", response_model=list[IncidentRead])
def read_service_incidents(
    service_id: int,
    db: DatabaseSession,
    owner_id: DevelopmentOwnerId,
    incident_status: Annotated[
        Literal["open", "resolved"] | None,
        Query(alias="status"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[IncidentRead]:
    """Return paginated incident history for one owned service."""

    try:
        service = get_service(db, service_id, owner_id)
        if service is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Service not found",
            )
        return list_incidents(
            db,
            service_id,
            owner_id,
            status=incident_status,
            limit=limit,
            offset=offset,
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to retrieve service incidents",
        ) from None


@router.post(
    "/{service_id}/checks",
    response_model=ServiceCheckRead,
    status_code=status.HTTP_201_CREATED,
)
def create_service_check(
    service_id: int,
    db: DatabaseSession,
    owner_id: DevelopmentOwnerId,
) -> ServiceCheckRead:
    """Run and persist an immediate check for one owned service."""

    try:
        service = get_service(db, service_id, owner_id)
        if service is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")

        checked_service_id = service.id
        service_url = service.url
        db.rollback()
        return run_single_service_check(checked_service_id, service_url)
    except SQLAlchemyError as error:
        try:
            db.rollback()
        except SQLAlchemyError:
            pass
        logger.error(
            "Manual service check failed: service_id=%s exception_type=%s",
            service_id,
            type(error).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to create service check",
        ) from None


@router.patch("/{service_id}", response_model=ServiceRead)
def update_service(
    service_id: int,
    payload: ServiceUpdate,
    db: DatabaseSession,
    owner_id: DevelopmentOwnerId,
) -> ServiceRead:
    """Update only supplied fields of a service owned by the development account."""

    try:
        service = get_service(db, service_id, owner_id)
        if service is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")

        return update_service_record(db, service, payload)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to update service",
        ) from None


@router.delete("/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_service(
    service_id: int,
    db: DatabaseSession,
    owner_id: DevelopmentOwnerId,
) -> Response:
    """Delete an owned service and its cascading history records."""

    try:
        service = get_service(db, service_id, owner_id)
        if service is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")
        delete_service_record(db, service)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to delete service",
        ) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
