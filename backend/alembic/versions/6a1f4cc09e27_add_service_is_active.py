# pylint: disable=invalid-name,no-member

"""add service monitoring activation flag

Revision ID: 6a1f4cc09e27
Revises: 85ffdd88661e
Create Date: 2026-12-02 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "6a1f4cc09e27"
down_revision: Union[str, None] = "85ffdd88661e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the monitoring-enabled flag, defaulting existing services to active."""

    op.add_column(
        "services",
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Remove the service monitoring-enabled flag."""

    op.drop_column("services", "is_active")
