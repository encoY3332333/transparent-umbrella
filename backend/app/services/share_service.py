"""分享链接服务（Issue #10）。

签名与过期校验复用 `app.core.security` 的 HMAC 实现；
本模块只负责把 token 组装成分享路径，并保留可替换的 service 边界。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.config import Settings
from app.core.security import sign_share_token, verify_share_token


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
