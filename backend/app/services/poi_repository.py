"""POI 仓储：把景点数据读成 `engine.selector.Poi`（Issue #4）。

**数据源优先级**：先查 `poi` 表；表不存在或无数据时回退 `app/seed/pois.json`。
演示阶段没有 poi 表，实际都走种子 JSON（与 README / SDD 08 一致）——
JSON 里已按 CITY_COORDS 补齐 18 个城市、每城 20 个 POI。

**为什么要这一层**：`app/engine/**` 是纯净层，不许 import `app.models` / `sqlalchemy`。
但排程算法又必须拿到景点数据，于是「查库 / 读种子」这件事只能发生在 service 侧，
再把结果转成 engine 认识的 dataclass 传进去（`PlanContext.pois`）。

**为什么用 duck-typing 而不是 `from app.models.poi import Poi`**：
POI 表由 Issue #5 落地（`feat/5-poi-crowd-index`）。该分支合入前，
这里 import 一个不存在的模块会让整个应用起不来。
所以 `read_pois()` 里 `import` 放在函数内部并捕获 `ImportError`。
表不可用时回退读种子 JSON（演示阶段实际都走这条）；只有 JSON 也缺失 / 损坏
才返回空列表，上层得到 `PLAN_NO_CANDIDATE` 而不是 500。等 #5 建表后，
这段代码**不需要改**，DB 分支会优先生效。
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

logger = logging.getLogger(__name__)

# 演示种子数据：`app/seed/pois.json`。当 POI 表未建（当前演示阶段就是如此）时，
# 直接读这份 JSON——与 README / SDD 08「种子 POI 由 JSON 直读」的口径一致。
_SEED_PATH = Path(__file__).resolve().parents[1] / "seed" / "pois.json"


# 城市名归一：`西安` / `西安市` 应视为同一个城市（与 engine.selector 的口径一致）。
def normalize_city(city: str) -> str:
    return "".join(city.split()).removesuffix("市")


class PoiRepository:
    """按城市读 PUBLISHED 景点。单次查询，不分页——候选上限 300 由 engine 控制。"""

    def __init__(self, *, max_rows: int = 300) -> None:
        self._max_rows = max_rows

    def read_pois(self, session: Session, city: str) -> list[Poi]:
        target = normalize_city(city)
        model = _load_model()
        if model is not None:
            stmt = select(model).where(model.status == "PUBLISHED").limit(self._max_rows)
            rows: Sequence[Any] = session.execute(stmt).scalars().all()
            if rows:
                # 城市过滤放在 Python 侧：`西安市` vs `西安` 这种差异用 SQL 表达要么走
                # `LIKE`（会误中「西安」「西安北」），要么加函数索引（MySQL 上不好写）。
                # 候选上限 300，全量拉回来过滤的代价可以接受。
                return [_to_poi(row) for row in rows if normalize_city(_attr(row, "city", "")) == target]

        # POI 表不存在 / 无数据时回退种子 JSON。演示阶段没有 poi 表，正常都走这里。
        logger.info("POI 表不可用或无数据，回退种子 JSON：%s", _SEED_PATH)
        return _read_seed(target)[: self._max_rows]


def _read_seed(city: str) -> list[Poi]:
    """从演示种子 JSON 读指定城市的 PUBLISHED POI。

    字段是 camelCase（与 seed 文件一致），这里映射到 engine 的 dataclass。
    文件缺失 / 损坏时返回空列表，让上层走 PLAN_NO_CANDIDATE 而不是 500。
    """
    try:
        raw = json.loads(_SEED_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error("读取种子 POI 失败：%s", exc)
        return []
    result: list[Poi] = []
    for item in raw:
        if item.get("status") != "PUBLISHED":
            continue
        if normalize_city(str(item.get("city", ""))) != city:
            continue
        result.append(
            Poi(
                id=int(item["id"]),
                name=str(item["name"]),
                city=str(item["city"]),
                category=str(item.get("category", "OTHER")),
                lat=float(item.get("lat", 0.0)),
                lng=float(item.get("lng", 0.0)),
                open_time=str(item.get("openTime", "08:00")),
                close_time=str(item.get("closeTime", "18:00")),
                price=float(item.get("price", 0.0)),
                capacity=int(item.get("capacity", 0)),
                tags=tuple(item.get("tags", ()) or ()),
                status="PUBLISHED",
            )
        )
    return result


def _load_model() -> Any | None:
    try:
        from app.models.poi import Poi as PoiModel  # type: ignore[import-not-found]
    except ImportError:
        return None
    return PoiModel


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


__all__ = ["PoiRepository", "normalize_city"]
