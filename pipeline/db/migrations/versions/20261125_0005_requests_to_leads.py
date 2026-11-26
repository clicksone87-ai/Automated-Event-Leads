"""service requests belong to an organizer/lead instead of having their own status

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("ix_service_requests_status", table_name="service_requests")
    with op.batch_alter_table("service_requests") as batch_op:
        batch_op.drop_column("status")
        batch_op.add_column(sa.Column("organizer_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_service_requests_organizer", "organizers", ["organizer_id"], ["id"],
            ondelete="SET NULL",
        )  # fmt: skip
        batch_op.create_index("ix_service_requests_organizer_id", ["organizer_id"])


def downgrade() -> None:
    with op.batch_alter_table("service_requests") as batch_op:
        batch_op.drop_index("ix_service_requests_organizer_id")
        batch_op.drop_constraint("fk_service_requests_organizer", type_="foreignkey")
        batch_op.drop_column("organizer_id")
        batch_op.add_column(
            sa.Column("status", sa.String(length=20), nullable=False, server_default="new")
        )
    op.create_index("ix_service_requests_status", "service_requests", ["status"])
