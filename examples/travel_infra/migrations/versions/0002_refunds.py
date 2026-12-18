"""refund requests"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.create_table(
        "refund_requests",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("booking_id", sa.Integer, sa.ForeignKey("bookings.id"), nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("approved_by", sa.String(80)),
        sa.Column("requested_at", sa.DateTime),
    )
    op.add_column("bookings", sa.Column("refundable", sa.Boolean, server_default=sa.true()))
