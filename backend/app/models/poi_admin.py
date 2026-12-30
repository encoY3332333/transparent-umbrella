"""POI 后台维护的覆盖记录与审计日志（Issue #12 / UC-08）。

演示环境的 511 条基础景点保存在 `seed/pois.json` 中，不能再让后台把整张
景点表迁到数据库；这里用“覆盖层”的方式支持后台维护：

- 后台编辑 seed 景点时，`id` 保持不变，写入 `poi_admin_record`；
- 后台新增的景点从 600000 开始编号，避开 seed（当前最大 1150）和用户
  自定义景点（900000 起）；
- 前台候选池先读 seed，再用覆盖记录替换/补充，并过滤掉非 PUBLISHED；
- 每次写操作记录一条 `poi_audit_log`，保留前后 JSON 快照。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# 后台新增景点 id 的起点。与 seed 最大 id、用户自定义景点 id 均不冲突。
ADMIN_POI_ID_BASE = 600_000


def _utcnow() -> datetime:
    return datetime.now(UTC)


class PoiAdminRecord(Base):
    """对 seed 景点的覆盖，或后台新建的景点。"""

    __tablename__ = "poi_admin_record"

    # 不用自增：seed 覆盖沿用 seed id，后台新增从 ADMIN_POI_ID_BASE 开始。
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(16), nullable=False, default="INDOOR")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    open_time: Mapped[str] = mapped_column(String(5), nullable=False, default="09:00")
    close_time: Mapped[str] = mapped_column(String(5), nullable=False, default="18:00")
    cross_midnight: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT")
    import_batch: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False, default="admin")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class PoiAuditLog(Base):
    """POI 变更审计：只增不改，后台提供时间轴查看。"""

    __tablename__ = "poi_audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    poi_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    before_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    after_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    operator: Mapped[str] = mapped_column(String(64), nullable=False, default="admin")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
