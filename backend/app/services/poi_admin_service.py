"""POI 后台维护（Issue #12 / UC-08）。

基础景点仍在 `seed/pois.json`，后台修改通过 `PoiAdminRecord` 覆盖层保存；
前台 `PoiRepository` 合并两层后只把 PUBLISHED 的景点交给排程。
这样不需要把 511 条演示数据搬迁到数据库，也不会把后台覆盖丢掉。
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessError, ErrorCode, FieldError
from app.models.poi_admin import ADMIN_POI_ID_BASE, PoiAdminRecord, PoiAuditLog
from app.schemas.poi_admin import PoiAdminIn
from app.services.poi_repository import normalize_city

SEED_PATH = Path(__file__).resolve().parents[1] / "seed" / "pois.json"
STATUSES = {"DRAFT", "PUBLISHED", "INACTIVE"}
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_AUDIT_RETENTION_DAYS = 180


def _fail(field: str, reason: str) -> BusinessError:
    return BusinessError(
        code=ErrorCode.PARAM_INVALID,
        message=reason,
        details=[FieldError(field, reason)],
    )


@lru_cache(maxsize=1)
def seed_rows() -> tuple[dict[str, Any], ...]:
    """seed JSON 的只读快照（按城市/id 查询，不被后台修改污染）。"""
    try:
        raw = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # pragma: no cover - 仓库文件损坏才会到此
        raise RuntimeError(f"无法读取 seed/pois.json: {exc}") from exc
    if not isinstance(raw, list):
        raise RuntimeError("seed/pois.json 顶层必须是数组")
    rows: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "id": int(item.get("id", 0)),
                "name": str(item.get("name", "")),
                "city": str(item.get("city", "")),
                "category": str(item.get("category", "INDOOR")),
                "lat": float(item.get("lat") or 0.0),
                "lng": float(item.get("lng") or item.get("lon") or 0.0),
                "open_time": str(item.get("openTime", "09:00")),
                "close_time": str(item.get("closeTime", "18:00")),
                "cross_midnight": bool(item.get("crossMidnight", False)),
                "price": float(item.get("price") or 0.0),
                "capacity": int(item.get("capacity") or 0),
                "tags": [str(tag) for tag in (item.get("tags") or [])],
                "status": str(item.get("status", "PUBLISHED")),
                "source": "SEED",
                "import_batch": "",
                "updated_at": None,
            }
        )
    return tuple(rows)


def _record_dict(row: PoiAdminRecord) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "city": row.city,
        "category": row.category,
        "lat": float(row.lat),
        "lng": float(row.lng),
        "open_time": row.open_time,
        "close_time": row.close_time,
        "cross_midnight": bool(row.cross_midnight),
        "price": float(row.price),
        "capacity": int(row.capacity),
        "tags": _json_list(row.tags_json),
        "status": row.status,
        "source": "SEED" if row.id < ADMIN_POI_ID_BASE else "ADMIN",
        "import_batch": row.import_batch or "",
        "updated_at": row.updated_at,
    }


def _json_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed if str(item).strip()]


def _admin_records(session: Session) -> list[PoiAdminRecord]:
    try:
        return list(session.execute(select(PoiAdminRecord)).scalars().all())
    except Exception:
        session.rollback()
        return []


def effective_pois(session: Session) -> list[dict[str, Any]]:
    """seed 与后台覆盖合并后的完整列表（含非 PUBLISHED）。"""
    merged: dict[int, dict[str, Any]] = {int(row["id"]): dict(row) for row in seed_rows()}
    for row in _admin_records(session):
        merged[row.id] = _record_dict(row)
    return sorted(merged.values(), key=lambda item: (str(item["city"]), int(item["id"])))


class PoiAdminService:
    def validate_poi(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """跨字段校验；字段类型/范围的单字段约束由 Pydantic schema 负责。"""
        name = str(payload.get("name", "")).strip()
        city = str(payload.get("city", "")).strip()
        if not name:
            raise _fail("name", "景点名称不能为空")
        if not city:
            raise _fail("city", "所属城市不能为空")
        category = str(payload.get("category", "INDOOR")).upper()
        if category not in {"INDOOR", "OUTDOOR"}:
            raise _fail("category", "类别只能是 INDOOR 或 OUTDOOR")
        lat, lng = float(payload.get("lat", 0.0)), float(payload.get("lng", 0.0))
        if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
            raise _fail("lat", "经纬度超出地图范围")
        price = float(payload.get("price", 0.0))
        if price < 0:
            raise _fail("price", "门票价格不能为负数")
        capacity = int(payload.get("capacity", 0))
        if not (1 <= capacity <= 200_000):
            raise _fail("capacity", "承载量须在 1 到 200000 之间")
        open_time = str(payload.get("open_time", "")).strip()
        close_time = str(payload.get("close_time", "")).strip()
        if not _TIME_RE.match(open_time):
            raise _fail("openTime", "开放时间格式应为 HH:MM")
        if not _TIME_RE.match(close_time):
            raise _fail("closeTime", "关闭时间格式应为 HH:MM")
        if close_time <= open_time and not bool(payload.get("cross_midnight", False)):
            raise _fail("crossMidnight", "跨天营业时请勾选 crossMidnight")
        status = str(payload.get("status", "DRAFT")).upper()
        if status not in STATUSES:
            raise _fail("status", "状态只能是 DRAFT / PUBLISHED / INACTIVE")
        return {
            "name": name,
            "city": city,
            "category": category,
            "lat": lat,
            "lng": lng,
            "open_time": open_time,
            "close_time": close_time,
            "cross_midnight": bool(payload.get("cross_midnight", False)),
            "price": price,
            "capacity": capacity,
            "tags": [str(tag).strip() for tag in payload.get("tags", []) if str(tag).strip()],
            "status": status,
        }

    def _merged(self, session: Session) -> dict[int, dict[str, Any]]:
        return {int(item["id"]): item for item in effective_pois(session)}

    @staticmethod
    def _new_id(session: Session) -> int:
        # 批量导入时前一行尚未 commit，autoflush 可能是关闭的；先 flush
        # 才能看到刚分配的 id，否则 500 行会全部拿到 600001。
        session.flush()
        ids = list(
            session.execute(
                select(PoiAdminRecord.id).where(PoiAdminRecord.id >= ADMIN_POI_ID_BASE)
            ).scalars()
        )
        return max([ADMIN_POI_ID_BASE, *ids]) + 1

    def _audit(
        self,
        session: Session,
        poi_id: int,
        action: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        operator: str,
    ) -> None:
        session.add(
            PoiAuditLog(
                poi_id=poi_id,
                action=action,
                before_json=json.dumps(before or {}, ensure_ascii=False, default=str),
                after_json=json.dumps(after or {}, ensure_ascii=False, default=str),
                operator=operator,
            )
        )

    def _save_record(
        self,
        session: Session,
        poi_id: int,
        payload: dict[str, Any],
        operator: str,
        import_batch: str = "",
    ) -> PoiAdminRecord:
        row = session.get(PoiAdminRecord, poi_id)
        if row is None:
            row = PoiAdminRecord(
                id=poi_id, created_at=datetime.now(UTC), updated_at=datetime.now(UTC)
            )
        row.name = payload["name"]
        row.city = payload["city"]
        row.category = payload["category"]
        row.lat = payload["lat"]
        row.lng = payload["lng"]
        row.open_time = payload["open_time"]
        row.close_time = payload["close_time"]
        row.cross_midnight = payload["cross_midnight"]
        row.price = payload["price"]
        row.capacity = payload["capacity"]
        row.tags_json = json.dumps(payload["tags"], ensure_ascii=False)
        row.status = payload["status"]
        row.import_batch = import_batch
        row.updated_by = operator
        row.updated_at = datetime.now(UTC)
        session.add(row)
        return row

    def list_pois(
        self,
        session: Session,
        *,
        city: str | None = None,
        keyword: str | None = None,
        status: str | None = None,
        category: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> dict[str, Any]:
        items = effective_pois(session)
        if city:
            target = normalize_city(city)
            items = [item for item in items if normalize_city(str(item["city"])) == target]
        if status:
            items = [item for item in items if str(item["status"]).upper() == status.upper()]
        if category:
            items = [item for item in items if str(item["category"]).upper() == category.upper()]
        if keyword:
            needle = keyword.strip().casefold()
            items = [
                item
                for item in items
                if needle in str(item["name"]).casefold() or needle in str(item["city"]).casefold()
            ]
        size = max(1, min(int(size), 100))
        page = max(1, int(page))
        total = len(items)
        start = (page - 1) * size
        return {"page": page, "size": size, "total": total, "items": items[start : start + size]}

    def get_poi(self, session: Session, poi_id: int) -> dict[str, Any]:
        item = self._merged(session).get(poi_id)
        if item is None:
            raise BusinessError(code=ErrorCode.NOT_FOUND, message=f"POI {poi_id} 不存在")
        return item

    def create_poi(
        self,
        session: Session,
        payload: Mapping[str, Any],
        *,
        operator: str,
        import_batch: str = "",
        commit: bool = True,
    ) -> dict[str, Any]:
        clean = self.validate_poi(payload)
        poi_id = self._new_id(session)
        row = self._save_record(session, poi_id, clean, operator, import_batch)
        after = _record_dict(row)
        self._audit(session, poi_id, "CREATE", None, after, operator)
        if commit:
            session.commit()
            session.refresh(row)
        return after

    def update_poi(
        self,
        session: Session,
        poi_id: int,
        payload: Mapping[str, Any],
        *,
        operator: str,
        import_batch: str = "",
        commit: bool = True,
    ) -> dict[str, Any]:
        before = self.get_poi(session, poi_id)
        clean = self.validate_poi(payload)
        # seed 景点第一次编辑时创建覆盖行，沿用 seed id；后台新建的直接更新覆盖行
        row = self._save_record(session, poi_id, clean, operator, import_batch)
        after = _record_dict(row)
        self._audit(session, poi_id, "UPDATE", before, after, operator)
        if commit:
            session.commit()
            session.refresh(row)
        return after

    def set_status(
        self,
        session: Session,
        poi_id: int,
        status: str,
        *,
        operator: str,
    ) -> dict[str, Any]:
        normalized = status.upper()
        if normalized not in STATUSES:
            raise _fail("status", "状态只能是 DRAFT / PUBLISHED / INACTIVE")
        before = self.get_poi(session, poi_id)
        payload = {**before, "status": normalized}
        row = self._save_record(session, poi_id, self.validate_poi(payload), operator)
        after = _record_dict(row)
        self._audit(session, poi_id, f"STATUS_{normalized}", before, after, operator)
        session.commit()
        session.refresh(row)
        return after

    def import_csv(
        self,
        session: Session,
        text: str,
        *,
        operator: str,
        batch: str | None = None,
    ) -> dict[str, Any]:
        """CSV 批量导入：逐行校验，成功行落库，失败行带行号返回。"""
        batch_id = batch or f"IMP-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:6]}"
        reader = csv.DictReader(io.StringIO(text))
        valid: list[tuple[int, dict[str, Any], int | None]] = []
        failures: list[dict[str, Any]] = []
        total = 0
        for row_no, raw_row in enumerate(reader, start=2):
            total += 1
            try:
                row = {k: v for k, v in raw_row.items() if k and v is not None}
                poi_id = int(row["id"]) if str(row.get("id", "")).strip() else None
                row.pop("id", None)
                row["tags"] = _parse_tags(row.get("tags", ""))
                if "crossMidnight" in row:
                    row["crossMidnight"] = _parse_bool(row["crossMidnight"])
                model = PoiAdminIn.model_validate(row)
                payload = model.model_dump()
                self.validate_poi(payload)
                if poi_id is not None and poi_id not in self._merged(session):
                    raise ValueError(f"id {poi_id} 不存在")
                valid.append((row_no, payload, poi_id))
            except (ValidationError, BusinessError, ValueError, KeyError) as exc:
                failures.append({"row": row_no, "reason": _short_error(exc)})

        success = 0
        for row_no, payload, poi_id in valid:
            try:
                if poi_id is None:
                    self.create_poi(
                        session, payload, operator=operator, import_batch=batch_id, commit=False
                    )
                else:
                    self.update_poi(
                        session,
                        poi_id,
                        payload,
                        operator=operator,
                        import_batch=batch_id,
                        commit=False,
                    )
                success += 1
            except BusinessError as exc:
                failures.append({"row": row_no, "reason": exc.message})
        session.commit()
        return {
            "total": total,
            "success": success,
            "failed": len(failures),
            "batch": batch_id,
            "failures": failures,
        }

    def list_audit(
        self, session: Session, *, poi_id: int | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        self.purge_old_audit(session)
        stmt = select(PoiAuditLog).order_by(PoiAuditLog.created_at.desc(), PoiAuditLog.id.desc())
        if poi_id is not None:
            stmt = stmt.where(PoiAuditLog.poi_id == poi_id)
        rows = list(session.execute(stmt.limit(max(1, min(limit, 500)))).scalars())
        return [
            {
                "id": row.id,
                "poi_id": row.poi_id,
                "action": row.action,
                "before": _loads(row.before_json),
                "after": _loads(row.after_json),
                "operator": row.operator,
                "created_at": row.created_at,
            }
            for row in rows
        ]

    def purge_old_audit(self, session: Session) -> None:
        cutoff = datetime.now(UTC) - timedelta(days=_AUDIT_RETENTION_DAYS)
        session.execute(delete(PoiAuditLog).where(PoiAuditLog.created_at < cutoff))
        session.commit()


def _parse_tags(value: object) -> list[str]:
    text = str(value or "").strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(item) for item in parsed]
        except ValueError:
            pass
    return [part.strip() for part in re.split(r"[;|]", text) if part.strip()]


def _parse_bool(value: object) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y", "是"}


def _loads(text: str) -> dict[str, Any] | None:
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _short_error(exc: Exception) -> str:
    if isinstance(exc, BusinessError):
        return str(exc.message)
    if isinstance(exc, ValidationError):
        return "；".join(
            f"{'.'.join(str(x) for x in err.get('loc', ()))}: {err.get('msg')}"
            for err in exc.errors()
        )
    return str(exc)


__all__ = ["PoiAdminService", "effective_pois", "seed_rows"]
