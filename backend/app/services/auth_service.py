"""Database operations for registering and authenticating users."""

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models import User
from app.schemas.auth import UserPublic


class DuplicateEmailError(Exception):
    """Raised when an account already uses the supplied email address."""


def normalize_email(email: str) -> str:
    """Return the canonical email form used for account lookup and storage."""

    return email.strip().lower()


def _is_email_unique_violation(error: IntegrityError) -> bool:
    """Identify the existing users.email unique constraint across supported DBs."""

    original = error.orig
    constraint_name = getattr(
        getattr(original, "diag", None),
        "constraint_name",
        None,
    )
    if constraint_name is not None:
        return constraint_name == "uq_users_email"
    return "unique constraint failed: users.email" in str(original).lower()


def register_user(
    db: Session,
    *,
    name: str,
    email: str,
    password: str,
) -> UserPublic:
    """Persist an account and return its public fields without a password hash."""

    normalized_email = normalize_email(email)
    existing_id = db.scalar(
        select(User.id)
        .where(func.lower(User.email) == normalized_email)
        .limit(1)
    )
    if existing_id is not None:
        raise DuplicateEmailError

    user = User(
        name=name,
        email=normalized_email,
        password_hash=hash_password(password),
    )
    db.add(user)
    try:
        db.flush()
        db.refresh(user)
        public_user = UserPublic.model_validate(user)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if _is_email_unique_violation(error):
            raise DuplicateEmailError from None
        raise
    except SQLAlchemyError:
        db.rollback()
        raise
    return public_user


def authenticate_user(db: Session, *, email: str, password: str) -> User | None:
    """Return a matching user or None for every invalid credential case."""

    normalized_email = normalize_email(email)
    matches = list(
        db.scalars(
            select(User)
            .where(func.lower(User.email) == normalized_email)
            .limit(2)
        )
    )
    if len(matches) != 1:
        return None
    user = matches[0]
    if not verify_password(password, user.password_hash):
        return None
    return user
