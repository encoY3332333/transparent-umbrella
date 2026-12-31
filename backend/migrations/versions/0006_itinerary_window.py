"""行程首日到达 / 末日离开时间（现场反馈）。

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-31 12:50:00

用户实测提的两个具体问题：四天行程一律从 09:00 排起，可他 14:00 才落地；
最后一天 12:00 就要赶高铁，行程照样排到下午。加两列存这两个时间点，
None 表示没填（按标准整天排），旧行程不受影响。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("itinerary", sa.Column("arrival_time", sa.String(length=5), nullable=True))
    op.add_column("itinerary", sa.Column("departure_time", sa.String(length=5), nullable=True))


def downgrade() -> None:
    op.drop_column("itinerary", "departure_time")
    op.drop_column("itinerary", "arrival_time")
