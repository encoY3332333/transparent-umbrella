"""行程反馈模型（Issue #11 / UC-07）。

一次反馈记录三件事的关联：行程（`itinerary_id`）、游客（`tourist_id`）、
当时生效的策略参数版本（`strategy_version`）。版本快照是后续「哪个参数版本
让满意度下降」归因分析的唯一依据，因此反馈写入时把 `StrategyParameter.version`
原样落库，而不是只存一个权重 JSON。

24 小时内同一游客对同一行程重复提交按「覆盖更新」处理（见
`services/feedback_service.py`），不新增行、不重复计分；超过窗口后允许新增
一条历史反馈，因此这里不加 `(itinerary_id, tourist_id)` 唯一约束。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _utcnow() -> datetime:
    """带时区的 UTC 时间，理由同 models/itinerary.py。"""
    return datetime.now(UTC)


class ItineraryFeedback(Base):
    """游客对一次行程结果的满意度反馈。"""

    __tablename__ = "itinerary_feedback"
    __table_args__ = (
        # 覆盖更新查询按「行程 + 游客」取最新一条，加联合索引。
        Index("ix_itinerary_feedback_itinerary_tourist", "itinerary_id", "tourist_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    itinerary_id: Mapped[int] = mapped_column(
        ForeignKey("itinerary.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # 游客删除时反馈保留为匿名审计记录（与 itinerary.tourist_id 一致用 SET NULL）。
    tourist_id: Mapped[int | None] = mapped_column(
        ForeignKey("tourist.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # 提交反馈时当前生效的策略参数版本号（StrategyParameter.version）。
    strategy_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # 满意度 1–5 星，必填。
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    # 问题类型标签存 JSON 文本（预设集合见 services/feedback_service.py）。
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # 文字反馈，0–500 字（BR-19），选填。
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return (
            f"<ItineraryFeedback id={self.id} itinerary={self.itinerary_id} "
            f"tourist={self.tourist_id} rating={self.rating} v{self.strategy_version}>"
        )


__all__ = ["ItineraryFeedback"]
