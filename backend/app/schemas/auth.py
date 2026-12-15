"""Request and response schemas for authentication endpoints."""

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from app.core.security import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH

UserName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
]
EmailAddress = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=254),
]
Password = Annotated[
    str,
    StringConstraints(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH),
]
LoginPassword = Annotated[str, StringConstraints(max_length=PASSWORD_MAX_LENGTH)]
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class StrictInputModel(BaseModel):
    """Reject fields that are not part of the declared request schema."""

    model_config = ConfigDict(extra="forbid")


class UserRegister(StrictInputModel):
    """Fields accepted when creating a new account."""

    name: UserName
    email: EmailAddress
    password: Password

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        """Trim and lowercase email addresses before validation."""

        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def validate_email_shape(cls, value: str) -> str:
        """Reject empty or malformed email addresses without an extra dependency."""

        if not _EMAIL_PATTERN.fullmatch(value):
            raise ValueError("Enter a valid email address")
        return value


class LoginRequest(StrictInputModel):
    """Credentials accepted by the JSON login endpoint."""

    email: EmailAddress
    password: LoginPassword

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        """Trim and lowercase email addresses before validation."""

        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def validate_email_shape(cls, value: str) -> str:
        """Reject email addresses with an invalid basic shape."""

        if not _EMAIL_PATTERN.fullmatch(value):
            raise ValueError("Enter a valid email address")
        return value


class UserPublic(BaseModel):
    """Public user fields that can safely be returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    created_at: datetime


class TokenResponse(BaseModel):
    """Bearer access token and its authenticated public user."""

    access_token: str
    token_type: Literal["bearer"]
    expires_in: int
    user: UserPublic
