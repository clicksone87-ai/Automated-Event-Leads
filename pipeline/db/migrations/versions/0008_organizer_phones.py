"""organizer phones and service request contact_phone

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organizers",
        sa.Column("phones", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "service_requests", sa.Column("contact_phone", sa.String(length=60), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("service_requests", "contact_phone")
    op.drop_column("organizers", "phones")
