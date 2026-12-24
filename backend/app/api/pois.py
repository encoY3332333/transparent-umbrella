"""景点候选接口（Issue #5 / 演示友好补充）。

前端「必去 / 必避」如果只能手填 POI id，演示时没人知道 205 是哪。
这里把当前城市的景点列出来，页面据此提供勾选或提示。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from fastapi import APIRouter, Query

from app.core.deps import DbDep
from app.schemas.common import ApiResponse
from app.services.poi_repository import PoiRepository, available_cities

router = APIRouter(tags=["poi"])


class PoiBrief(BaseModel):
    id: int
    name: str
    category: str
    price: float
    city: str = Field(description="景点所属城市（原始写法）")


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
    items = [
        PoiBrief(id=p.id, name=p.name, category=p.category, price=p.price, city=p.city)
        for p in sorted(pois, key=lambda p: (p.category, p.id))
    ]
    return ApiResponse.ok(
        PoiListOut(
            city=city,
            total=len(items),
            items=items,
            available_cities=available_cities(),
        )
    )
