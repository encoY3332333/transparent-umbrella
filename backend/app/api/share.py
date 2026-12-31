"""收藏、分享与日历导出接口（Issue #10 / UC-06）。"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.itineraries import _load, _to_out
from app.core.config import get_settings
from app.core.deps import CurrentTouristDep, DbDep, OptionalTouristDep
from app.core.errors import BusinessError, ErrorCode
from app.core.security import TokenError
from app.models.itinerary import Itinerary
from app.schemas.common import ApiResponse
from app.schemas.itinerary import ItineraryOut
from app.schemas.share import SaveItineraryIn, ShareItineraryOut, ShareLinkOut
from app.services.export_service import ExportService, IcsActivity, IcsExport
from app.services.share_service import ShareService

router = APIRouter(tags=["share"])

# Windows 不自带 IANA 时区库，未装 tzdata 包时 ZoneInfo("Asia/Shanghai") 会抛
# ZoneInfoNotFoundError 并让整个应用在导入阶段挂掉；这里退回固定 UTC+8
# （中国不实行夏令时，两者等价），保证免安装包与任意开发机都能正常启动。
# 类型先声明成 tzinfo：两个分支一个是 ZoneInfo、一个是 timezone，
# 不声明的话 mypy 会把变量定型成 ZoneInfo 再报赋值不兼容。
CST: tzinfo
try:
    CST = ZoneInfo("Asia/Shanghai")
except (ZoneInfoNotFoundError, KeyError, OSError):
    CST = timezone(timedelta(hours=8), name="Asia/Shanghai")


def _get_itinerary(session: Session, itinerary_id: int) -> Itinerary:
    rows = _load(session, [itinerary_id])
    if not rows:
        raise BusinessError(ErrorCode.NOT_FOUND, message="行程不存在或已被删除")
    return rows[0]


def _assert_can_view(itinerary: Itinerary, tourist: Any) -> None:
    """已保存的行程只允许本人查看；匿名生成（tourist_id=None）仍可公开分享。"""
    if itinerary.tourist_id is not None and (tourist is None or tourist.id != itinerary.tourist_id):
        raise BusinessError(ErrorCode.FORBIDDEN, message="无权查看该行程")


@router.get(
    "/itineraries",
    response_model=ApiResponse[list[ItineraryOut]],
    summary="我的行程列表",
)
def list_itineraries(tourist: CurrentTouristDep, session: DbDep) -> ApiResponse[list[ItineraryOut]]:
    stmt = (
        select(Itinerary)
        .where(Itinerary.tourist_id == tourist.id)
        .order_by(Itinerary.updated_at.desc())
    )
    rows = list(session.execute(stmt).scalars().all())
    return ApiResponse.ok([_to_out(row, []) for row in rows])


@router.post(
    "/itineraries/{itinerary_id}/save",
    response_model=ApiResponse[ItineraryOut],
    summary="保存行程到我的行程",
)
def save_itinerary(
    itinerary_id: int,
    tourist: CurrentTouristDep,
    session: DbDep,
    payload: SaveItineraryIn | None = None,
) -> ApiResponse[ItineraryOut]:
    itinerary = _get_itinerary(session, itinerary_id)
    ShareService(get_settings()).save(
        session,
        itinerary,
        tourist,
        name=payload.name if payload is not None else None,
    )
    return ApiResponse.ok(_to_out(_get_itinerary(session, itinerary_id), []))


@router.delete(
    "/itineraries/{itinerary_id}",
    response_model=ApiResponse[dict[str, int]],
    summary="从我的行程里删除一套行程",
)
def delete_itinerary(
    itinerary_id: int,
    tourist: CurrentTouristDep,
    session: DbDep,
) -> ApiResponse[dict[str, int]]:
    """删除自己保存过的行程；未保存的行程（tourist_id 为空）不允许从这里删。"""
    itinerary = _get_itinerary(session, itinerary_id)
    ShareService(get_settings()).delete(session, itinerary, tourist)
    return ApiResponse.ok({"deleted": itinerary_id})


@router.post(
    "/itineraries/{itinerary_id}/share",
    response_model=ApiResponse[ShareLinkOut],
    summary="生成只读分享链接",
)
def share_itinerary(
    itinerary_id: int,
    request: Request,
    tourist: OptionalTouristDep,
    session: DbDep,
) -> ApiResponse[ShareLinkOut]:
    itinerary = _get_itinerary(session, itinerary_id)
    _assert_can_view(itinerary, tourist)
    link = ShareService(get_settings()).create_link(itinerary_id)
    base = str(request.base_url).rstrip("/")
    return ApiResponse.ok(
        ShareLinkOut(
            token=link.token,
            share_url=f"{base}{link.path}",
            expires_at=link.expires_at,
        )
    )


@router.get(
    "/share/{token}",
    response_model=ApiResponse[ShareItineraryOut],
    summary="只读访问分享的行程",
)
def read_shared_itinerary(token: str, session: DbDep) -> ApiResponse[ShareItineraryOut]:
    try:
        itinerary_id = ShareService(get_settings()).resolve(token)
    except TokenError as exc:
        raise BusinessError(ErrorCode.SHARE_TOKEN_INVALID) from exc
    itinerary = _get_itinerary(session, itinerary_id)
    out = _to_out(itinerary, [])
    return ApiResponse.ok(ShareItineraryOut(**out.model_dump()))


@router.get(
    "/itineraries/{itinerary_id}/ics",
    summary="导出 .ics 日历文件",
)
def export_ics(
    itinerary_id: int,
    tourist: OptionalTouristDep,
    session: DbDep,
) -> Response:
    itinerary = _get_itinerary(session, itinerary_id)
    _assert_can_view(itinerary, tourist)
    ics = ExportService().to_ics(_to_ics_export(itinerary))
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="itinerary-{itinerary.id}.ics"',
        },
    )


def _to_ics_export(itinerary: Itinerary) -> IcsExport:
    activities: list[IcsActivity] = []
    for day in itinerary.day_plans:
        midnight = datetime.combine(day.day_date, time(0), tzinfo=CST)
        for activity in day.activities:
            start = midnight + timedelta(minutes=activity.start_minute)
            end = midnight + timedelta(minutes=activity.end_minute)
            activities.append(
                IcsActivity(
                    title=activity.poi_name,
                    start=start,
                    end=end,
                    description=f"{activity.category} · ¥{activity.price:.0f}",
                    uid=f"itinerary-{itinerary.id}-activity-{activity.id}@smarttrip",
                )
            )
    return IcsExport(itinerary_id=itinerary.id, title=itinerary.title, activities=activities)
