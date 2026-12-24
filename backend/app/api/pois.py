"""景点候选接口（Issue #5 / 演示友好补充）。

两个用途：

- 「必去 / 必避」提示：早期只返回 id/名称/类别/价格，页面据此提示用户填什么；
- 「地图选点」页（`/explore`）：需要坐标、开放时间、门票、标签、建议时长与一句介绍，
  才能在地图上打点、点开看详情、勾选后直接生成行程。

展示口径统一走 `services/poi_catalog`，接口与页面共用一份，避免两处各拼一套。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from fastapi import APIRouter, Query

from app.core.deps import DbDep
from app.schemas.common import ApiResponse
from app.services.poi_catalog import poi_card
from app.services.poi_repository import PoiRepository, available_cities

router = APIRouter(tags=["poi"])


class PoiBrief(BaseModel):
    id: int
    name: str
    category: str
    price: float
    city: str = Field(description="景点所属城市（原始写法）")

    # 以下为地图页新增字段，早期客户端忽略即可（只增不改）
    category_label: str = Field(default="", description="类别中文名：室内 / 户外")
    free: bool = Field(default=False, description="是否免门票")
    open_time: str = Field(default="", description="开放时间 HH:MM")
    close_time: str = Field(default="", description="关闭时间 HH:MM")
    lat: float = Field(default=0.0, description="纬度")
    lng: float = Field(default=0.0, description="经度")
    tags: list[str] = Field(default_factory=list, description="偏好标签")
    duration_minutes: int = Field(default=0, description="建议游览时长（分钟）")
    intro: str = Field(default="", description="一句话介绍（演示数据口径）")


class PoiListOut(BaseModel):
    city: str
    total: int
    items: list[PoiBrief]
    available_cities: list[str] = Field(
        description="演示数据覆盖的城市；`items` 为空时前端可直接提示可选项"
    )


@router.get("/pois", response_model=ApiResponse[PoiListOut], summary="按城市列出可选景点")
def list_pois(
    session: DbDep,
    city: str = Query(min_length=1, max_length=64, description="城市名，支持「西安市」写法"),
) -> ApiResponse[PoiListOut]:
    pois = PoiRepository().read_pois(session, city)
    items = [PoiBrief(**poi_card(p)) for p in sorted(pois, key=lambda p: (p.category, p.id))]
    return ApiResponse.ok(
        PoiListOut(
            city=city,
            total=len(items),
            items=items,
            available_cities=available_cities(),
        )
    )
