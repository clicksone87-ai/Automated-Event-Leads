"""Event draft queue and daily Gmail reservations."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("moved_to_drafts_on", sa.Date(), nullable=True))
    op.create_table(
        "draft_reservations",
        sa.Column("lead_id", sa.Integer(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("slot", sa.Integer(), nullable=False),
        sa.UniqueConstraint("day", "slot"),
    )


def downgrade() -> None:
    op.drop_table("draft_reservations")
    op.drop_column("events", "moved_to_drafts_on")
