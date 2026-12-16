"""反馈业务服务（Issue #11 / UC-07）。

分层约束（SDD 7.2）：认领、校验、版本快照、24 小时覆盖与提交都在 service 层，
API 路由只做参数解析与响应包装。

两条业务规则：
- BR-19：文字反馈 0–500 字；敏感词命中时拒绝并回传命中词，供前端高亮。
- BR-20：问题标签只能取 `schemas.feedback.ALLOWED_TAGS` 预设集合。

24 小时覆盖：同一游客对同一行程在 24 小时内重复提交，更新原记录而不是新增，
避免重复计分；超过窗口后允许保留一条新的历史反馈。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import BusinessError, ErrorCode, FieldError
from app.models.feedback import ItineraryFeedback
from app.models.itinerary import Itinerary
from app.models.tourist import Tourist
from app.schemas.feedback import ALLOWED_TAGS, MAX_COMMENT_LEN, FeedbackIn
from app.services.strategy_service import StrategyService

# 演示用敏感词表：课程项目不接内容审核网关，先在服务端做最小子集拦截。
# 命中采用子串匹配，命中词通过错误 details 回传，前端据此高亮。
SENSITIVE_WORDS: tuple[str, ...] = (
    "赌博",
    "诈骗",
    "色情",
    "暴力",
    "枪支",
    "毒品",
    "传销",
    "反动",
)

# 同一行程同一游客重复提交的覆盖窗口。
UPSERT_WINDOW = timedelta(hours=24)


def find_sensitive_words(text: str) -> list[str]:
    """返回文本中命中的敏感词（去重、保持词表顺序）。"""
    if not text:
        return []
    hits: list[str] = []
    for word in SENSITIVE_WORDS:
        if word in text and word not in hits:
            hits.append(word)
    return hits


def _as_utc(value: datetime | None) -> datetime | None:
    """SQLite 的 DateTime(timezone=True) 读回可能是 naive，统一按 UTC 解释。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_tags(tags: list[str]) -> None:
    for tag in tags:
        if tag not in ALLOWED_TAGS:
            raise BusinessError(
                ErrorCode.PARAM_INVALID,
                message=f"非法反馈标签：{tag}",
                details=[FieldError("tags", f"标签必须来自预设集合：{'、'.join(ALLOWED_TAGS)}")],
            )


def submit_feedback(
    session: Session,
    itinerary: Itinerary,
    tourist: Tourist,
    payload: FeedbackIn,
) -> tuple[ItineraryFeedback, bool]:
    """写入或覆盖一条反馈。返回 (反馈记录, 是否为覆盖更新)。"""
    comment = payload.comment or ""
    if len(comment) > MAX_COMMENT_LEN:
        raise BusinessError(
            ErrorCode.PARAM_INVALID,
            message=f"文字反馈不能超过 {MAX_COMMENT_LEN} 字",
            details=[FieldError("comment", f"当前 {len(comment)} 字，上限 {MAX_COMMENT_LEN} 字")],
        )

    hits = find_sensitive_words(comment)
    if hits:
        raise BusinessError(
            ErrorCode.PARAM_INVALID,
            message="评论包含敏感词，请修改后再提交",
            details=[FieldError("comment", f"命中敏感词：{'、'.join(hits)}")],
        )

    _validate_tags(payload.tags)

    # 快照当前生效的策略参数版本（无任何版本时为 0，仍落库以保证关联完整）。
    strategy_version = StrategyService(session).current().version

    now = datetime.now(UTC)
    existing = session.scalar(
        select(ItineraryFeedback)
        .where(
            ItineraryFeedback.itinerary_id == itinerary.id,
            ItineraryFeedback.tourist_id == tourist.id,
        )
        .order_by(ItineraryFeedback.updated_at.desc())
    )

    if existing is not None:
        updated_at = _as_utc(existing.updated_at)
        if updated_at is not None and now - updated_at <= UPSERT_WINDOW:
            existing.rating = payload.rating
            existing.tags_json = json.dumps(payload.tags, ensure_ascii=False)
            existing.comment = comment
            existing.strategy_version = strategy_version
            existing.updated_at = now
            session.commit()
            return existing, True

    feedback = ItineraryFeedback(
        itinerary_id=itinerary.id,
        tourist_id=tourist.id,
        strategy_version=strategy_version,
        rating=payload.rating,
        tags_json=json.dumps(payload.tags, ensure_ascii=False),
        comment=comment,
        created_at=now,
        updated_at=now,
    )
    session.add(feedback)
    session.commit()
    return feedback, False


__all__ = ["SENSITIVE_WORDS", "UPSERT_WINDOW", "find_sensitive_words", "submit_feedback"]
