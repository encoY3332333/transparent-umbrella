"""用户自定义景点（地图选点页「在地图上添加景点」）。

三条约束，写在这里而不是路由里：

1. **不污染种子数据**：写独立的 `custom_pois` 表，id 走 `CUSTOM_POI_ID_BASE` 偏移；
2. **能被排程用到**：`PoiRepository.read_pois` 会把同城自定义景点并进候选池，
   所以「必去」解析、排程、调整页替换都不需要额外分支；
3. **输了也说清楚**：校验失败统一 `PARAM_INVALID` + `details[].field`，
   前端直接标在对应输入框上，不回一个 500。
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import BusinessError, ErrorCode, FieldError
from app.models.custom_poi import CustomPoi
from app.services.poi_catalog import CATEGORY_LABELS
from app.services.poi_repository import normalize_city

# 与地图页筛选按钮一致的标签集合；不接受自由文本，避免出现「只有一条景点有的标签」
ALLOWED_TAGS: tuple[str, ...] = ("人文历史", "自然风光", "美食", "夜生活", "摄影", "亲子")

MAX_PER_CITY = 60  # 再多地图上就看不清了，也挡住误触批量提交
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _fail(field: str, reason: str) -> BusinessError:
    return BusinessError(
        code=ErrorCode.PARAM_INVALID,
        message=reason,
        details=[FieldError(field, reason)],
    )


def _clean_time(raw: str, field: str) -> str:
    text = (raw or "").strip()
    if not _TIME_RE.match(text):
        raise _fail(field, "时间格式应为 HH:MM，例如 09:00")
    return text


def create_custom_poi(
    session: Session,
    *,
    city: str,
    name: str,
    category: str,
    lat: float,
    lng: float,
    price: float = 0.0,
    duration_minutes: int = 90,
    open_time: str = "09:00",
    close_time: str = "18:00",
    tags: Sequence[str] = (),
    intro: str = "",
) -> CustomPoi:
    """新增一个用户景点。所有校验失败都抛 400（`PARAM_INVALID`）。"""
    city = (city or "").strip()
    name = (name or "").strip()
    if not city:
        raise _fail("city", "请先选择城市")
    if not name:
        raise _fail("name", "景点名称不能为空")
    if len(name) > 40:
        raise _fail("name", "景点名称请控制在 40 字以内")
    category = (category or "INDOOR").strip().upper()
    if category not in CATEGORY_LABELS:
        raise _fail("category", "类别只能选室内或户外")
    if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
        raise _fail("lat", "坐标不在地图范围内，请在地图上重新点一下")
    if not (0 <= price <= 2000):
        raise _fail("price", "门票请填 0–2000 之间的数字")
    if not (30 <= duration_minutes <= 480):
        raise _fail("durationMinutes", "建议游览时长请填 30–480 分钟")
    open_time = _clean_time(open_time, "openTime")
    close_time = _clean_time(close_time, "closeTime")
    if close_time <= open_time:
        raise _fail("closeTime", "关闭时间要晚于开放时间")
    cleaned_tags = [tag for tag in dict.fromkeys(t.strip() for t in tags) if tag]
    unknown = [tag for tag in cleaned_tags if tag not in ALLOWED_TAGS]
    if unknown:
        raise _fail("tags", f"不支持的标签：{'、'.join(unknown)}")
    intro = (intro or "").strip()
    if len(intro) > 200:
        raise _fail("intro", "介绍请控制在 200 字以内")

    rows = session.execute(select(CustomPoi)).scalars().all()
    same_city = [row for row in rows if normalize_city(row.city) == normalize_city(city)]
    if len(same_city) >= MAX_PER_CITY:
        raise _fail("city", f"「{city}」最多添加 {MAX_PER_CITY} 个自定义景点，先删掉几个再加")
    if any(row.name.strip() == name for row in same_city):
        raise _fail("name", f"「{city}」已经有同名景点，换个名字或直接勾选它")

    row = CustomPoi(
        city=city,
        name=name,
        category=category,
        lat=float(lat),
        lng=float(lng),
        open_time=open_time,
        close_time=close_time,
        price=float(price),
        duration_minutes=int(duration_minutes),
        tags_json=json.dumps(cleaned_tags, ensure_ascii=False),
        intro=intro,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def delete_custom_poi(session: Session, poi_id: int) -> None:
    """按对外的景点 id（含偏移）删除；不是自定义景点就报 400。"""
    from app.models.custom_poi import CUSTOM_POI_ID_BASE

    if poi_id < CUSTOM_POI_ID_BASE:
        raise _fail("id", "内置景点不能删除")
    row = session.get(CustomPoi, poi_id - CUSTOM_POI_ID_BASE)
    if row is None:
        raise BusinessError(ErrorCode.NOT_FOUND, message="这个景点已经不在了，刷新一下页面")
    session.delete(row)
    session.commit()
