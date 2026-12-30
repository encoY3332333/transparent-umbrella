"""后台 POI 维护接口（Issue #12 / UC-08 / docs/api.md 9.1–9.4）。

当前演示环境的景点数据仍在 seed + 覆盖层，后台写操作只改覆盖层；
`PoiRepository` 会把覆盖层合并进前台候选池。鉴权沿用现有后台策略接口的
演示口径：未接入管理员角色前，操作人取 `ADMIN_INIT_USERNAME`。
"""

from __future__ import annotations

from fastapi import APIRouter, File, Query, UploadFile

from app.core.deps import DbDep, SettingsDep
from app.core.errors import BusinessError, ErrorCode, FieldError
from app.schemas.common import ApiResponse
from app.schemas.poi_admin import (
    PoiAdminIn,
    PoiAdminListOut,
    PoiAdminOut,
    PoiAuditOut,
    PoiImportOut,
    PoiStatusIn,
)
from app.services.poi_admin_service import PoiAdminService

router = APIRouter(prefix="/admin/pois", tags=["admin-poi"])


@router.get("", response_model=ApiResponse[PoiAdminListOut], summary="后台 POI 列表")
def list_pois(
    session: DbDep,
    city: str | None = Query(default=None),
    status: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    category: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
) -> ApiResponse[PoiAdminListOut]:
    data = PoiAdminService().list_pois(
        session,
        city=city,
        keyword=keyword,
        status=status,
        category=category,
        page=page,
        size=size,
    )
    return ApiResponse.ok(
        PoiAdminListOut(
            page=data["page"],
            size=data["size"],
            total=data["total"],
            items=[PoiAdminOut.model_validate(item) for item in data["items"]],
        )
    )


@router.get("/audit", response_model=ApiResponse[list[PoiAuditOut]], summary="POI 变更日志")
def list_audit(
    session: DbDep,
    poi_id: int | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
) -> ApiResponse[list[PoiAuditOut]]:
    rows = PoiAdminService().list_audit(session, poi_id=poi_id, limit=limit)
    return ApiResponse.ok([PoiAuditOut.model_validate(row) for row in rows])


@router.post(
    "/import",
    response_model=ApiResponse[PoiImportOut],
    summary="批量导入 POI（CSV）",
)
async def import_pois(
    session: DbDep,
    settings: SettingsDep,
    file: UploadFile = File(...),
) -> ApiResponse[PoiImportOut]:
    try:
        text = (await file.read()).decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BusinessError(
            code=ErrorCode.PARAM_INVALID,
            message="CSV 文件须为 UTF-8 编码",
            details=[FieldError("file", "CSV 文件须为 UTF-8 编码")],
        ) from exc
    result = PoiAdminService().import_csv(session, text, operator=settings.admin_init_username)
    return ApiResponse.ok(PoiImportOut.model_validate(result))


@router.get("/{poi_id}", response_model=ApiResponse[PoiAdminOut], summary="后台 POI 详情")
def get_poi(poi_id: int, session: DbDep) -> ApiResponse[PoiAdminOut]:
    data = PoiAdminService().get_poi(session, poi_id)
    return ApiResponse.ok(PoiAdminOut.model_validate(data))


@router.post("", response_model=ApiResponse[PoiAdminOut], status_code=201, summary="新增 POI")
def create_poi(
    payload: PoiAdminIn, session: DbDep, settings: SettingsDep
) -> ApiResponse[PoiAdminOut]:
    data = PoiAdminService().create_poi(
        session, payload.model_dump(), operator=settings.admin_init_username
    )
    return ApiResponse.ok(PoiAdminOut.model_validate(data))


@router.put("/{poi_id}", response_model=ApiResponse[PoiAdminOut], summary="修改 POI")
def update_poi(
    poi_id: int, payload: PoiAdminIn, session: DbDep, settings: SettingsDep
) -> ApiResponse[PoiAdminOut]:
    data = PoiAdminService().update_poi(
        session, poi_id, payload.model_dump(), operator=settings.admin_init_username
    )
    return ApiResponse.ok(PoiAdminOut.model_validate(data))


@router.patch("/{poi_id}/status", response_model=ApiResponse[PoiAdminOut], summary="发布/下架 POI")
@router.put("/{poi_id}/status", response_model=ApiResponse[PoiAdminOut], include_in_schema=False)
def set_status(
    poi_id: int, payload: PoiStatusIn, session: DbDep, settings: SettingsDep
) -> ApiResponse[PoiAdminOut]:
    data = PoiAdminService().set_status(
        session, poi_id, payload.status, operator=settings.admin_init_username
    )
    return ApiResponse.ok(PoiAdminOut.model_validate(data))


__all__ = ["router"]
