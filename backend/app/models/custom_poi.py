"""用户自己添加的景点（地图选点页「在地图上添加」）。

**为什么要单独一张表而不是写进 POI 表**：演示环境的景点来自 `seed/pois.json`
（只读、随版本更新），用户添加的东西必须可增可删、重启还在，且不能污染
种子数据的 id 空间。这里用独立表 + id 偏移（`CUSTOM_POI_ID_BASE`）实现：
引擎只认 `int` 的景点 id，偏移后的 id 与种子 id 不会相撞，排程、必去解析、
调整页替换都不需要知道「这个景点是用户加的」。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# 用户添加的景点 id 从 90 万起，种子数据目前最大 839，留足空间。
CUSTOM_POI_ID_BASE = 900_000


class CustomPoi(Base):
    __tablename__ = "custom_pois"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    city: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False, default="INDOOR")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    open_time: Mapped[str] = mapped_column(String(5), nullable=False, default="09:00")
    close_time: Mapped[str] = mapped_column(String(5), nullable=False, default="18:00")
    price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    intro: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    @property
    def poi_id(self) -> int:
        """给引擎/接口用的景点 id（带偏移，避免与种子数据撞号）。"""
        return CUSTOM_POI_ID_BASE + self.id
