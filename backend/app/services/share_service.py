"""分享链接服务（Issue #10）。

签名与过期校验复用 `app.core.security` 的 HMAC 实现；
本模块只负责把 token 组装成分享路径，并保留可替换的 service 边界。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessError, ErrorCode
from app.core.security import sign_share_token, verify_share_token
from app.models.feedback import ItineraryFeedback
from app.models.itinerary import Itinerary
from app.models.tourist import Tourist

MAX_SAVED_ITINERARIES = 50


@dataclass(frozen=True)
class ShareLink:
    """分享链接的领域对象；`path` 直接给页面/二维码使用。"""

    itinerary_id: int
    token: str
    expires_at: datetime

    @property
    def path(self) -> str:
        return f"/share/{self.token}"


class ShareService:
    """生成与校验只读分享链接。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def create_link(
        self,
        itinerary_id: int,
        *,
        now: datetime | None = None,
    ) -> ShareLink:
        token, expires_at = sign_share_token(itinerary_id, self._settings, now=now)
        return ShareLink(itinerary_id=itinerary_id, token=token, expires_at=expires_at)

    def resolve(self, token: str, *, now: datetime | None = None) -> int:
        return verify_share_token(token, self._settings, now=now)

    def save(
        self,
        session: Session,
        itinerary: Itinerary,
        tourist: Tourist,
        *,
        name: str | None = None,
    ) -> Itinerary:
        """认领/改名/上限检查与提交都在 service 层完成（SDD 7.2）。"""
        if itinerary.tourist_id is not None and itinerary.tourist_id != tourist.id:
            raise BusinessError(ErrorCode.FORBIDDEN, message="无权保存他人的行程")

        if itinerary.tourist_id != tourist.id:
            saved = session.scalar(
                select(func.count())
                .select_from(Itinerary)
                .where(Itinerary.tourist_id == tourist.id)
            )
            if int(saved or 0) >= MAX_SAVED_ITINERARIES:
                raise BusinessError(
                    ErrorCode.CONFLICT,
                    message=f"最多保存 {MAX_SAVED_ITINERARIES} 份行程，请先删除最早的一份",
                )

        itinerary.tourist_id = tourist.id
        if name:
            itinerary.title = name
        session.commit()
        return itinerary

    def delete(
        self,
        session: Session,
        itinerary: Itinerary,
        tourist: Tourist,
    ) -> None:
        """从「我的行程」里删除一套行程（收藏的对称操作）。

        只删自己的东西：别人保存过的行程一律 403，不给出「这条存在但那不是你的」
        以外的信息。行程下的每天、每个活动、以及历史反馈都随之删除——SQLite 默认
        不打开 `PRAGMA foreign_keys`，光靠 `ondelete=CASCADE` 不保险，所以这里显式
        按依赖顺序删，保证删完不在库里留下孤儿行。
        """
        if itinerary.tourist_id is None:
            raise BusinessError(
                ErrorCode.FORBIDDEN, message="这套行程还没有保存到「我的行程」，无法删除"
            )
        if itinerary.tourist_id != tourist.id:
            raise BusinessError(ErrorCode.FORBIDDEN, message="无权删除他人的行程")

        session.execute(
            delete(ItineraryFeedback).where(ItineraryFeedback.itinerary_id == itinerary.id)
        )
        for day in list(itinerary.day_plans):
            for activity in list(day.activities):
                session.delete(activity)
            session.delete(day)
        session.delete(itinerary)
        session.commit()
