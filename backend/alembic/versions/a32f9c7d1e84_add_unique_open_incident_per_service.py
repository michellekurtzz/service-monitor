# pylint: disable=invalid-name,no-member

"""add unique open incident index per service

Revision ID: a32f9c7d1e84
Revises: 6a1f4cc09e27
Create Date: 2026-12-10 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a32f9c7d1e84"
down_revision: Union[str, None] = "6a1f4cc09e27"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


INDEX_NAME = "uq_incidents_one_open_per_service"


def upgrade() -> None:
    """Prevent more than one open incident from existing for a service."""

    duplicate_open_incident = op.get_bind().execute(
        sa.text(
            "SELECT service_id FROM incidents "
            "WHERE status = 'open' "
            "GROUP BY service_id HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate_open_incident is not None:
        raise RuntimeError(
            "Cannot create the unique open incident index because duplicate open incidents "
            "exist. Review and resolve duplicate open incidents before rerunning this migration."
        )

    op.create_index(
        INDEX_NAME,
        "incidents",
        ["service_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
        sqlite_where=sa.text("status = 'open'"),
    )


def downgrade() -> None:
    """Remove the unique open incident index."""

    op.drop_index(INDEX_NAME, table_name="incidents")
