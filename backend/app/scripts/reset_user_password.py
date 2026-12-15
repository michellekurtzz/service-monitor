"""Reset an existing account password from a local administrative terminal."""

from getpass import getpass

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.security import hash_password, validate_password_length
from app.database.session import SessionLocal
from app.models import User
from app.services.auth_service import normalize_email


class PasswordResetError(ValueError):
    """Raised when an existing account cannot be safely selected or updated."""


def reset_existing_user_password(
    db: Session,
    *,
    email: str,
    password: str,
    confirmation: str,
) -> None:
    """Update only the password hash for one unambiguous existing account."""

    if password != confirmation:
        raise PasswordResetError("Password confirmation does not match")
    try:
        validate_password_length(password)
    except ValueError:
        raise PasswordResetError("Password length is outside the allowed range") from None

    normalized_email = normalize_email(email)
    users = list(
        db.scalars(select(User).where(func.lower(User.email) == normalized_email))
    )
    if len(users) != 1:
        raise PasswordResetError("Exactly one existing account must match")

    users[0].password_hash = hash_password(password)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise


def main() -> None:
    """Prompt privately and reset a password without creating accounts."""

    email = input("Existing account email: ")
    password = getpass("New password: ")
    confirmation = getpass("Confirm new password: ")

    try:
        with SessionLocal() as db:
            reset_existing_user_password(
                db,
                email=email,
                password=password,
                confirmation=confirmation,
            )
    except (PasswordResetError, SQLAlchemyError):
        print("Password reset failed. Check the account and password confirmation.")
        raise SystemExit(1) from None
    print("Password reset completed.")


if __name__ == "__main__":
    main()
