"""行程生成接口（Issue #4 / UC-03）。

两个出口共用一个 service：

- `POST /api/itineraries/generate` —— JSON，给前端交互与接口测试用；
- `POST /api/itineraries/generate.fragment` —— HTML 片段，给服务端渲染的加载态页用。

**路由层不做业务判断**：只负责「请求体 → `Requirement`」和「结果 → 响应」。
阈值、可行性、打分全在 service / engine ——否则同一套规则在 JSON 与页面两个入口
各写一遍，迟早不一致。
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.adapters.traffic import get_traffic_adapter
from app.adapters.weather import get_weather_adapter, weather_text
from app.api.deps import plan_service_dep
from app.core.config import get_settings
from app.core.deps import DbDep
from app.core.errors import BusinessError, ErrorCode
from app.engine import geo
from app.engine.budget_iterator import BudgetIterator, CostInputs
from app.engine.protocols import Conflict, PlanContext, Requirement
from app.engine.selector import Poi
from app.models.itinerary import Itinerary, ItineraryDay
from app.schemas.common import ApiResponse
from app.schemas.itinerary import (
    ActivityOut,
    AdjustRequest,
    BudgetSummaryOut,
    ConflictOut,
    GenerateRequest,
    GenerateResponse,
    ItineraryOut,
    OutputDay,
    ReductionStepOut,
    hhmm,
)
from app.services.adjust_service import apply_adjustment
from app.services.plan_service import PlanService
from app.services.poi_catalog import category_label
from app.services.poi_repository import PoiRepository, available_cities, resolve_poi_refs
from app.services.strategy_service import StrategyService

logger = logging.getLogger(__name__)

router = APIRouter(tags=["itinerary"])

PlanServiceDep = Annotated[PlanService, Depends(plan_service_dep)]


# ----------------------------------------------------------------------
# 请求 → engine
# ----------------------------------------------------------------------
def _requirement(payload: GenerateRequest, pois: Sequence[Poi], session: Session) -> Requirement:
    """请求模型 → engine 的 `Requirement`。

    `budget` 原样传总预算：人均换算由 engine 做（`budget / party_size / days`），
    路由这边换算一次、engine 再换算一次的话，四舍五入会差几块钱。

    必去/必避同时接受 POI id 与景点名称：页面上用户看到的是「西湖」，
    只认 id 会让演示直接 400。名称在这里按该城市 POI 池解析成 id。
    """
    must_visit = resolve_poi_refs(payload.must_visit, pois, field="mustVisit")
    avoid_poi = resolve_poi_refs(payload.avoid_poi, pois, field="avoidPOI")
    clash = set(must_visit) & set(avoid_poi)
    if clash:
        raise BusinessError(
            code=ErrorCode.CONDITION_MUST_VISIT_CONFLICT,
            message=f"必去与必避指向同一批景点：{sorted(clash)}",
        )
    return Requirement(
        city=payload.dest_city,
        start_date=payload.start_date,
        days=payload.days,
        budget=payload.budget,
        party_size=payload.party_size,
        preference_tags=tuple(payload.preference_tags),
        party_type=payload.party_type,
        must_visit=tuple(must_visit),
        avoid_poi=tuple(avoid_poi),
        variant_count=payload.variant_count,
        pace=payload.pace,
        allow_repeat=payload.allow_repeat,
        arrival_time=payload.arrival_time,
        departure_time=payload.departure_time,
    )


def _city_center(pois: Sequence[Poi]) -> tuple[float | None, float | None]:
    """城市中心 = 该城 POI 的平均坐标。天气接口按经纬度查，不用城市名猜。"""
    valid = [poi for poi in pois if geo.has_coords(poi)]
    if not valid:
        return None, None
    return (
        sum(poi.lat for poi in valid) / len(valid),
        sum(poi.lng for poi in valid) / len(valid),
    )


def _context(requirement: Requirement, pois: Sequence[Poi], session: Session) -> PlanContext:
    """组装上下文：POI 池 + 当前生效的策略权重 + 天气预报 + 历史人流量。

    **权重每次生成都从 UC-09 的策略表取**（`StrategyService` 内部带 60 秒缓存，
    发布/回滚时主动失效），而不是在进程启动时读一次——这正是 AC-1
    「保存后 5 秒内新参数对新发起的规划生效」的实现方式。

    **天气在这里取一次**（Issue #86）：之前 `weather_by_day` 恒为空，
    BR-08 与天气权重 0.25 都没真正生效。取不到真实预报时适配器回落演示预报，
    并在 `degraded_sources` 里标 `weather:demo`，页面上会写明「演示天气」。

    **历史人流量同样在这里取一次**（Issue #86 演示源）：之前 `TrafficServerAdapter`
    从没接进同步生成链路，`history_volume_by_poi` 恒空，BR-09 与拥挤度权重 0.23
    全空转。现在按 POI 承载量取一次历史客流，由 `PlanService` 经 `engine.crowd`
    转成拥挤度；无真实服务时回落确定性演示人流并标 `traffic:demo`，页面写明
    「演示人流」，不把模拟数据冒充真实客流。
    """
    strategy = StrategyService(session).current()
    settings = get_settings()
    lat, lng = _city_center(pois)
    forecast = get_weather_adapter(settings).forecast(
        requirement.city,
        requirement.start_date,
        requirement.days,
        lat=lat,
        lng=lng,
    )
    traffic = get_traffic_adapter(settings).forecast(
        {poi.id: poi.capacity for poi in pois},
        requirement.start_date,
    )
    return PlanContext(
        requirement=requirement,
        pois=tuple(pois),
        strategy_weights=strategy.engine_weights(),
        weather_by_day={day: code for day, code in forecast.by_day.items()},
        history_volume_by_poi=traffic.volume_by_poi,
        degraded_sources=forecast.degraded + traffic.degraded,
    )


def _load_pois(session: Session, city: str) -> list[Poi]:
    """读目的地景点。空池时报「不支持该城市」并列出可用城市。"""
    pois = PoiRepository().read_pois(session, city)
    if pois:
        return pois
    supported = available_cities()
    preview = "、".join(supported[:12]) + ("等" if len(supported) > 12 else "")
    raise BusinessError(
        code=ErrorCode.PLAN_NO_CANDIDATE,
        message=f"暂不支持「{city}」：本地暂无该城市的景点数据。当前可用城市：{preview}",
    )


# ----------------------------------------------------------------------
# ORM → 响应
# ----------------------------------------------------------------------
def _load(session: Session, itinerary_ids: list[int]) -> list[Itinerary]:
    """按 id 重新查一遍，把三层关联一次性 load 出来。

    为什么不直接用 `service` 返回的对象：`with session.begin()` 退出后事务已提交，
    对象处于 detached 状态，访问 `day_plans` / `activities` 会抛 `DetachedInstanceError`
    （`expire_on_commit=False` 只保住已加载的属性，懒加载关系保不住）。
    重查一次带了 `selectinload`，总共 3 条 SQL，代价远小于「在事务里就把 DTO 拼好」
    带来的耦合——那样 service 就得认识 Pydantic。
    """
    stmt = (
        select(Itinerary)
        .where(Itinerary.id.in_(itinerary_ids))
        .options(selectinload(Itinerary.day_plans).selectinload(ItineraryDay.activities))
        .order_by(Itinerary.id)
    )
    return list(session.execute(stmt).scalars().all())


def _weather_view(itinerary: Itinerary) -> tuple[dict[int, str | None], dict[int, str | None]]:
    """给详情页补上每天的天气（Issue #86）。

    这里不落库：天气是「预报」，生成时算过一遍，展示时按同一 key 直接命中
    适配器缓存（1 小时）；取不到真实预报时用确定性演示预报，同一天永远是同一个结果。
    缓存过期也不会让页面上的天气和排程依据打架——演示源本身是确定性的。
    """
    forecast = get_weather_adapter(get_settings()).forecast(
        itinerary.city,
        itinerary.start_date,
        itinerary.days,
    )
    codes: dict[int, str | None] = {}
    texts: dict[int, str | None] = {}
    for day in itinerary.day_plans:
        codes[day.day_index] = forecast.code_of(day.day_date)
        texts[day.day_index] = weather_text(forecast, day.day_date)
    return codes, texts


def _to_out(itinerary: Itinerary, conflicts: list[Conflict]) -> ItineraryOut:
    day_warnings: dict[int, list[str]] = defaultdict(list)
    weather_codes, weather_texts = _weather_view(itinerary)
    # 拥挤度来自演示人流时，页面/接口要能标明来源，避免把模拟值当真实客流。
    try:
        degraded = json.loads(itinerary.degraded_json or "[]")
    except (TypeError, ValueError):
        degraded = []
    crowd_demo = isinstance(degraded, list) and "traffic:demo" in degraded
    for conflict in conflicts:
        # 只把「具体某一天」的冲突挂到那天；跨天冲突（如总预算超支）
        # 留在方案级，挂到某一天会让人以为那天有问题。
        if conflict.day_index is not None:
            day_warnings[conflict.day_index].append(conflict.message)

    must_ids = _must_visit_ids(itinerary)

    days = [
        OutputDay(
            day_index=day.day_index,
            day_no=day.day_index + 1,
            date=day.day_date,
            activities=[
                ActivityOut(
                    id=act.id,
                    poi_id=act.poi_id,
                    poi_name=act.poi_name,
                    category=act.category,
                    category_label=category_label(act.category),
                    must_visit=act.poi_id in must_ids,
                    start_time=hhmm(act.start_minute),
                    end_time=hhmm(act.end_minute),
                    start_minute=act.start_minute,
                    end_minute=act.end_minute,
                    cost=round(act.price, 2),
                    travel_minutes=act.travel_minutes,
                    long_transfer=act.long_transfer,
                    crowd_index=act.crowd_index,
                    crowd_shifted=act.crowd_shifted,
                    crowd_demo=crowd_demo and act.crowd_index is not None,
                    locked=act.locked,
                    warnings=list(day_warnings.get(day.day_index, ())),
                )
                for act in day.activities
            ],
            # 一天一个活动都没有 = 这天没排上，前端要显示「空闲」占位与建议
            free_slot=not day.activities,
            weather=weather_codes.get(day.day_index),
            weather_text=weather_texts.get(day.day_index),
            play_minutes=sum(max(0, act.end_minute - act.start_minute) for act in day.activities),
            span_minutes=(
                max(act.end_minute for act in day.activities)
                - min(act.start_minute for act in day.activities)
                if day.activities
                else 0
            ),
        )
        for day in itinerary.day_plans
    ]

    budget_view = _budget_view(itinerary, days)

    return ItineraryOut(
        id=itinerary.id,
        title=itinerary.title,
        status=itinerary.status,
        batch_id=itinerary.batch_id,
        city=itinerary.city,
        start_date=itinerary.start_date,
        day_count=itinerary.days,
        party_size=itinerary.party_size,
        budget=round(itinerary.budget, 2),
        # `totalCost` 是用户看到的“总花费”，必须包含住宿/餐饮/交通/门票四类；
        # `itinerary.total_cost` 是排程引擎落库时的门票合计，仅作历史字段保留。
        total_cost=round(budget_view[0].total, 2),
        total_minutes=itinerary.total_minutes,
        # 旧字段保留（前端 `plan_result.html` 仍读 `.ticket`），但口径改为与
        # `budget_summary.breakdown` 同源的四类，避免两套算法给出不同数字。
        budget_breakdown=dict(budget_view[0].breakdown),
        reasons=_parse_reasons(itinerary.reasons_json),
        conflicts=[
            ConflictOut(code=c.code, message=c.message, severity=c.severity, day_index=c.day_index)
            for c in conflicts
        ],
        days=days,
        arrival_time=itinerary.arrival_time,
        departure_time=itinerary.departure_time,
        budget_summary=budget_view[0],
        budget_suggestions=list(budget_view[1]),
        reduction_steps=budget_view[2],
    )


def _budget_view(
    itinerary: Itinerary, days: list[OutputDay]
) -> tuple[BudgetSummaryOut, tuple[str, ...], list[ReductionStepOut]]:
    """用 #7 的预算/降本引擎算四类汇总、降本建议与迭代步骤（Issue #7）。

    `ticket_total` 取真实门票之和；住宿/餐饮/交通由 `CostInputs` 按
    `budget.py` 的常量估算（`estimated=True`）。迭代上限读配置
    `strategy_max_iteration`（默认 30，与 STRATEGY_MAX_ITERATION 一致）。

    返回三元组：汇总、建议文本、步骤记录。超支时 `over_budget/overspend`
    由 `BudgetSummaryOut` 带给前端渲染橙色预警条。
    """
    ticket_total = _ticket_cost(days)
    travel_minutes = sum(a.travel_minutes for d in days for a in d.activities)
    max_iterations = get_settings().strategy_max_iteration

    # 三个方案按体验档位区分，而不是只换一个门票权重：
    # 省钱：经济住宿 + 简餐；均衡：默认档；舒适：品质住宿 + 较好餐饮，允许超预算。
    title = itinerary.title or ""
    if "省钱" in title:
        hotel_rate, meal_rate, allow_over_budget = 180.0, 90.0, False
    elif "舒适" in title:
        hotel_rate, meal_rate, allow_over_budget = 450.0, 180.0, True
    else:
        hotel_rate, meal_rate, allow_over_budget = 300.0, 120.0, False

    result = BudgetIterator(max_iterations=max_iterations).iterate(
        CostInputs(
            ticket_total=ticket_total,
            days=itinerary.days,
            party_size=itinerary.party_size,
            travel_minutes=travel_minutes,
            hotel_rate=hotel_rate,
            meal_rate=meal_rate,
            allow_over_budget=allow_over_budget,
        ),
        budget=itinerary.budget,
    )
    summary = result.summary
    out = BudgetSummaryOut(
        breakdown=summary.breakdown,
        percent=summary.breakdown_percent,
        total=summary.total,
        budget=summary.budget,
        remaining=summary.remaining,
        usage_rate=summary.usage_rate,
        over_budget=summary.over_budget,
        overspend=summary.overspend,
        pending=list(summary.pending),
        estimated=list(summary.estimated),
    )
    steps = [
        ReductionStepOut(order=s.order, action=s.action, detail=s.detail, saved=s.saved)
        for s in result.steps
    ]
    return out, result.suggestions, steps


def _ticket_cost(days: list[OutputDay]) -> float:
    return round(sum(a.cost for d in days for a in d.activities), 2)


def _must_visit_ids(itinerary: Itinerary) -> set[int]:
    """行程里记录的「用户点名必去」景点 id；老数据没有这一列内容时按空处理。"""
    raw = getattr(itinerary, "must_visit_json", "") or "[]"
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return set()
    if not isinstance(parsed, list):
        return set()
    return {int(item) for item in parsed if str(item).lstrip("-").isdigit()}


def _parse_reasons(raw: str) -> list[dict[str, str]]:
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        # 历史数据里可能有手改坏的 JSON；记一条日志、按空处理，
        # 不要因为「推荐理由坏了」就让整个行程打不开。
        logger.warning("reasons_json 解析失败，按空处理：%r", raw[:120])
        return []
    if not isinstance(parsed, list):
        return []
    return [r for r in parsed if isinstance(r, dict)]


# ----------------------------------------------------------------------
# JSON 接口
# ----------------------------------------------------------------------
@router.post(
    "/itineraries/generate",
    response_model=ApiResponse[GenerateResponse],
    summary="生成行程（返回 1–3 套方案）",
)
def generate_itinerary(
    payload: GenerateRequest, session: DbDep, service: PlanServiceDep
) -> ApiResponse[GenerateResponse]:
    pois = _load_pois(session, payload.dest_city)
    requirement = _requirement(payload, pois, session)
    context = _context(requirement, pois, session)
    # `_context` 会读取策略参数；SQLAlchemy 的 autobegin 会让 session 处于事务中，
    # 而 PlanService.generate 自己用 `with session.begin()` 开写事务。两者不能嵌套，
    # 这里先结束只读事务（上下文中只有纯 dataclass，不依赖 ORM 对象）。
    if session.in_transaction():
        session.rollback()

    result = service.generate(session, requirement, context=context)
    ids = [plan.itinerary.id for plan in result.plans]
    conflicts = {plan.itinerary.id: plan.conflicts for plan in result.plans}

    return ApiResponse.ok(
        GenerateResponse(
            itineraries=[_to_out(it, conflicts[it.id]) for it in _load(session, ids)],
            degraded=result.degraded,
            duration_ms=result.duration_ms,
        )
    )


@router.get(
    "/itineraries/{itinerary_id}",
    response_model=ApiResponse[ItineraryOut],
    summary="查询一套已生成的行程",
)
def get_itinerary(itinerary_id: int, session: DbDep) -> ApiResponse[ItineraryOut]:
    """详情接口（UC-04 / Issue #8）。

    生成接口把行程落库后，结果页只拿 id 回查，既避免把整份行程塞进
    sessionStorage，也让刷新页面后还能看到同一套方案。
    冲突不落库，因此这里按「无已知冲突」返回；需要冲突时由生成接口的
    响应携带，页面不会伪造冲突。
    """
    rows = _load(session, [itinerary_id])
    if not rows:
        raise BusinessError(ErrorCode.NOT_FOUND, message="行程不存在或已被删除")
    return ApiResponse.ok(_to_out(rows[0], []))


@router.post(
    "/itineraries/{itinerary_id}/adjust",
    response_model=ApiResponse[ItineraryOut],
    summary="保存行程调整（排序 / 删除 / 替换 / 锁定）",
)
def adjust_itinerary(
    itinerary_id: int, payload: AdjustRequest, session: DbDep
) -> ApiResponse[ItineraryOut]:
    """UC-05 的保存动作：把调整页上的顺序、删除、替换、锁定写回行程。

    返回保存后的完整行程（含重排后的时间轴与四类费用），页面据此刷新，
    不再出现「本地调整不提交」这种只能看不能存的假交互。
    """
    rows = _load(session, [itinerary_id])
    if not rows:
        raise BusinessError(ErrorCode.NOT_FOUND, message="行程不存在或已被删除")
    itinerary = rows[0]
    city_pois = PoiRepository().read_pois(session, itinerary.city)
    apply_adjustment(session, itinerary, payload, city_pois)
    session.commit()
    # 同一 session 里 day_plans / activities 的集合已经加载过，提交后仍是旧顺序；
    # 全部过期再查一次，返回的才是数据库里按新 start_minute 排好的时间轴。
    session.expire_all()
    refreshed = _load(session, [itinerary_id])
    return ApiResponse.ok(_to_out(refreshed[0], []))


def _form_to_payload(form: object) -> dict[str, object]:
    """`application/x-www-form-urlencoded` → `GenerateRequest` 能吃的 dict。

    两个坑：

    - `preferenceTags` 是复选框，同名多值，`form.getlist()` 才是完整的；
      用 `form["preferenceTags"]` 只会拿到最后一个。
    - 表单里所有值都是字符串，`budget="6000"` 交给 Pydantic 能自动转，
      但空字符串转 `int` 会报错，所以空值统一丢掉，让字段走默认值。
    """
    getlist = getattr(form, "getlist", None)
    data: dict[str, object] = {}
    for key in form:  # type: ignore[attr-defined]
        if getlist is not None and key == "preferenceTags":
            data[key] = [v for v in getlist(key) if v]
            continue
        if key in ("mustVisit", "avoidPOI"):
            # 页面上是一个输入框，用户用逗号/顿号/空格分隔，可能填名称也可能填 id
            raw = str(form[key])  # type: ignore[index]
            parts = [part.strip() for part in raw.replace("、", ",").replace("，", ",").split(",")]
            values = [part for part in parts if part]
            if values:
                data[key] = values
            continue
        raw = form[key]  # type: ignore[index]
        if isinstance(raw, str) and not raw.strip():
            continue
        data[key] = raw
    return data


# ----------------------------------------------------------------------
# HTMX 片段
# ----------------------------------------------------------------------
@router.post(
    "/itineraries/generate.fragment",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="生成行程（HTMX 片段）",
)
async def generate_fragment(
    request: Request, session: DbDep, service: PlanServiceDep
) -> HTMLResponse:
    """HTMX 版：成功返回结果片段，业务失败也返回**200 + 错误片段**。

    三处与 JSON 接口不同的地方，都是 HTMX 的行为逼出来的：

    1. **不接收 `payload: GenerateRequest`**。HTMX 对 `<form>` 默认发
       `application/x-www-form-urlencoded`，而 Pydantic 模型只从 JSON body 取值，
       声明成参数会得到 `PARAM_INVALID: Input should be a valid dictionary`。
       这里从 `request.form()` 手工转成 dict，再交给同一个模型校验，规则不重复。
    2. **必须是 `async def`**：`request.form()` 是协程。
    3. **业务失败返回 200**。HTMX 默认不 swap 非 2xx 的响应体，
       若让 `BusinessError` 冒到异常处理器，`hx-target` 会被清空，用户什么都看不到。
       这是「需要降级」的特定异常，不属于「把异常吞掉不报」。
    """
    templates = request.app.state.templates
    try:
        form = await request.form()
        payload = GenerateRequest.model_validate(_form_to_payload(form))
        pois = _load_pois(session, payload.dest_city)
        requirement = _requirement(payload, pois, session)
        context = _context(requirement, pois, session)
        if session.in_transaction():
            session.rollback()
        result = service.generate(session, requirement, context=context)
    except ValidationError as exc:
        # 表单校验失败也要渲染成片段，否则用户看到的是一屏 JSON
        details = [
            {"field": ".".join(str(p) for p in err["loc"]), "reason": str(err["msg"])}
            for err in exc.errors()
        ]
        return HTMLResponse(
            templates.get_template("partials/generate_error.html").render(
                request=request,
                code=ErrorCode.PARAM_INVALID.value,
                message="请检查填写的内容",
                details=details,
            )
        )
    except BusinessError as exc:
        logger.info("页面生成失败 %s: %s", exc.code.value, exc.message)
        return HTMLResponse(
            templates.get_template("partials/generate_error.html").render(
                request=request,
                code=exc.code.value,
                message=exc.message,
                details=[{"field": d.field, "reason": d.reason} for d in exc.details],
            )
        )

    ids = [plan.itinerary.id for plan in result.plans]
    conflicts = {plan.itinerary.id: plan.conflicts for plan in result.plans}
    return HTMLResponse(
        templates.get_template("partials/plan_result.html").render(
            request=request,
            plans=[_to_out(it, conflicts[it.id]) for it in _load(session, ids)],
            degraded=result.degraded,
            duration_ms=result.duration_ms,
        )
    )
