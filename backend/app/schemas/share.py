"""收藏与分享的请求/响应模型（Issue #10 / UC-06）。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.schemas.itinerary import ItineraryOut


def _camel() -> ConfigDict:
    return ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )


class SaveItineraryIn(BaseModel):
    """保存时可选命名；不传则保留生成时的标题。"""

    model_config = _camel()

    name: str | None = Field(default=None, max_length=120)


class ShareLinkOut(BaseModel):
    """分享链接响应；`shareUrl` 是给页面直接复制的绝对地址。"""

    model_config = _camel()

    token: str
    share_url: str
    expires_at: datetime


class ShareItineraryOut(ItineraryOut):
    """只读分享视图。

    故意继承 ItineraryOut 而不是直接返回 `Itinerary`：ItineraryOut 本来就不含
    手机号、真实姓名等游客字段；单独成类是为了把「公开分享」的契约钉死，
    以后给 ItineraryOut 加游客字段时不会顺带泄露到分享链接。
    """
