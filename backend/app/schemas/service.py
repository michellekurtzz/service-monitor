"""Request and response schemas for registered services."""

from datetime import datetime
from typing import Annotated

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, StringConstraints, field_validator

ServiceName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=150),
]


class ServiceCreate(BaseModel):
    """Fields accepted when creating a service."""

    model_config = ConfigDict(extra="forbid")

    name: ServiceName
    url: AnyHttpUrl
    description: str | None = None
    is_active: bool = True


class ServiceUpdate(BaseModel):
    """Fields that may be changed on an existing service."""

    model_config = ConfigDict(extra="forbid")

    name: ServiceName | None = None
    url: AnyHttpUrl | None = None
    description: str | None = None
    is_active: bool | None = None

    @field_validator("name", "url", "is_active")
    @classmethod
    def required_fields_cannot_be_null(cls, value: object) -> object:
        """Reject explicit nulls for fields that are non-null in the model."""

        if value is None:
            raise ValueError("This field cannot be null")
        return value


class ServiceRead(BaseModel):
    """Service fields returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    url: str
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
