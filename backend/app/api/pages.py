"""HTML 页面路由（服务端渲染入口）。

页面与 JSON 接口**共用同一个进程**：`/` 返回 HTML，`/api/**` 返回 JSON。
HTMX 的局部刷新也走 `/api/**` 或本模块的片段路由，前端不再维护第二套构建链。
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy import select

from app.api.itineraries import _load, _must_visit_ids, _to_out
from app.core.config import get_settings
from app.core.deps import CurrentTouristDep, DbDep, OptionalTouristDep
from app.core.errors import BusinessError, ErrorCode
from app.core.security import TokenError
from app.engine import geo
from app.engine.packer import is_outdoor, is_weather_hostile
from app.engine.party import normalize_party_type
from app.engine.selector import Poi
from app.models.itinerary import Itinerary
from app.schemas.condition import ConditionValidationOut, TravelConditionIn
from app.schemas.feedback import ALLOWED_TAGS
from app.schemas.itinerary import ItineraryOut, OutputDay, hhmm
from app.services.condition_service import validate_condition
from app.services.poi_catalog import category_label, poi_card
from app.services.poi_repository import (
    PoiRepository,
    available_cities,
    normalize_city,
    poi_count_range,
    seed_poi_count,
)
from app.services.share_service import ShareService
from app.services.strategy_service import StrategyService

router = APIRouter(tags=["pages"], include_in_schema=False)

# 五项权重的展示名。键必须与 `models.strategy.WEIGHT_KEYS` 一致——
# 页面、接口、引擎三处用同一套键，靠这一个字典给中文名。
WEIGHT_LABELS: dict[str, str] = {
    "preference": "偏好匹配 w_pref",
    "weather": "天气适配 w_weather",
    "crowd": "拥挤度 w_crowd",
    "travel": "通勤代价 w_travel",
    "cost": "费用 w_cost",
}

THRESHOLD_LABELS: dict[str, tuple[str, str]] = {
    "dailyHours": ("单日游玩时长上限", "小时"),
    "maxWalkMinutes": ("连续步行上限", "分钟"),
    "longTransferMinutes": ("长途转移阈值", "分钟"),
    "crowdAvoidThreshold": ("拥挤避峰线", "拥挤度"),
    "maxIteration": ("降本迭代上限", "次"),
}


def _context(request: Request, **extra: Any) -> dict[str, Any]:
    """所有页面都要带上的基础模板变量。"""
    settings = request.app.state.settings
    context: dict[str, Any] = {
        "app_name": settings.app_name,
        "app_env": settings.app_env,
        "app_version": settings.app_version,
    }
    context.update(extra)
    return context


@router.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    """首页：产品介绍与三步主链路入口。

    首页曾经是 Issue #1 的「工程骨架」页，答辩第一眼看到的是 HTMX demo，
    与产品无关；这里改成真实首页，同时把演示城市范围写在明面上——
    用户填了不支持的城市时，先在这里就能看到范围。
    """
    templates: Jinja2Templates = request.app.state.templates
    cities = available_cities()
    preview = "、".join(cities[:6]) + ("等" if len(cities) > 6 else "")
    min_per_city, max_per_city = poi_count_range()
    return templates.TemplateResponse(
        request,
        "index.html",
        _context(
            request,
            offline=True,
            city_count=len(cities),
            city_preview=preview,
            poi_count=seed_poi_count(),
            poi_min=min_per_city,
            poi_max=max_per_city,
        ),
    )


# 筛选按钮的固定顺序：与 seed 数据里的标签集合一致，顺序写死避免每城顺序不同
EXPLORE_TAG_ORDER: tuple[str, ...] = ("人文历史", "自然风光", "美食", "夜生活", "摄影", "亲子")


@router.get("/explore", response_class=HTMLResponse)
def explore(request: Request, session: DbDep, city: str | None = None) -> HTMLResponse:
    """地图选点页：先看这座城有什么，勾选后按所选景点生成行程。

    首屏由服务端把整座城的景点（含坐标、开放时间、门票、简介）以 JSON 内嵌，
    所以断网也能浏览与生成；切城市时前端再请 `/api/pois`。
    """
    templates: Jinja2Templates = request.app.state.templates
    cities = available_cities()
    target = (
        city
        if city and normalize_city(str(city)) in {normalize_city(c) for c in cities}
        else cities[0]
    )
    pois = PoiRepository().read_pois(session, target)
    cards = [poi_card(p) for p in sorted(pois, key=lambda p: (p.category, p.id))]
    # 渲染完就读的那一批卡片会连带把 session 里的只读事务挂着，
    # 明确结束它，避免影响后面同样请求里的写路径（与 generate 的处理一致）
    if session.in_transaction():
        session.rollback()
    tags = [tag for tag in EXPLORE_TAG_ORDER if any(tag in card["tags"] for card in cards)]
    # 内嵌 JSON 用 ensure_ascii=False：中文直接可读，体积也小；
    # `</` 转义掉，避免景点名里出现 `</script>` 把脚本标签提前闭合。
    poi_payload = json.dumps({"city": target, "pois": cards}, ensure_ascii=False).replace(
        "</", "<\\/"
    )
    return templates.TemplateResponse(
        request,
        "explore.html",
        _context(
            request,
            cities=cities,
            city=target,
            pois=cards,
            poi_payload=poi_payload,
            tags=tags,
            default_start=(date.today() + timedelta(days=7)).isoformat(),
        ),
    )


def _parse_number(raw: object, field: str, cast: type[float] | type[int]) -> float | int:
    """表单数字字段转成中文错误，避免把 Python 的英文 ValueError 直接渲染给用户。"""
    text = str(raw if raw is not None else "").strip()
    try:
        return cast(text)
    except ValueError as exc:
        raise ValueError(f"{field} 必须填写数字，当前值：{text or '（空）'}") from exc


def _parse_poi_refs(raw: str, field: str) -> list[int | str]:
    """把「必去 / 必避」输入框拆成 id 与名称的混合列表。

    用户记不住景点编号，只输一个景点名（如「西安钟楼」）是常态；旧实现把它当
    数字解析，直接抛「必须是逗号分隔的数字」，等于逼人去查 id。现在数字按 id，
    其余原样当名称交给 service 按城市景点池解析（与 `POST /api/itineraries/generate`
    的 `mustVisit` / `avoidPOI` 契约一致）。中英文逗号、顿号、分号都当分隔符。
    """
    text = str(raw or "").strip()
    if not text:
        return []
    refs: list[int | str] = []
    for part in re.split(r"[,，、;；\n]+", text):
        item = part.strip()
        if not item:
            continue
        refs.append(int(item) if item.isdigit() else item)
    if len(refs) > 20:
        raise ValueError(f"{field} 最多填 20 个景点，当前 {len(refs)} 个")
    return refs


BUDGET_LABELS: dict[str, tuple[str, str]] = {
    "ticket": ("门票", "#2563eb"),
    "meal": ("餐饮", "#f59e0b"),
    "hotel": ("住宿", "#8b5cf6"),
    "transit": ("交通", "#10b981"),
}


def _budget_context(out: ItineraryOut) -> tuple[list[dict[str, Any]], str]:
    """把 #7 的四类预算整理成模板能直接画 CSS 环的数据。

    `budget_summary` 是 #7 的权威口径；旧的 `budget_breakdown` 只有 ticket，
    这里不用它。百分比来自 service，避免前端再算一遍四舍五入后总和不是 100%。
    """
    summary = out.budget_summary
    if summary is None:
        zero_rows = [
            {
                "key": key,
                "label": label,
                "color": color,
                "amount": 0.0,
                "percent": 0.0,
            }
            for key, (label, color) in BUDGET_LABELS.items()
        ]
        return zero_rows, "conic-gradient(#e2e8f0 0 100%)"

    rows: list[dict[str, Any]] = []
    cursor = 0.0
    segments: list[str] = []
    for key, (label, color) in BUDGET_LABELS.items():
        amount = float(summary.breakdown.get(key, 0.0))
        percent = float(summary.percent.get(key, 0.0))
        rows.append(
            {
                "key": key,
                "label": label,
                "color": color,
                "amount": amount,
                "percent": percent,
            }
        )
        start = cursor
        cursor = min(100.0, cursor + percent)
        segments.append(f"{color} {start:.2f}% {cursor:.2f}%")
    if cursor < 100.0:
        segments.append(f"#e2e8f0 {cursor:.2f}% 100%")
    return rows, "conic-gradient(" + ", ".join(segments) + ")"


def _map_context(
    session: Any, out: ItineraryOut
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """POI 经纬度 → SVG 百分比坐标；没有坐标时返回空列表，让模板走降级。"""
    pois = {poi.id: poi for poi in PoiRepository().read_pois(session, out.city)}
    raw: list[dict[str, Any]] = []
    for day in out.days:
        for act in day.activities:
            poi = pois.get(act.poi_id)
            if poi is None or (not poi.lat and not poi.lng):
                continue
            raw.append(
                {
                    "day_no": day.day_no,
                    "date": day.date.isoformat(),
                    "name": act.poi_name,
                    "lat": float(poi.lat),
                    "lng": float(poi.lng),
                    "crowd_index": act.crowd_index,
                    "cost": act.cost,
                    "travel_minutes": act.travel_minutes,
                    "start_time": act.start_time,
                }
            )
    if not raw:
        return [], [], False

    lats = [p["lat"] for p in raw]
    lngs = [p["lng"] for p in raw]
    min_lat, max_lat = min(lats), max(lats)
    min_lng, max_lng = min(lngs), max(lngs)
    lat_span = max_lat - min_lat or 1.0
    lng_span = max_lng - min_lng or 1.0
    points: list[dict[str, Any]] = []
    for item in raw:
        # y 轴反向：纬度越大越靠北，SVG 的 y 越小才越靠上。
        x = 8.0 + (item["lng"] - min_lng) / lng_span * 84.0
        y = 8.0 + (max_lat - item["lat"]) / lat_span * 84.0
        points.append(
            {
                **item,
                "x": round(x, 2),
                "y": round(y, 2),
                "crowd_high": (item["crowd_index"] or 0) >= 80,
            }
        )
    segments: list[dict[str, Any]] = []
    for index in range(1, len(points)):
        previous, current = points[index - 1], points[index]
        # 跨天不连线：地图上每天一条独立路线，避免把 Day 1 最后一个点
        # 连到 Day 2 第一个点，演示时看起来像一天走完。
        if previous["day_no"] != current["day_no"]:
            continue
        segments.append(
            {
                "day_no": current["day_no"],
                "from_index": index - 1,
                "to_index": index,
                "x1": previous["x"],
                "y1": previous["y"],
                "x2": current["x"],
                "y2": current["y"],
                "minutes": current["travel_minutes"],
            }
        )
    return points, segments, True


def _detail_context(session: Any, itinerary_id: int) -> dict[str, Any]:
    rows = _load(session, [itinerary_id])
    if not rows:
        raise BusinessError(ErrorCode.NOT_FOUND, message="行程不存在或已被删除")
    itinerary = rows[0]
    out = _to_out(itinerary, [])
    budget_rows, budget_gradient = _budget_context(out)
    map_points, map_segments, map_available = _map_context(session, out)
    must_scheduled, must_missing = _must_visit_context(session, itinerary, out)
    return {
        "itinerary": out,
        "budget_rows": budget_rows,
        "budget_gradient": budget_gradient,
        "map_points": map_points,
        "map_segments": map_segments,
        "map_available": map_available,
        "must_scheduled": must_scheduled,
        "must_missing": must_missing,
        "status_labels": {
            "PROPOSED": "待确认",
            "ADJUSTED": "已调整",
            "CONFIRMED": "已确认",
        },
    }


def _must_visit_context(
    session: Any, itinerary: Itinerary, out: ItineraryOut
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """用户点名的必去景点落到了哪一天，以及哪些没排进去。

    「勾了景点但结果看起来跟默认路线一样」是地图选点最容易被误解的地方：
    真实情况是排进去了，但页面上没有任何标记。这里把「排进哪一天几点」
    和「没排进去的原因入口」都算好，模板直接渲染成一条说明。
    """
    must_ids = _must_visit_ids(itinerary)
    if not must_ids:
        return [], []

    placed: dict[int, tuple[int, str, str]] = {}
    for day in out.days:
        for activity in day.activities:
            if activity.poi_id in must_ids and activity.poi_id not in placed:
                placed[activity.poi_id] = (day.day_no, activity.start_time, activity.poi_name)

    pois = {poi.id: poi for poi in PoiRepository().read_pois(session, out.city)}
    placed_pois = [
        pois[activity.poi_id]
        for day in out.days
        for activity in day.activities
        if activity.poi_id in pois
    ]
    hostile_days = [
        day for day in out.days if day.weather is not None and is_weather_hostile(day.weather)
    ]
    scheduled = [
        {
            "poi_id": poi_id,
            "name": info[2],
            "day_no": info[0],
            "time": info[1],
        }
        for poi_id, info in sorted(placed.items(), key=lambda item: (item[1][0], item[1][1]))
    ]
    # 「为什么没排进去」必须说清是哪一类，不能一律甩给「天数或预算不够」：
    # 用户被这条笼统归因气过一次（预算明明够、还给多了一天）。三种真实原因：
    # 天气禁排户外、离整趟行程太远、当天时长与点数已排满。
    missing = [
        {
            "poi_id": poi_id,
            "name": pois[poi_id].name if poi_id in pois else f"景点 {poi_id}",
            "reason": _missing_reason(pois.get(poi_id), placed_pois, hostile_days),
        }
        for poi_id in sorted(must_ids - set(placed))
    ]
    return scheduled, missing


def _missing_reason(
    poi: Poi | None, placed_pois: Sequence[Poi], hostile_days: Sequence[OutputDay]
) -> str:
    """一个必去景点没排进去，具体卡在哪一条。"""
    if poi is not None and is_outdoor(poi) and hostile_days:
        names = "、".join(day.date.strftime("%m-%d") for day in hostile_days[:2])
        return f"{names} 天气不适宜户外，那天只排室内；其它天的时长与片区内也放不下它"
    if poi is not None and placed_pois:
        distances = [
            km for km in (geo.pair_km(poi, other) for other in placed_pois) if km is not None
        ]
        if distances and min(distances) > 30:
            return (
                f"离最近的行程点 {min(distances):.0f} 公里，"
                "单独跑一趟会占掉大半天；想带上它，可以多给一天"
            )
    return "每天的游玩时长和景点数已经排满：把「每天玩多久」调长一些，或多给一天就能带上"


@router.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    tourist: OptionalTouristDep,
    next: str = "/itineraries/new",
) -> HTMLResponse:
    """演示登录页：复用已有 SMS 验证码接口，不新增认证逻辑。"""
    templates: Jinja2Templates = request.app.state.templates
    settings = request.app.state.settings
    next_url = next if next.startswith("/") else "/itineraries/new"
    return templates.TemplateResponse(
        request,
        "auth/login.html",
        _context(
            request,
            tourist=tourist,
            next_url=next_url,
            debug_enabled=settings.app_env != "prod",
        ),
    )


@router.get("/conditions/new", response_class=HTMLResponse)
def condition_form(
    request: Request,
    session: DbDep,
    dest: str | None = None,
    must: str | None = None,
    origin: str | None = None,
) -> HTMLResponse:
    """条件录入页：默认给一组可演示的西安 4 日条件。

    `dest` / `must` / `origin` 是给「地图选点」页回填用的查询参数：在地图上勾了
    几个景点以后，不逼用户再手抄一遍城市和编号，直接带过来预填。
    """
    templates: Jinja2Templates = request.app.state.templates
    start = date.today() + timedelta(days=7)
    end = start + timedelta(days=3)
    form = {
        "originCity": "杭州",
        "destCity": "西安",
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "budget": "6000",
        "partySize": "2",
        "partyType": "COUPLE",
        "preferenceTags": ["人文历史", "美食"],
        "mustVisit": "205",
        "avoidPOI": "",
    }
    if dest and dest.strip():
        city_in = dest.strip()
        form["destCity"] = normalize_city(city_in) or city_in
        # 换了城市，默认的「必去 205」是西安的点，不能留在表单里误导人
        form["mustVisit"] = ""
    if origin and origin.strip():
        form["originCity"] = origin.strip()
    picked_names: list[str] = []
    if must and must.strip():
        # 地图上勾的是 POI id，直接塞进输入框用户只看到一串数字；这里换成景点名，
        # 并在表单上方明说「带入了哪几个」，否则用户会觉得「点了按钮什么都没回来」。
        refs = _parse_poi_refs(must, "必去景点")
        by_id: dict[int, str] = {}
        picked_city = str(form["destCity"])
        try:
            by_id = {p.id: p.name for p in PoiRepository().read_pois(session, picked_city)}
        except Exception:  # 城市不认识或 POI 读不到时退回原值，不挡住填条件
            by_id = {}
        names = [by_id.get(ref, str(ref)) if isinstance(ref, int) else ref for ref in refs]
        picked_names = names
        form["mustVisit"] = "、".join(names)
        if session.in_transaction():
            session.rollback()
    return templates.TemplateResponse(
        request,
        "conditions/form.html",
        _context(request, form=form, result=None, errors=[], picked_names=picked_names),
    )


@router.post("/conditions/validate", response_class=HTMLResponse)
async def condition_validate(request: Request) -> HTMLResponse:
    """表单版校验：与 JSON 接口共用同一个 service。"""
    templates: Jinja2Templates = request.app.state.templates
    raw_form = await request.form()
    form: dict[str, Any] = {key: value for key, value in raw_form.items()}
    form["preferenceTags"] = raw_form.getlist("preferenceTags")

    errors: list[str] = []
    result: ConditionValidationOut | None = None
    try:
        payload = TravelConditionIn(
            originCity=str(raw_form.get("originCity", "")).strip(),
            destCity=str(raw_form.get("destCity", "")).strip(),
            startDate=str(raw_form.get("startDate", "")),
            endDate=str(raw_form.get("endDate", "")),
            budget=_parse_number(raw_form.get("budget"), "预算", float),
            partySize=_parse_number(raw_form.get("partySize"), "同行人数", int),
            partyType=str(raw_form.get("partyType", "SOLO")),
            preferenceTags=form["preferenceTags"],
            mustVisit=_parse_poi_refs(str(raw_form.get("mustVisit", "")), "必去景点"),
            avoidPOI=_parse_poi_refs(str(raw_form.get("avoidPOI", "")), "必避景点"),
        )
        result = validate_condition(payload)
    except ValidationError as exc:
        for item in exc.errors():
            field = ".".join(str(part) for part in item.get("loc", ()) if part != "body")
            errors.append(f"{field}: {item.get('msg', '输入不合法')}")
    except ValueError as exc:
        errors.append(str(exc))
    except BusinessError as exc:
        errors.append(exc.message or "条件校验失败")
        errors.extend(f"{d.field}: {d.reason}" for d in exc.details)

    return templates.TemplateResponse(
        request,
        "conditions/form.html",
        _context(request, form=form, result=result, errors=errors),
    )


@router.get("/itineraries/new", response_class=HTMLResponse)
def new_itinerary(request: Request) -> HTMLResponse:
    """生成行程页（UC-03 第一步：填条件）。

    表单提交走 `hx-post` 到片段接口，本页只负责渲染表单与加载态；
    结果替换进 `#plan-result`，不整页刷新——用户填的条件不会被冲掉。

    支持从「规划条件」页带 query 过来（含地图选点带回的必去景点）：
    条件页的「去生成行程」是 `formaction=/itineraries/new` + GET，
    整张表单会变成 query。这里把能映射的字段都预填并提示一句，
    否则用户刚填完条件、点过来又是一张默认西安的空表。
    """
    templates: Jinja2Templates = request.app.state.templates
    start = date.today() + timedelta(days=7)
    q = request.query_params

    def _text(key: str, fallback: str = "") -> str:
        return (q.get(key) or fallback).strip()

    def _date(key: str, fallback: str) -> str:
        raw = _text(key)
        try:
            return date.fromisoformat(raw).isoformat() if raw else fallback
        except ValueError:
            return fallback

    tags = [t for t in q.getlist("preferenceTags") if t][:6]
    form = {
        "originCity": _text("originCity"),
        "destCity": _text("destCity", "西安"),
        "startDate": _date("startDate", start.isoformat()),
        "endDate": _date("endDate", (start + timedelta(days=3)).isoformat()),
        "budget": _text("budget", "6000"),
        "partySize": _text("partySize", "2"),
        # 团型从条件页带过来（条件页「去生成行程」是 GET，整张表单变成 query）：
        # 不接这个字段，用户选了「家庭」，生成页一开又变回默认，亲子降档白选。
        "partyType": normalize_party_type(_text("partyType", "SOLO")) or "SOLO",
        "mustVisit": _text("mustVisit"),
        "avoidPOI": _text("avoidPOI"),
        "arrivalTime": _text("arrivalTime"),
        "departureTime": _text("departureTime"),
        # 条件页的强度档与生成页的「每天玩多久」是同一个枚举，直接映射
        "pace": (_text("pace", "STANDARD") or "STANDARD").upper(),
        "preferenceTags": tags or ["人文历史", "美食"],
    }
    if form["pace"] not in {"LIGHT", "STANDARD", "INTENSE"}:
        form["pace"] = "STANDARD"
    # 只有真的带了字段才提示，直接点导航栏进来时不该出现「已带入」
    carried = any(key in q for key in ("destCity", "mustVisit", "originCity", "budget"))
    return templates.TemplateResponse(
        request,
        "itineraries/new.html",
        _context(
            request,
            form=form,
            carried=carried,
            default_start=form["startDate"],
            default_end=form["endDate"],
        ),
    )


@router.get("/itineraries", response_class=HTMLResponse)
def my_itineraries(
    request: Request,
    tourist: OptionalTouristDep,
    session: DbDep,
    deleted: int | None = None,
    err: str | None = None,
) -> HTMLResponse:
    """我的行程列表（UC-06 / Issue #10）。

    未登录时仍返回页面，但只显示登录提示，不把 401 JSON 直接糊到浏览器上。
    """
    templates: Jinja2Templates = request.app.state.templates
    rows: list[Itinerary] = []
    if tourist is not None:
        rows = list(
            session.execute(
                select(Itinerary)
                .where(Itinerary.tourist_id == tourist.id)
                .order_by(Itinerary.updated_at.desc())
            )
            .scalars()
            .all()
        )
    return templates.TemplateResponse(
        request,
        "itinerary/list.html",
        _context(
            request,
            itineraries=[_to_out(row, []) for row in rows],
            login_required=tourist is None,
            deleted=deleted,
            err=err,
        ),
    )


@router.post("/itineraries/{itinerary_id}/delete")
def delete_itinerary_page(
    itinerary_id: int,
    tourist: CurrentTouristDep,
    session: DbDep,
) -> RedirectResponse:
    """「我的行程」里的删除按钮（表单提交，删除后回到列表）。

    走页面路由而不是让前端直接调 `DELETE /api/itineraries/{id}`：这个按钮在
    没有 JS 的浏览器里也要能用，删完直接回到列表页比停在 JSON 上更符合预期。
    """
    rows = _load(session, [itinerary_id])
    try:
        if not rows:
            raise BusinessError(ErrorCode.NOT_FOUND, message="行程不存在或已被删除")
        ShareService(get_settings()).delete(session, rows[0], tourist)
    except BusinessError as exc:
        message = exc.message or "删除失败"
        return RedirectResponse(f"/itineraries?err={quote(message)}", status_code=303)
    return RedirectResponse(f"/itineraries?deleted={itinerary_id}", status_code=303)


@router.get("/share/{token}", response_class=HTMLResponse)
def shared_itinerary_page(request: Request, token: str, session: DbDep) -> HTMLResponse:
    """公开只读分享页（UC-06）。"""
    templates: Jinja2Templates = request.app.state.templates
    try:
        itinerary_id = ShareService(get_settings()).resolve(token)
    except TokenError:
        return templates.TemplateResponse(
            request,
            "itinerary/not_found.html",
            _context(request, message="分享链接无效或已过期"),
            status_code=404,
        )
    try:
        context = _detail_context(session, itinerary_id)
    except BusinessError:
        return templates.TemplateResponse(
            request,
            "itinerary/not_found.html",
            _context(request, message="分享的行程不存在或已被删除"),
            status_code=404,
        )
    context["read_only"] = True
    return templates.TemplateResponse(
        request,
        "itinerary/detail.html",
        _context(request, **context),
    )


@router.get("/itineraries/{itinerary_id}", response_class=HTMLResponse)
def itinerary_detail(
    request: Request,
    itinerary_id: int,
    session: DbDep,
    tourist: OptionalTouristDep,
) -> HTMLResponse:
    """行程结果页（UC-04 / Issue #8）。

    双视图（时间轴 / 地图）都由服务端一次性下发，Alpine 只切 `display`，
    因此切换视图不会重新请求，也不会丢滚动位置。
    """
    templates: Jinja2Templates = request.app.state.templates
    try:
        context = _detail_context(session, itinerary_id)
    except BusinessError as exc:
        return templates.TemplateResponse(
            request,
            "itinerary/not_found.html",
            _context(request, message=exc.message),
            status_code=exc.resolved_status,
        )
    context["read_only"] = False
    return templates.TemplateResponse(
        request,
        "itinerary/detail.html",
        _context(request, tourist=tourist, **context),
    )


@router.get("/itineraries/{itinerary_id}/feedback", response_class=HTMLResponse)
def itinerary_feedback_form(
    request: Request,
    itinerary_id: int,
    session: DbDep,
    tourist: OptionalTouristDep,
) -> HTMLResponse:
    """行程反馈页（UC-07 / Issue #11）：星级 + 标签 + 文字，提交走 POST API。

    页面本身可匿名打开（便于从分享页进入），真正提交时由 API 要求登录。
    """
    templates: Jinja2Templates = request.app.state.templates
    rows = _load(session, [itinerary_id])
    if not rows:
        return templates.TemplateResponse(
            request,
            "itinerary/not_found.html",
            _context(request, message="行程不存在或已被删除"),
            status_code=404,
        )
    return templates.TemplateResponse(
        request,
        "feedback/form.html",
        _context(
            request,
            itinerary=rows[0],
            tags=list(ALLOWED_TAGS),
            tourist=tourist,
        ),
    )


@router.get("/itineraries/{itinerary_id}/activities/{activity_id}", response_class=HTMLResponse)
def activity_drawer(
    request: Request, itinerary_id: int, activity_id: int, session: DbDep
) -> HTMLResponse:
    """活动详情抽屉片段（Issue #8）。

    只返回被点开的那一个活动，首屏不下发全部详情——否则一份 4 天行程的
    HTML 会被地址、来源链接等低频字段撑大，首屏渲染反而变慢。
    """
    templates: Jinja2Templates = request.app.state.templates
    rows = _load(session, [itinerary_id])
    if not rows:
        return templates.TemplateResponse(
            request,
            "itinerary/not_found.html",
            _context(request, message="行程不存在或已被删除"),
            status_code=404,
        )
    itinerary = rows[0]
    found = None
    day = None
    for candidate_day in itinerary.day_plans:
        for activity in candidate_day.activities:
            if activity.id == activity_id:
                found = activity
                day = candidate_day
                break
        if found is not None:
            break
    if found is None or day is None:
        return templates.TemplateResponse(
            request,
            "itinerary/not_found.html",
            _context(request, message="活动不存在或已被删除"),
            status_code=404,
        )
    pois = {poi.id: poi for poi in PoiRepository().read_pois(session, itinerary.city)}
    poi = pois.get(found.poi_id)
    try:
        degraded = json.loads(itinerary.degraded_json or "[]")
    except (TypeError, ValueError):
        degraded = []
    crowd_demo = isinstance(degraded, list) and "traffic:demo" in degraded
    return templates.TemplateResponse(
        request,
        "itinerary/_activity_drawer.html",
        _context(
            request,
            activity={
                "id": found.id,
                "name": found.poi_name,
                "category": found.category,
                "start_time": hhmm(found.start_minute),
                "end_time": hhmm(found.end_minute),
                "cost": found.price,
                "travel_minutes": found.travel_minutes,
                "crowd_index": found.crowd_index,
                "crowd_demo": crowd_demo and found.crowd_index is not None,
                "locked": found.locked,
                "day_no": day.day_index + 1,
                "date": day.day_date.isoformat(),
                "address": getattr(poi, "address", None) if poi is not None else None,
                "lat": getattr(poi, "lat", None) if poi is not None else None,
                "lng": getattr(poi, "lng", None) if poi is not None else None,
            },
        ),
    )


@router.get("/itineraries/{itinerary_id}/adjust", response_class=HTMLResponse)
def adjustment_page(request: Request, itinerary_id: int, session: DbDep) -> HTMLResponse:
    """行程调整页（UC-05）。

    数据来自真实行程（UC-04 落库结果），不再使用写死的示例——
    「调整页显示的是别的城市的假行程」是现场演示最容易被问住的地方。
    """
    templates: Jinja2Templates = request.app.state.templates
    itinerary = session.get(Itinerary, itinerary_id)
    if itinerary is None:
        return templates.TemplateResponse(
            request,
            "itinerary/adjust_missing.html",
            _context(request, itinerary_id=itinerary_id),
            status_code=404,
        )

    # 预计花费必须与结果页同源（四类合计），否则同一个行程在详情页显示
    # ¥3255、进调整页变 ¥375。这里直接复用详情页的 `_to_out` 口径。
    summary = _to_out(itinerary, []).budget_summary
    estimated = summary.total if summary is not None else 0.0
    payload = {
        "id": itinerary.id,
        "title": itinerary.title,
        "city": itinerary.city,
        "budget": itinerary.budget,
        "estimated_cost": estimated,
        "days": [
            {
                "day": day.day_index + 1,
                "date": day.day_date.strftime("%Y-%m-%d"),
                "activities": [
                    {
                        "id": activity.id,
                        "poi_id": activity.poi_id,
                        "time": hhmm(activity.start_minute),
                        "name": activity.poi_name,
                        "category": activity.category,
                        "category_label": category_label(activity.category),
                        "cost": activity.price,
                        "locked": activity.locked,
                    }
                    for activity in day.activities
                ],
            }
            for day in itinerary.day_plans
        ],
    }
    return templates.TemplateResponse(
        request,
        "itinerary/adjust.html",
        _context(request, itinerary=payload),
    )


@router.get("/admin/strategy", response_class=HTMLResponse)
def admin_strategy(request: Request, session: DbDep) -> HTMLResponse:
    """策略参数配置页（UC-09 / SRS 第 5 章 S8）。

    页面首屏由服务端渲染（当前参数 + 版本列表），交互部分交给 Alpine：
    滑块实时求和、一键归一化、发布时的二次确认。**不做整页刷新提交**——
    权重和不为 1 时要保留用户已经调好的滑块位置，整页刷新会把它们重置回库里的值。
    """
    templates: Jinja2Templates = request.app.state.templates
    service = StrategyService(session)
    current = service.current()
    return templates.TemplateResponse(
        request,
        "admin/strategy.html",
        _context(
            request,
            current=current,
            versions=service.list_versions(),
            weights=current.weights,
            thresholds=current.thresholds,
            holiday_factors=current.holiday_factors,
            disabled_fallbacks=list(current.disabled_fallbacks),
            weight_labels=WEIGHT_LABELS,
            threshold_labels=THRESHOLD_LABELS,
        ),
    )


@router.get("/admin/poi", response_class=HTMLResponse)
def admin_poi_page(request: Request) -> HTMLResponse:
    """后台 POI 维护页（UC-08 / SRS 第 5 章 S7）。

    首屏壳子由服务端渲染，列表/筛选/编辑/导入走 `/api/admin/pois`，
    与前台演示数据共用一份 API，避免模板里再拼一份逻辑。
    """
    templates: Jinja2Templates = request.app.state.templates
    return templates.TemplateResponse(
        request,
        "admin/poi.html",
        _context(request),
    )
