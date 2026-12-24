"""景点候选接口（Issue #5 / 演示友好补充）。

两个用途：

- 「必去 / 必避」提示：早期只返回 id/名称/类别/价格，页面据此提示用户填什么；
- 「地图选点」页（`/explore`）：需要坐标、开放时间、门票、标签、建议时长与一句介绍，
  才能在地图上打点、点开看详情、勾选后直接生成行程。

展示口径统一走 `services/poi_catalog`，接口与页面共用一份，避免两处各拼一套。
"""

from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from fastapi import APIRouter, Query

from app.core.deps import DbDep
from app.schemas.common import ApiResponse
from app.services import custom_poi_service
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
    custom: bool = Field(default=False, description="是否用户在页面上自己添加的景点")


class PoiListOut(BaseModel):
    city: str
    total: int
    items: list[PoiBrief]
    available_cities: list[str] = Field(
        description="演示数据覆盖的城市；`items` 为空时前端可直接提示可选项"
    )


class CustomPoiIn(BaseModel):
    """用户在地图上添加景点（坐标为地图点击位置）。

    入参同时接受 camelCase 与 snake_case：页面里写的是 `openTime`，
    接口文档里写的是 `open_time`，两边都别猜错。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    city: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=40)
    category: str = Field(default="INDOOR", description="INDOOR / OUTDOOR")
    lat: float
    lng: float
    price: float = Field(default=0.0, ge=0)
    duration_minutes: int = Field(default=90, ge=30, le=480)
    open_time: str = Field(default="09:00")
    close_time: str = Field(default="18:00")
    tags: list[str] = Field(default_factory=list)
    intro: str = Field(default="", max_length=200)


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


@router.post(
    "/pois/custom",
    response_model=ApiResponse[PoiBrief],
    summary="添加一个自己的景点（地图选点页）",
)
def create_custom_poi(payload: CustomPoiIn, session: DbDep) -> ApiResponse[PoiBrief]:
    row = custom_poi_service.create_custom_poi(
        session,
        city=payload.city,
        name=payload.name,
        category=payload.category,
        lat=payload.lat,
        lng=payload.lng,
        price=payload.price,
        duration_minutes=payload.duration_minutes,
        open_time=payload.open_time,
        close_time=payload.close_time,
        tags=payload.tags,
        intro=payload.intro,
    )
    pois = [
        poi
        for poi in PoiRepository().read_pois(session, payload.city)
        if poi.id == row.poi_id
    ]
    card = poi_card(pois[0]) if pois else poi_card_dict_from_row(row)
    return ApiResponse.ok(PoiBrief(**card))


@router.delete(
    "/pois/custom/{poi_id}",
    response_model=ApiResponse[dict[str, int]],
    summary="删除自己添加的景点",
)
def delete_custom_poi(poi_id: int, session: DbDep) -> ApiResponse[dict[str, int]]:
    custom_poi_service.delete_custom_poi(session, poi_id)
    return ApiResponse.ok({"id": poi_id})


def poi_card_dict_from_row(row: object) -> dict[str, object]:
    """兜底：读回候选池失败时，直接用刚写进去的行拼卡片（字段口径一致）。"""
    from app.engine.selector import Poi

    tags_json = getattr(row, "tags_json", "[]") or "[]"
    try:
        tags = tuple(json.loads(tags_json))
    except (TypeError, ValueError):
        tags = ()
    poi = Poi(
        id=getattr(row, "poi_id"),
        name=getattr(row, "name"),
        city=getattr(row, "city"),
        category=getattr(row, "category"),
        lat=float(getattr(row, "lat")),
        lng=float(getattr(row, "lng")),
        open_time=getattr(row, "open_time"),
        close_time=getattr(row, "close_time"),
        price=float(getattr(row, "price")),
        capacity=500,
        tags=tuple(str(tag) for tag in tags),
        status="PUBLISHED",
        duration_minutes=int(getattr(row, "duration_minutes")),
        intro=getattr(row, "intro"),
    )
    return poi_card(poi)
