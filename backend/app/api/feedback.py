"""行程反馈接口（Issue #11 / UC-07，契约见 docs/api.md 第 8 节）。

- `GET  /api/feedback/tags`            公开，返回预设问题标签；
- `POST /api/itineraries/{id}/feedback` 需登录，提交/覆盖反馈并快照策略版本。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.itineraries import _load
from app.core.deps import CurrentTouristDep, DbDep
from app.core.errors import BusinessError, ErrorCode
from app.schemas.common import ApiResponse
from app.schemas.feedback import ALLOWED_TAGS, FeedbackIn, FeedbackSubmitOut
from app.services.feedback_service import submit_feedback

router = APIRouter(tags=["feedback"])


@router.get("/feedback/tags", summary="反馈预设标签（公开）")
def list_feedback_tags() -> ApiResponse[list[str]]:
    return ApiResponse.ok(list(ALLOWED_TAGS))


@router.post(
    "/itineraries/{itinerary_id}/feedback",
    summary="提交行程反馈（1–5 星 + 标签 + 文字）",
)
def submit_itinerary_feedback(
    itinerary_id: int,
    payload: FeedbackIn,
    session: DbDep,
    tourist: CurrentTouristDep,
) -> ApiResponse[FeedbackSubmitOut]:
    rows = _load(session, [itinerary_id])
    if not rows:
        raise BusinessError(ErrorCode.NOT_FOUND, message="行程不存在或已被删除")

    feedback, updated = submit_feedback(session, rows[0], tourist, payload)
    return ApiResponse.ok(
        FeedbackSubmitOut(
            id=feedback.id,
            strategy_version=feedback.strategy_version,
            updated=updated,
        )
    )


__all__ = ["router"]
