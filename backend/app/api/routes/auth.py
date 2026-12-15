"""Registration, login, and current-user endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser
from app.core.config import settings
from app.core.security import (
    JWTConfigurationError,
    create_access_token,
    ensure_jwt_signing_ready,
)
from app.database.session import get_db
from app.schemas.auth import LoginRequest, TokenResponse, UserPublic, UserRegister
from app.services.auth_service import (
    DuplicateEmailError,
    authenticate_user,
    register_user,
)

router = APIRouter()
DatabaseSession = Annotated[Session, Depends(get_db)]
_INVALID_CREDENTIALS = "Invalid email or password"


@router.post(
    "/register",
    response_model=UserPublic,
    status_code=status.HTTP_201_CREATED,
)
def register(payload: UserRegister, db: DatabaseSession) -> UserPublic:
    """Create a user account and return only its public fields."""

    try:
        return register_user(
            db,
            name=payload.name,
            email=payload.email,
            password=payload.password,
        )
    except DuplicateEmailError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to register user",
        ) from None


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: DatabaseSession) -> TokenResponse:
    """Verify JSON credentials and issue a short-lived bearer token."""

    try:
        ensure_jwt_signing_ready()
    except JWTConfigurationError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured",
        ) from None

    try:
        user = authenticate_user(db, email=payload.email, password=payload.password)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is unavailable",
        ) from None
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_INVALID_CREDENTIALS,
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        access_token = create_access_token(user.id)
    except JWTConfigurationError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured",
        ) from None

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserPublic.model_validate(user),
    )


@router.get("/me", response_model=UserPublic)
def read_current_user(user: CurrentUser) -> UserPublic:
    """Return the public profile belonging to the authenticated token."""

    return UserPublic.model_validate(user)
