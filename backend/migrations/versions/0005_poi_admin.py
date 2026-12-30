"""POI 后台覆盖表与变更审计（Issue #12 / UC-08）。

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-30 14:20:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "poi_admin_record",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("city", sa.String(length=64), nullable=False),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("open_time", sa.String(length=5), nullable=False),
        sa.Column("close_time", sa.String(length=5), nullable=False),
        sa.Column("cross_midnight", sa.Boolean(), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("tags_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("import_batch", sa.String(length=36), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_poi_admin_record_city", "poi_admin_record", ["city"], unique=False)

    op.create_table(
        "poi_audit_log",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("poi_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("before_json", sa.Text(), nullable=False),
        sa.Column("after_json", sa.Text(), nullable=False),
        sa.Column("operator", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_poi_audit_log_poi_id", "poi_audit_log", ["poi_id"], unique=False)
    op.create_index("ix_poi_audit_log_created_at", "poi_audit_log", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_poi_audit_log_created_at", table_name="poi_audit_log")
    op.drop_index("ix_poi_audit_log_poi_id", table_name="poi_audit_log")
    op.drop_table("poi_audit_log")
    op.drop_index("ix_poi_admin_record_city", table_name="poi_admin_record")
    op.drop_table("poi_admin_record")
