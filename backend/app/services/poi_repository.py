"""POI 仓储：把数据库里的景点行读成 `engine.selector.Poi`（Issue #4）。

**为什么要这一层**：`app/engine/**` 是纯净层，不许 import `app.models` / `sqlalchemy`。
但排程算法又必须拿到景点数据，于是「查库」这件事只能发生在 service 侧，
再把结果转成 engine 认识的 dataclass 传进去（`PlanContext.pois`）。

**为什么用 duck-typing 而不是 `from app.models.poi import Poi`**：
POI 表由 Issue #5 落地（`feat/5-poi-crowd-index`）。该分支合入前，
这里 import 一个不存在的模块会让整个应用起不来。
所以 `read_pois()` 里 `import` 放在函数内部并捕获 `ImportError`，
返回空列表——上层会得到 `PLAN_NO_CANDIDATE`，语义是「现在还没有景点数据」，
而不是 500。等 #5 合入后，这段代码**不需要改**，只是 import 真的能成功了。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine.selector import Poi
from app.models.custom_poi import CUSTOM_POI_ID_BASE

logger = logging.getLogger(__name__)


# 城市名归一：`西安` / `西安市` 应视为同一个城市（与 engine.selector 的口径一致）。
def normalize_city(city: str) -> str:
    return "".join(city.split()).removesuffix("市")


class PoiRepository:
    """按城市读 PUBLISHED 景点。单次查询，不分页——候选上限 300 由 engine 控制。"""

    def __init__(self, *, max_rows: int = 300) -> None:
        self._max_rows = max_rows

    def read_pois(self, session: Session, city: str) -> list[Poi]:
        pois = self._read_builtin(session, city)
        # 后台覆盖层：seed 被后台编辑过的 id 不再重复出现；后台新增/覆盖的
        # PUBLISHED 景点与 seed、自定义景点一起进入候选池。
        admin_rows = _read_admin_rows(session)
        overridden = {int(row.id) for row in admin_rows}
        base = [poi for poi in pois if poi.id not in overridden]
        target = normalize_city(city)
        admin_pois = [
            _admin_row_to_poi(row)
            for row in admin_rows
            if str(row.status) == "PUBLISHED" and normalize_city(str(row.city)) == target
        ]
        return base + admin_pois + _read_custom_pois(session, city)

    def _read_builtin(self, session: Session, city: str) -> list[Poi]:
        model = _load_model()
        if model is None:
            # 演示兜底：POI 表迁移/导入还没落地时，读取仓库里的 seed JSON。
            # 正式数据仍应走数据库；这避免演示环境因缺表直接得到空候选。
            logger.info("POI 表尚不可用，读取 seed/pois.json 作为演示候选池")
            return _read_seed_pois(city, limit=self._max_rows)

        stmt = select(model).where(model.status == "PUBLISHED").limit(self._max_rows)
        rows: Sequence[Any] = session.execute(stmt).scalars().all()
        target = normalize_city(city)
        # 城市过滤放在 Python 侧：`西安市` vs `西安` 这种差异用 SQL 表达要么走
        # `LIKE`（会误中「西安」「西安北」），要么加函数索引（MySQL 上不好写）。
        # 候选上限 300，全量拉回来过滤的代价可以接受。
        return [_to_poi(row) for row in rows if normalize_city(_attr(row, "city", "")) == target]


def _read_seed_pois(city: str | None, *, limit: int) -> list[Poi]:
    """No POI table yet: fall back to the checked-in seed file for demo.

    `city=None` 表示不过滤城市——盘点「演示数据覆盖了哪些城市」时用。
    """
    path = Path(__file__).resolve().parents[1] / "seed" / "pois.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("seed/pois.json 不可用，候选池为空")
        return []
    target = normalize_city(city) if city is not None else None
    result: list[Poi] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        if item.get("status", "PUBLISHED") != "PUBLISHED":
            continue
        if target is not None and normalize_city(str(item.get("city", ""))) != target:
            continue
        result.append(
            Poi(
                id=int(item.get("id", 0)),
                name=str(item.get("name", "")),
                city=str(item.get("city", "")),
                category=str(item.get("category", "OTHER")),
                lat=float(item.get("lat") or 0.0),
                lng=float(item.get("lng") or item.get("lon") or 0.0),
                open_time=str(item.get("openTime", "08:00")),
                close_time=str(item.get("closeTime", "18:00")),
                price=float(item.get("price") or 0.0),
                capacity=int(item.get("capacity", 0)),
                tags=tuple(str(tag) for tag in (item.get("tags") or ())),
                status=str(item.get("status", "PUBLISHED")),
            )
        )
        if len(result) >= limit:
            break
    return result


def _load_model() -> Any | None:
    try:
        from app.models.poi import Poi as PoiModel  # type: ignore[import-not-found]
    except ImportError:
        return None
    return PoiModel


def _read_custom_pois(session: Session, city: str) -> list[Poi]:
    """用户在地图上自己添加的景点。

    读不到表（老库还没建表）时返回空列表而不是报错：地图页多一条少一条
    不该让整页 500。id 用 `CUSTOM_POI_ID_BASE + 行 id`，与种子 id 不冲突，
    因此排程、必去解析、调整页替换都不需要区分来源。
    """
    try:
        from app.models.custom_poi import CustomPoi
    except ImportError:  # pragma: no cover - 模型始终存在，防御性兜底
        return []
    try:
        rows = session.execute(select(CustomPoi)).scalars().all()
    except Exception:
        logger.info("custom_pois 表尚不可用，跳过用户添加的景点")
        session.rollback()
        return []

    target = normalize_city(city)
    result: list[Poi] = []
    for row in rows:
        if normalize_city(row.city) != target:
            continue
        result.append(
            Poi(
                id=CUSTOM_POI_ID_BASE + row.id,
                name=row.name,
                city=row.city,
                category=row.category,
                lat=float(row.lat),
                lng=float(row.lng),
                open_time=row.open_time,
                close_time=row.close_time,
                price=float(row.price),
                # 用户添加的景点没有历史客流数据，给一个中性容量：
                # 引擎用它做拥挤度估算，0 会被当成「极易拥挤」。
                capacity=int(getattr(row, "capacity", 0) or 500),
                tags=tuple(_json_list(row.tags_json)),
                status="PUBLISHED",
                duration_minutes=int(row.duration_minutes or 90),
                intro=row.intro or "",
            )
        )
    return result


def _read_admin_rows(session: Session) -> list[Any]:
    """读取后台覆盖层。老库还没有新表时返回空列表，不让前台 500。"""
    try:
        from app.models.poi_admin import PoiAdminRecord
    except ImportError:  # pragma: no cover - 模型存在才走这里
        return []
    try:
        return list(session.execute(select(PoiAdminRecord)).scalars().all())
    except Exception:
        logger.info("poi_admin_record 表尚不可用，跳过后台 POI 覆盖")
        session.rollback()
        return []


def _admin_row_to_poi(row: Any) -> Poi:
    return Poi(
        id=int(row.id),
        name=str(row.name),
        city=str(row.city),
        category=str(row.category),
        lat=float(row.lat),
        lng=float(row.lng),
        open_time=str(row.open_time),
        close_time=str(row.close_time),
        price=float(row.price),
        capacity=int(row.capacity or 1),
        tags=tuple(_json_list(row.tags_json)),
        status=str(row.status),
    )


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


def _attr(row: Any, name: str, default: Any) -> Any:
    """POI 表由别人维护，字段名可能略有出入（如 `lng` / `lon`）；
    取不到就给默认值，让 engine 侧的类型约束兜底，而不是在这里 KeyError。"""
    value = getattr(row, name, default)
    return default if value is None else value


def _to_poi(row: Any) -> Poi:
    return Poi(
        id=_attr(row, "id", 0),
        name=_attr(row, "name", ""),
        city=_attr(row, "city", ""),
        category=_attr(row, "category", "OTHER"),
        lat=float(_attr(row, "lat", 0.0)),
        lng=float(_attr(row, "lng", _attr(row, "lon", 0.0))),
        open_time=str(_attr(row, "open_time", "08:00")),
        close_time=str(_attr(row, "close_time", "18:00")),
        price=float(_attr(row, "price", 0.0)),
        capacity=int(_attr(row, "capacity", 0)),
        tags=tuple(_attr(row, "tags", ()) or ()),
        status=_attr(row, "status", "PUBLISHED"),
    )


def seed_poi_count() -> int:
    """演示景点总数（首页展示「覆盖多少个景点」用）。"""
    return len(_read_seed_pois(None, limit=10_000))


def poi_count_range() -> tuple[int, int]:
    """每城景点数的区间（最少、最多），首页用来写「每城 N–M 个」。

    写死「每城 20 条」在扩充数据后一定会变成假话，这里直接从数据算。
    """
    counts: dict[str, int] = {}
    for poi in _read_seed_pois(None, limit=10_000):
        key = normalize_city(poi.city)
        counts[key] = counts.get(key, 0) + 1
    if not counts:
        return 0, 0
    return min(counts.values()), max(counts.values())


def available_cities() -> list[str]:
    """演示数据覆盖的城市（seed + 数据库里有 PUBLISHED 景点的城市）。

    用于「城市暂不支持」时给用户可读提示：只报「没有景点」用户不知道
    是拼错了还是数据没覆盖。
    """
    cities: list[str] = []
    seen: set[str] = set()
    for poi in _read_seed_pois(None, limit=10_000):
        key = normalize_city(poi.city)
        if key and key not in seen:
            seen.add(key)
            cities.append(poi.city)
    # 保持 seed 里的出现顺序：演示数据的首个城市（西安）排在最前，
    # 「可用城市：西安、北京、…」比按拼音排序更像给人看的提示。
    return cities


def resolve_poi_refs(refs: Sequence[object], pois: Sequence[Poi], *, field: str) -> list[int]:
    """把「POI id 或景点名称」统一解析成 id（Issue #9 演示友好）。

    规则：纯数字按 id；其余按名称精确匹配，精确无果再唯一包含匹配。
    解析失败抛 `BusinessError(PARAM_INVALID)`，`details[].field` 指回
    用户填的那个字段，前端可直接标红。
    """
    from app.core.errors import BusinessError, ErrorCode, FieldError

    if not refs:
        return []
    by_id = {p.id: p for p in pois}
    by_name = {p.name: p for p in pois}
    resolved: list[int] = []
    for ref in refs:
        text = str(ref).strip()
        if not text:
            continue
        if text.isdigit():
            pid = int(text)
            if pid not in by_id:
                raise BusinessError(
                    code=ErrorCode.PARAM_INVALID,
                    message=f"景点 id {pid} 不在当前城市",
                    details=[FieldError(field, f"景点 id {pid} 不在当前城市")],
                )
            resolved.append(pid)
            continue
        poi = by_name.get(text)
        if poi is None:
            hits = [p for p in pois if text in p.name] or [p for p in pois if p.name in text]
            if not hits:
                # 口语写法与正式名称常差几个字（「兵马俑」vs「秦始皇帝陵博物院（兵马俑）」），
                # 再退一步按最长公共子串找唯一最相近的一条；仍不唯一就当歧义报错。
                fuzzy = _closest_by_overlap(text, pois)
                if fuzzy is not None:
                    poi = fuzzy
                    hits = [fuzzy]
            if len(hits) == 1:
                poi = hits[0]
            elif len(hits) > 1:
                names = "、".join(p.name for p in hits[:6])
                raise BusinessError(
                    code=ErrorCode.PARAM_INVALID,
                    message=f"「{text}」匹配到多个景点：{names}",
                    details=[FieldError(field, f"「{text}」匹配到多个景点：{names}")],
                )
            else:
                sample = "、".join(list(by_name)[:6])
                reason = f"找不到景点「{text}」；可用名称示例：{sample}"
                raise BusinessError(
                    code=ErrorCode.PARAM_INVALID,
                    message=reason,
                    details=[FieldError(field, reason)],
                )
        resolved.append(poi.id)
    return resolved


def _common_substring_len(a: str, b: str) -> int:
    """最长公共子串长度（名称都很短，DP 足够）。"""
    if not a or not b:
        return 0
    best = 0
    prev = [0] * (len(b) + 1)
    for ch in a:
        cur = [0] * (len(b) + 1)
        for j, other in enumerate(b, start=1):
            if ch == other:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def _closest_by_overlap(text: str, pois: Sequence[Poi]) -> Poi | None:
    """按最长公共子串挑唯一最相近的景点；并列或没有 2 字以上重合则返回 None。"""
    scored = [(_common_substring_len(text, p.name), p) for p in pois]
    scored = [item for item in scored if item[0] >= 2]
    if not scored:
        return None
    best = max(score for score, _ in scored)
    winners = [p for score, p in scored if score == best]
    return winners[0] if len(winners) == 1 else None


__all__ = ["PoiRepository", "available_cities", "normalize_city", "resolve_poi_refs"]
