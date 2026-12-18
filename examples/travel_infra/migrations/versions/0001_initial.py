"""initial tables"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.create_table(
        "travelers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("display_name", sa.String(80)),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_table(
        "bookings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("traveler_id", sa.Integer, sa.ForeignKey("travelers.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("route", sa.String(32)),
        sa.Column("hotel_code", sa.String(16)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2)),
        sa.Column("booked_at", sa.DateTime),
    )
    op.create_index("ix_bookings_traveler", "bookings", ["traveler_id"])
    op.create_table(
        "fare_quotes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("route", sa.String(32), nullable=False),
        sa.Column("cabin", sa.String(16)),
        sa.Column("price", sa.Numeric(10, 2)),
        sa.Column("quoted_at", sa.DateTime),
    )
