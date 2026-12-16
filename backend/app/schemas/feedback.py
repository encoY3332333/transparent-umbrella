"""反馈接口的请求/响应模型（Issue #11 / UC-07，契约见 docs/api.md 第 8 节）。

预设标签以 `docs/api.md` 8.2 的 `GET /api/feedback/tags` 为准；Issue 正文里
更早的 BR-20 分类名（排程不合理/时间冲突等）是同一组问题的草稿表述，落地时
统一到已入库的接口契约，避免前端与文档各说一套。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 与 docs/api.md 8.2 完全一致，顺序即前端多选展示顺序。
ALLOWED_TAGS: tuple[str, ...] = (
    "行程太赶",
    "行程太松",
    "推荐不准确",
    "预算估算偏差大",
    "交通衔接不合理",
    "其他",
)

MAX_TAGS = 5
MAX_COMMENT_LEN = 500


class FeedbackIn(BaseModel):
    """提交反馈请求体。rating 必填 1–5；tags 0–5 个且必须来自预设集合。"""

    model_config = ConfigDict(populate_by_name=True)

    rating: int = Field(..., ge=1, le=5, description="满意度评分，1–5 星，必填")
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)
    comment: str = Field(default="", max_length=MAX_COMMENT_LEN)

    @field_validator("tags")
    @classmethod
    def _validate_tags(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in value:
            tag = (raw or "").strip()
            if not tag:
                continue
            if tag not in ALLOWED_TAGS:
                raise ValueError(f"非法反馈标签：{tag}")
            if tag not in cleaned:
                cleaned.append(tag)
        if len(cleaned) > MAX_TAGS:
            raise ValueError(f"反馈标签最多选择 {MAX_TAGS} 个")
        return cleaned

    @field_validator("comment")
    @classmethod
    def _strip_comment(cls, value: str) -> str:
        return (value or "").strip()


class FeedbackSubmitOut(BaseModel):
    """提交成功响应，字段对齐 docs/api.md 8.1。"""

    model_config = ConfigDict(populate_by_name=True)

    id: int
    strategy_version: int = Field(serialization_alias="strategyVersion")
    # 24 小时内重复提交为覆盖更新时为 true，前端可据此提示「已更新」而非「已提交」。
    updated: bool = False


class FeedbackTagsOut(BaseModel):
    """预设标签响应（公开接口）。"""

    model_config = ConfigDict(populate_by_name=True)

    tags: list[str] = Field(default_factory=lambda: list(ALLOWED_TAGS))


# 供类型检查 / 前端约定引用的标签字面量。
FeedbackTag = Literal[
    "行程太赶",
    "行程太松",
    "推荐不准确",
    "预算估算偏差大",
    "交通衔接不合理",
    "其他",
]

__all__ = [
    "ALLOWED_TAGS",
    "MAX_COMMENT_LEN",
    "MAX_TAGS",
    "FeedbackIn",
    "FeedbackSubmitOut",
    "FeedbackTag",
    "FeedbackTagsOut",
]
