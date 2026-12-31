"""时间轴装箱与硬约束（Issue #6）。

把候选 POI 按评分贪心装进每天的行程，逐日输出 `DayPlan`。

硬约束（BR-06 ~ BR-09）：
- BR-06 单日活动总时长（含通勤）≤ 10 小时；连续步行 ≤ 90 分钟；
- BR-07 相邻活动通勤 > 60 分钟时该活动标 `long_transfer=True`；
- BR-08 暴雨 / 大风（≥6 级）/ 高温（≥38℃）不得安排户外类 POI；
- BR-09 拥挤度 ≥ 80 的 POI 不得安排在 10:00–15:00。

三个「时段常量」集中放在本模块顶部，改作息只改一处：
用餐 11:30–13:00、17:30–19:00，每 90 分钟步行强制休息 15 分钟。

**纯净层**：不 import adapters / models / SQLAlchemy。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, time, timedelta

from app.engine import geo
from app.engine.party import is_family
from app.engine.scorer import (
    OUTDOOR_CATEGORIES,
    Scorer,
    TouristProfile,
    Weights,
    is_outdoor,
    is_weather_hostile,
)
from app.engine.selector import Candidate, Poi

# ---------------------------------------------------------------- 时段常量
LUNCH_START: time = time(11, 30)
LUNCH_END: time = time(13, 0)
DINNER_START: time = time(17, 30)
DINNER_END: time = time(19, 0)
LUNCH_MINUTES = 60
DINNER_MINUTES = 60

# BR-06
DAILY_LIMIT_MINUTES = 10 * 60
CONTINUOUS_WALK_LIMIT = 90
REST_MINUTES = 15

# 每天玩多久由用户选：轻度（白天半天）/ 标准（到晚饭后）/ 密集（早到晚）。
# 上限算的是「当天从第一个点到最后一个点」的跨度，含午餐、晚饭与通勤。
# 关键教训：上限给到 19:00 时，博物馆 17:00–17:30 就关门，后半段只能空着——
# 用户选了「10 小时」实际只排到 4.5 小时，观感就是「选什么都没用」。
# 所以标准档放宽到 21:00，让晚饭后再补一个 20:00 后才关门的街区/公园。
PACE_LIMIT_MINUTES = {
    "LIGHT": 8 * 60,
    "STANDARD": 12 * 60,
    "INTENSE": 810,
}
PACE_MAX_ACTIVITIES = {
    "LIGHT": 3,
    "STANDARD": 5,
    "INTENSE": 6,
}
# 每个景点停多久。轻松档看得细一点，密集档走马观花——
# 不缩短单点时长，博物馆都 17:00 关门，密集档排不出跟标准档的差别。
PACE_VISIT_MINUTES = {
    "LIGHT": 90,
    "STANDARD": 90,
    "INTENSE": 70,
}
DEFAULT_PACE = "STANDARD"
# 允许重复时，第二次及以后再去同一个点的评分折扣：
# 不打折会让「全城评分最高的那个点」霸占每一天。
REPEAT_DECAY = 0.72

# BR-07
MUST_VISIT_BONUS = 10.0
# 必去项之间也要分先后，但只在「必去数 > 这趟能排的点位数」时启用。
# 现状是所有必去一律 +10，等于先到先得：最后被挤掉的往往是门票最高、
# 白天限时、一去大半天的那个——恰好是用户专程想去的目的地（例如武功山
# 风景名胜区），留下来的却是顺路的免费公园和夜里还能进的温泉。
# 用户看到「都到山脚泡温泉了，山却被放弃」，结论就是「规划得不合理」。
MUST_TIER_PAID = 4.0
MUST_TIER_DAYTIME = 3.0
# 地理分团后的「本团」加成：够大才压得住就近串联，又不能盖过必去本身的加成。
DAY_CLUSTER_BONUS = 6.0
# 空档惩罚：把候选顺延太久（错峰/开门晚）会让上午整段空掉，等于白占一个位置。
IDLE_PENALTY_PER_30MIN = 2.0
IDLE_PENALTY_CAP = 8.0
# 选片区中心时的去重半径：比「一天片区半径（15km）」小，否则市区和邻县
# 会被并成一个团，一天装 10 个点、别的天全空。
SEED_MIN_APART_KM = 8.0
LONG_TRANSFER_MINUTES = 60

# 地理片区约束（Issue #86）。原来的实现里所有点都按 30 分钟通勤算，
# 距离这一维被抹平，才会出现「城东和城西排进同一个上午」。
# 同一天的活动默认落在同一片区内，超出留给别的天；单段跨距另有硬上限。
DAY_RADIUS_KM = 15.0  # 单日片区半径（同一天活动的最近邻距离上限）
DAY_RADIUS_RELAXED_KM = 40.0  # 当天不足 2 个活动时的放宽半径，避免空天
MAX_LEG_KM = 50.0  # 相邻两个活动的单段跨距上限
# 就近串联的评分折扣：离当天已排点越远，排序越靠后（最多扣 0.30 分）。
GEO_PENALTY_PER_KM = 0.02
GEO_PENALTY_CAP = 0.30

# BR-09
CROWD_BUSY_THRESHOLD = 80
CROWD_BUSY_WINDOW_START = time(10, 0)
CROWD_BUSY_WINDOW_END = time(15, 0)
# 只有在这个时刻之前入园才值得错峰；之后入园已过高峰，别整段后移。
CROWD_SHIFT_CUTOFF = 12 * 60

# 参观一个 POI 的默认时长。真实版本应按 POI 热度/面积分档，
# 课程阶段用 90 分钟统一，注释清楚即可，不要假装有数据支撑。
DEFAULT_VISIT_MINUTES = 90
MIN_ACTIVITIES_PER_DAY = 2
# 夜场补位：17:00 后博物馆基本都关门，但街区/公园开到 21:00–22:00。
# 当天还有空窗时优先补这类点，否则「每天 10 小时」的窗口后半段全是空白。
EVENING_CLOSE_MINUTE = 20 * 60


class PackError(Exception):
    """装箱无法满足硬约束。"""


@dataclass(frozen=True)
class Activity:
    """行程中的一个活动（不含用餐与休息，那些只记账不产出 Activity）。"""

    poi_id: int
    name: str
    category: str
    start: time
    end: time
    price: float
    crowd_index: int | None
    travel_minutes: int = 0
    long_transfer: bool = False
    score: float = 0.0
    crowd_shifted: bool = False

    @property
    def duration_minutes(self) -> int:
        return _minutes(self.end) - _minutes(self.start)


@dataclass
class DayPlan:
    """一天的行程。"""

    day: date
    activities: list[Activity] = field(default_factory=list)
    free_slot: bool = False
    free_slot_hint: list[str] = field(default_factory=list)
    total_minutes: int = 0
    # 当天所有活动的最大两两距离（公里）；不足两点或坐标缺失时为 0。
    # 用于推荐理由里说明「这一天在多大范围内活动」，让用户看得出是按片区排的。
    span_km: float = 0.0

    @property
    def activity_count(self) -> int:
        return len(self.activities)

    @property
    def cost(self) -> float:
        return sum(a.price for a in self.activities)


@dataclass(frozen=True)
class PlanResult:
    """一套完整方案。"""

    days: tuple[DayPlan, ...]
    reasons: tuple[str, ...]
    weights: Weights
    poi_ids: frozenset[int]

    @property
    def total_cost(self) -> float:
        return sum(d.cost for d in self.days)


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def _time_of(minutes: int) -> time:
    """把分钟数转回 time；超过 24 点则截断到 23:59（BR-06 会先拦住这种溢出）。"""
    minutes = max(0, min(minutes, 24 * 60 - 1))
    return time(minutes // 60, minutes % 60)


def _overlaps(start: int, end: int, win_start: time, win_end: time) -> bool:
    ws, we = _minutes(win_start), _minutes(win_end)
    return start < we and end > ws


def _in_busy_window(start: int, end: int) -> bool:
    return _overlaps(start, end, CROWD_BUSY_WINDOW_START, CROWD_BUSY_WINDOW_END)


def _must_priority(poi: Poi) -> float:
    """容量不够时给必去项排序：越难替代的点越先占位。

    - 要买票（price > 0）= 专程前往的目的地，顺路逛到的不收费公园不算；
    - 18:00 前关门 = 只能排白天，窗口最窄；一旦上午被别的点占掉就补不回来，
      而 23:00 才关门的温泉/夜市永远还有晚上这次机会。

    两个信号都取自 POI 自身数据，不需要额外维护「景点等级」字段。
    """
    bonus = MUST_VISIT_BONUS
    if poi.price and poi.price > 0:
        bonus += MUST_TIER_PAID
    if _minutes(_parse_time(poi.close_time)) <= 18 * 60:
        bonus += MUST_TIER_DAYTIME
    return bonus


def weather_for(weather_by_day: Mapping[date | None, str], day: date) -> str | None:
    """取某天天气：先精确匹配，再退到 `None` 键的默认值。

    两者都没有时返回 `None`，表示数据源降级、天气未知。未知天气按中性值处理，
    不禁止户外，但会在推荐理由里提示“未做天气校验”；只有明确的暴雨/大风/高温
    才触发 BR-08 禁排户外。
    """
    if day in weather_by_day:
        return weather_by_day[day]
    return weather_by_day.get(None)


@dataclass(frozen=True)
class _Slot:
    """试排产生的一个可行时段（内部用，不对外导出）。"""

    cand: Candidate
    arrive: int
    end: int
    travel: int
    shifted: bool
    walk_after: int
    score: float
    # 仅表示「因 BR-09 拥挤度而错峰」，与开门时间/午休顺延区分开，
    # 否则 build_reasons() 会把「14:00 才开门」误报成「已避开人流高峰」。
    crowd_shifted: bool = False


class Packer:
    """按天贪心装箱。

    每个候选按「当前时间点」重新评分（因为通勤项依赖上一个 POI），
    取分最高且能通过硬约束的那个放进去；放不进去就试下一个。
    """

    def __init__(
        self,
        scorer: Scorer | None = None,
        *,
        visit_minutes: int = DEFAULT_VISIT_MINUTES,
    ) -> None:
        self.scorer = scorer or Scorer()
        self.visit_minutes = visit_minutes

    # ------------------------------------------------------------ 对外入口
    def plan(
        self,
        *,
        start_date: date,
        days: int,
        candidates: Sequence[Candidate],
        tourist: TouristProfile,
        weather_by_day: Mapping[date | None, str],
        travel_minutes: Mapping[tuple[int, int], int] | None = None,
        day_start: time = time(9, 0),
        party_size: int | None = None,
        must_poi_ids: frozenset[int] = frozenset(),
        daily_limit_minutes: int = DAILY_LIMIT_MINUTES,
        pace_max_activities: int | None = None,
        allow_repeat: bool = False,
        arrival_time: str | None = None,
        departure_time: str | None = None,
    ) -> PlanResult:
        """生成一套方案。

        `weather_by_day` 支持用 `None` 作为「其余各天的默认天气」。
        查不到天气时按中性值处理并保留户外候选，理由会提示未做天气校验；只有明确
        的恶劣天气才按 BR-08 禁排户外。
        `party_size` 会按人数和人均预算调整每日排点节奏（多人/预算紧时每天 2 个点），
        避免把“便宜”直接等同于“塞满”。

        `arrival_time` / `departure_time` 是「首日几点到、末日几点走」：
        原来四天行程一律 09:00 开始、按整天排，用户 14:00 才落地就被排了
        上午两个点，最后一天 12:00 的高铁也照样排到下午。
        """
        if days < 1:
            raise ValueError("days 必须 >= 1")

        matrix = travel_minutes or {}
        remaining = list(candidates)
        day_plans: list[DayPlan] = []
        max_activities: int | None = pace_max_activities
        # 亲子团型只看**用户显式选的团型**。景点标签里的「亲子」只说明这个点
        # 适合带娃去，不代表这一家人带娃——曾经拿标签推断团型，导致用户在地图
        # 上勾了几个科技馆/博物馆，就被自动降成「每天 2 个点」，他选的
        # 「每天 10 小时」形同虚设。
        # 团型判定统一走 `party.is_family()`：条件页传的是 `FAMILY`，老代码里
        # 写的是「亲子」，这里再写死一个字符串就又是「选了家庭却没降档」。
        family_mode = is_family(tourist.party_type)
        # 人多/预算紧不再直接砍掉活动数量：用户选了几小时，就该按几小时排。
        # 亲子团型是唯一例外——带小孩硬塞满一天是真难受，最多降到「轻松」档。
        if family_mode and (max_activities is None or max_activities > 2):
            max_activities = 2
        per_day_cap = max_activities or PACE_MAX_ACTIVITIES[DEFAULT_PACE]
        # 勾的必去点比「天数 × 每天上限」还多时，光按评分一天一天抢位置，最后
        # 被挤掉的往往是最远但也最想去的那个景区——而顺路的温泉被塞进别的片区
        # 当夜场补位。改成先按地理把必去点分成「一天一团」，再让每天优先排自己
        # 那一团，最后被裁掉的是同片区里排在后面的点，不是隔壁片区的主景区。
        must_by_day = self._cluster_must(candidates, days, must_poi_ids, per_day_cap)
        # 允许重复时，已经去过的点仍然留在池子里；
        # 但要记住它们，后面几天再排时按 `REPEAT_DECAY` 降权。
        visited: set[int] = set()

        # 额度承接：某天既排不满（天气禁排、片区里点太少）又没有更好选择时，
        # 把没用掉的额度留给后面的天，而不是让「后两天时间这么空，却还有一堆
        # 没排进去」。上限只多给 2 个，别把轻松档直接排成密集档。
        # 亲子团型例外：带娃的日子本来就该留白，前面空出来的额度一旦承接过去，
        # 「每天最多 2 个」就会被加成 3–4 个，等于没降档（演示版实测 4 天里
        # 有 1 天排了 3 个）。
        carry = 0
        for offset in range(days):
            current_day = start_date + timedelta(days=offset)
            weather = weather_for(weather_by_day, current_day)
            # 首日几点到、末日几点走：不填就按标准 09:00 起、按强度时长收。
            start_today = day_start
            limit_today = daily_limit_minutes
            if offset == 0 and arrival_time:
                start_today = max(start_today, _parse_time(arrival_time))
            if offset == days - 1 and departure_time:
                limit_today = min(
                    limit_today,
                    _minutes(_parse_time(departure_time)) - _minutes(start_today),
                )
            plan = self._plan_one_day(
                day=current_day,
                candidates=remaining,
                tourist=tourist,
                weather=weather,
                matrix=matrix,
                day_start=start_today,
                max_activities=(None if max_activities is None else max_activities + carry),
                must_poi_ids=must_poi_ids,
                preferred_ids=must_by_day[offset] if must_by_day else frozenset(),
                clustered=bool(must_by_day),
                # 只有最后一天才允许为「不空天」放宽片区：
                # 前面几天放宽会把远点硬塞进来，而它本可以留给后面的天。
                relax_allowed=offset == days - 1,
                day_limit_minutes=limit_today,
                repeat_ids=frozenset(visited),
            )
            day_plans.append(plan)
            if max_activities is not None:
                if family_mode:
                    carry = 0
                else:
                    carry = max(-2, min(2, carry + max_activities - plan.activity_count))
            used = {a.poi_id for a in plan.activities}
            if allow_repeat:
                # 用户明确选了「可以再去同一个地方」：池子不动，只记录去过
                visited |= used
            else:
                # 默认仍是一次行程内不重复
                remaining = [c for c in remaining if c.poi.id not in used]

        reasons = build_reasons(
            day_plans,
            weather_by_day,
            self.scorer.weights,
            day_limit_minutes=daily_limit_minutes,
            allow_repeat=allow_repeat,
        )
        poi_ids = frozenset(a.poi_id for d in day_plans for a in d.activities)
        return PlanResult(
            days=tuple(day_plans),
            reasons=reasons,
            weights=self.scorer.weights,
            poi_ids=poi_ids,
        )

    # ------------------------------------------------------------ 地理分团
    def _cluster_must(
        self,
        candidates: Sequence[Candidate],
        days: int,
        must_poi_ids: frozenset[int],
        per_day_cap: int,
    ) -> list[frozenset[int]] | None:
        """必去点装不下时，按地理把它们分成「一天一团」。

        只解决一个具体毛病：4 天、每天 3 个点，用户勾了 15 个，结果最远的
        武功山被评分淘汰，而同属武功山片区的温泉被当成夜场补位塞进莲花县那天。
        办法是按密度挑出 `days` 个片区中心，再按最近原则把必去点
        归团，让每一天优先排自己团里的点——同片区的自然成组，跨片区的插不进来。

        返回 `None` 表示不需要分团（勾的点排得下、或坐标不足以分团），
        此时完全走原来的单池逻辑。
        """
        if len(must_poi_ids) <= days * per_day_cap:
            return None
        located = [c.poi for c in candidates if c.poi.id in must_poi_ids and geo.has_coords(c.poi)]
        if len(located) < days:
            return None

        def _d(p: Poi, q: Poi) -> float:
            return geo.pair_km(p, q) or 0.0

        # 种子怎么挑决定成败：只按「离质心最远」挑，市区 6 个点挤成一团却
        # 一个种子都拿不到，那一整片就被判出局；而按「半径内还有几个没归属
        # 的点」挑，最密集的市区先占一个种子，郊区的景区再各占一个。
        seeds: list[Poi] = []
        pool = list(located)
        while len(seeds) < days and pool:
            seed = max(
                pool,
                key=lambda q: (
                    sum(1 for r in pool if _d(q, r) <= DAY_RADIUS_KM),
                    -q.id,
                ),
            )
            seeds.append(seed)
            pool = [q for q in pool if _d(q, seed) > SEED_MIN_APART_KM]
        buckets: list[set[int]] = [set() for _ in seeds]
        for poi in located:
            near = min(range(len(seeds)), key=lambda i: (_d(poi, seeds[i]), i))
            buckets[near].add(poi.id)
        return self._allocate_days(buckets, days, per_day_cap)

    @staticmethod
    def _allocate_days(
        buckets: Sequence[set[int]], days: int, per_day_cap: int
    ) -> list[frozenset[int]]:
        """把片区团摊到 `days` 天上：点数多的团占多天。

        原来一片区只配一天，城里 7 个点也挤在一天（装 3 个、丢 4 个），
        而 100 公里外的龙南只有 1 个点却独占一天——两头都浪费。改成按
        「点数 ÷ 每天上限」向上取整分天数，团不够分的时候宁可让远处的
        小团降级成普通候选，也不让它空占一天。
        """
        slots: list[frozenset[int]] = [frozenset() for _ in range(days)]
        groups = [b for b in buckets if b]
        # 点数多的团先挑天；同样多时按 POI id 稳定排序，保证结果可复现。
        groups.sort(key=lambda b: (-len(b), min(b)))
        left = days
        for index, bucket in enumerate(groups):
            groups_left = len(groups) - index
            need = max(1, -(-len(bucket) // max(1, per_day_cap)))
            alloc = max(0, min(need, left - (groups_left - 1)))
            for day_index in [d for d in range(days) if not slots[d]][:alloc]:
                slots[day_index] = frozenset(bucket)
            left -= alloc
        return slots

    # ------------------------------------------------------------ 单日
    def _plan_one_day(
        self,
        *,
        day: date,
        candidates: Sequence[Candidate],
        tourist: TouristProfile,
        weather: str | None,
        matrix: Mapping[tuple[int, int], int],
        day_start: time,
        max_activities: int | None = None,
        must_poi_ids: frozenset[int] = frozenset(),
        relax_allowed: bool = True,
        day_limit_minutes: int = DAILY_LIMIT_MINUTES,
        repeat_ids: frozenset[int] = frozenset(),
        preferred_ids: frozenset[int] = frozenset(),
        clustered: bool = False,
    ) -> DayPlan:
        plan = DayPlan(day=day)
        cursor = _minutes(day_start)
        day_limit = _minutes(day_start) + day_limit_minutes
        prev: Poi | None = None
        walking_since_rest = 0
        pool = list(candidates)
        # 当天已排的 POI（带坐标），用于片区半径与就近评分。
        day_pois: list[Poi] = []
        # 0 = 严格片区半径；1 = 放宽（当天不足 2 个活动）；2 = 不限片区（保底不空天）。
        relax = 0
        evening_used = False

        while cursor < day_limit and (
            max_activities is None or len(plan.activities) < max_activities
        ):
            cursor = self._skip_meal(cursor)
            if cursor >= day_limit:
                break

            best: _Slot | None = None
            for cand in pool:
                slot = self._fit(
                    cand,
                    cursor=cursor,
                    prev=prev,
                    weather=weather,
                    matrix=matrix,
                    day_limit=day_limit,
                    walking_since_rest=walking_since_rest,
                    day_pois=day_pois,
                    relax=relax,
                )
                if slot is None:
                    continue

                breakdown = self.scorer.score(
                    cand,
                    tourist=tourist,
                    weather=weather,
                    prev=prev,
                    travel_minutes=slot.travel,
                )
                total = breakdown.total
                # 必去项是用户硬要求：同一天里只要装得下就先装它，
                # 不然「均衡线」会为了少跑几公里把它挤掉。分过团以后，别的天
                # 的团不再加这份加成，否则又会出现「莲花那天顺路去武功山泡温泉」
                # 这种跨区拼盘；本团的点还额外优先，保证同片区成组。
                if cand.poi.id in must_poi_ids and not (
                    clustered and cand.poi.id not in preferred_ids
                ):
                    total += MUST_VISIT_BONUS
                    if clustered:
                        total += DAY_CLUSTER_BONUS + (_must_priority(cand.poi) - MUST_VISIT_BONUS)
                # 就近串联：同一天里离已排点越远，排序越靠后。
                total -= self._geo_penalty(cand.poi, day_pois)
                # 顺延出来的空档同样要扣分：错峰把 09:00 的点推到 15:00，
                # 上午就没了；等它 15:00 结束，这一天也只剩一个点。
                idle = slot.arrive - (cursor + slot.travel)
                if idle > 30:
                    total -= min(IDLE_PENALTY_CAP, (idle - 30) / 30 * IDLE_PENALTY_PER_30MIN)
                if cand.poi.id in repeat_ids:
                    # 允许重复时，把「已经去过」的点降权：还能排进来，
                    # 但不会因为分高就把每一天都占满。
                    total *= REPEAT_DECAY
                if best is None or total > best.score:
                    best = replace(slot, score=total)

            if best is None:
                if relax_allowed and relax < 2 and len(plan.activities) < MIN_ACTIVITIES_PER_DAY:
                    # 片区太严导致最后一天只有 0–1 个点：放宽一次再找，
                    # 宁可多跑几公里，也不要让整趟行程少一天。
                    relax += 1
                    continue
                if (
                    not evening_used
                    and len(plan.activities) >= MIN_ACTIVITIES_PER_DAY
                    and day_limit - cursor >= self.visit_minutes
                ):
                    # 白天能看的都看完了、窗口后半段还空着：补 20:00 后仍开着的点
                    # （街区/公园/夜市），片区放宽到 40 公里。补位可以连续做，
                    # 直到 cap 或当天时间用完——「密集」档靠这一段才排得满。
                    evening_pool = [
                        c
                        for c in pool
                        if _minutes(_parse_time(c.poi.close_time)) >= EVENING_CLOSE_MINUTE
                    ]
                    # 只收窄一次：收窄后 pool 就是夜场池，后面的循环会自己往下排，
                    # 再进这个分支只会原地打转（曾经在这里死循环）。
                    relax = max(relax, 1)
                    evening_used = True
                    if evening_pool:
                        pool = evening_pool
                        continue
                break

            # 推到开放时间 / 用餐结束 / 拥挤错峰之后，中间的空档算自由时间，
            # 但仍然不能超过单日上限。
            if best.arrive >= day_limit:
                break

            poi = best.cand.poi
            arrive, end = best.arrive, best.end

            plan.activities.append(
                Activity(
                    poi_id=poi.id,
                    name=poi.name,
                    category=poi.category,
                    start=_time_of(arrive),
                    end=_time_of(end),
                    price=poi.price,
                    crowd_index=best.cand.crowd_index,
                    travel_minutes=best.travel,
                    long_transfer=best.travel > LONG_TRANSFER_MINUTES,
                    score=round(best.score, 4),
                    crowd_shifted=best.crowd_shifted,
                )
            )

            needs_rest = best.walk_after > CONTINUOUS_WALK_LIMIT
            walking_since_rest = 0 if needs_rest else best.walk_after
            cursor = end + (REST_MINUTES if needs_rest else 0)
            prev = poi
            day_pois.append(poi)
            pool.remove(best.cand)
            if len(plan.activities) >= MIN_ACTIVITIES_PER_DAY:
                # 已经有两个点、这一天不算空，后面的点重新按严格片区收，
                # 避免「放宽一个远点以后一路把远点都收进来」。
                relax = 0

        plan.total_minutes = cursor - _minutes(day_start)
        plan.span_km = round(geo.span_km(day_pois), 1)
        if plan.activity_count < MIN_ACTIVITIES_PER_DAY:
            # 活动不足：保留已排的，并标记自由时段（Issue #6 验收标准第 6 条）
            plan.free_slot = True
            # 优先用「还没排进这一天」的剩余池；候选池本身就这么小的时候，
            # 用当天已排的补足（标注「已安排」），免得提示为空。
            hint = [f"{c.poi.name}（{c.poi.category}）" for c in pool[:3]]
            if len(hint) < 3:
                placed = {a.poi_id for a in plan.activities}
                hint += [
                    f"{c.poi.name}（{c.poi.category}，已安排）"
                    for c in candidates
                    if c.poi.id in placed
                ][: 3 - len(hint)]
            plan.free_slot_hint = hint
        return plan

    # ------------------------------------------------------------ 单个候选试排
    def _fit(
        self,
        cand: Candidate,
        *,
        cursor: int,
        prev: Poi | None,
        weather: str | None,
        matrix: Mapping[tuple[int, int], int],
        day_limit: int,
        walking_since_rest: int,
        day_pois: Sequence[Poi] = (),
        relax: int = 0,
    ) -> _Slot | None:
        """尝试把候选放进从 `cursor` 开始的这一天。

        返回 `None` 表示这一天放不下（跳过），否则返回实际可行的时段。
        关键点：遇到用餐窗口 / 拥挤高峰 / 还没开门时**顺延**而不是放弃，
        顺延后仍然放不下才返回 `None`——否则 09:00 开始第一个 90 分钟的活动
        必然撞上 11:30 的午休，一整天就再也排不进第二个活动了。

        `day_pois` / `relax` 是地理片区约束（Issue #86）：当天已有活动时，
        新点必须落在同一片区内，除非这一天还没凑够两个点（`relax` 逐级放大）。
        """
        poi = cand.poi

        # BR-08：暴雨/大风/高温禁排户外。
        # 天气未知（None）是数据源降级，不等于恶劣天气：保留户外候选，
        # 由评分给予中性值；行程理由会标注「未做天气校验」，避免整城只剩
        # 极少数室内点、四天行程被空成一天一个景点。
        if is_outdoor(poi) and weather is not None and is_weather_hostile(weather):
            return None

        # 地理片区：同一天的活动不跨区（放松档除外）。
        if relax < 2 and geo.has_coords(poi):
            if prev is not None:
                leg_km = geo.pair_km(prev, poi)
                if leg_km is not None and leg_km > MAX_LEG_KM:
                    return None
            if day_pois:
                radius = DAY_RADIUS_KM if relax == 0 else DAY_RADIUS_RELAXED_KM
                near_km = geo.nearest_km(poi, day_pois)
                if near_km is not None and near_km > radius:
                    return None
                # 链式邻近还不够：A—B 各 14 公里、B—C 各 14 公里，
                # 整天的跨度会到 28 公里，用户实际是在两片区域之间折返。
                if geo.span_km([*day_pois, poi]) > radius * 1.6:
                    return None

        travel = self._travel_minutes(matrix, prev, poi)
        arrive = max(cursor + travel, _minutes(_parse_time(poi.open_time)))
        close_m = _minutes(_parse_time(poi.close_time))

        # 顺延循环：三个可能把活动往后推的原因，逐个处理，直到稳定
        crowd_shifted = False
        for _ in range(4):
            end = arrive + self.visit_minutes

            # 用餐时段不能被活动跨过（否则「边逛边吃」不符合 BR-06 的记账口径）
            pushed_past_meal = self._after_meal(arrive, end)
            if pushed_past_meal is not None:
                arrive = pushed_past_meal
                continue

            # BR-09：高拥挤度错峰，但只错「上午这一波」：13:00 以后入园本来
            # 就过了高峰，再推到 15:00 只会白扔两小时，顺手把当天第三个点也扔了。
            if (
                cand.crowd_index is not None
                and cand.crowd_index >= CROWD_BUSY_THRESHOLD
                and _in_busy_window(arrive, end)
                and arrive < CROWD_SHIFT_CUTOFF
            ):
                arrive = max(arrive, _minutes(CROWD_BUSY_WINDOW_END))
                # 只有「因为拥挤度」才置位；开门晚、午休顺延都不算错峰
                crowd_shifted = True
                continue

            break
        else:  # pragma: no cover - 顺延一定会在 4 次内稳定
            return None

        end = arrive + self.visit_minutes
        if end > close_m:
            return None
        if arrive + self.visit_minutes > day_limit:
            return None

        # BR-06：连续步行（不含休息）超过 90 分钟要插休息，休息会占时间
        walk_after = walking_since_rest + (end - arrive) + travel
        extra_rest = REST_MINUTES if walk_after > CONTINUOUS_WALK_LIMIT else 0
        if end + extra_rest > day_limit:
            return None

        return _Slot(
            cand=cand,
            arrive=arrive,
            end=end,
            travel=travel,
            shifted=arrive > cursor + travel,
            walk_after=walk_after,
            score=0.0,
            crowd_shifted=crowd_shifted,
        )

    # ------------------------------------------------------------ 辅助
    @staticmethod
    def _travel_minutes(matrix: Mapping[tuple[int, int], int], prev: Poi | None, poi: Poi) -> int:
        """通勤时长：路网矩阵优先，缺项按直线距离估算。

        原来的实现对缺项一律给 30 分钟，等于把距离这一维抹平——
        5 公里和 45 公里都算 30 分钟，自然会把远点排进同一天。
        现在缺项用 `geo.road_minutes` 按直线距离换算；连坐标都没有的脏数据
        才退回 30 分钟保守值（既不当成很近，也不当成无限远）。
        """
        if prev is None or prev.id == poi.id:
            return 0
        known = matrix.get((prev.id, poi.id))
        if known is not None:
            return int(known)
        km = geo.pair_km(prev, poi)
        if km is None:
            return 30
        return geo.road_minutes(km)

    @staticmethod
    def _geo_penalty(poi: Poi, day_pois: Sequence[Poi]) -> float:
        """离当天已排点越远，评分越低（最多扣 `GEO_PENALTY_CAP`）。

        这不是硬约束，而是排序偏好：同样可行的两个点，先排近的那个，
        一天的动线自然收拢成一条街，而不是在城市里来回穿。
        """
        if not day_pois:
            return 0.0
        near = geo.nearest_km(poi, day_pois)
        if near is None:
            return 0.0
        return min(GEO_PENALTY_CAP, near * GEO_PENALTY_PER_KM)

    @staticmethod
    def _after_meal(start: int, end: int) -> int | None:
        """活动若跨过用餐窗口，返回「吃完再开始」的时刻；不跨则返回 None。"""
        for ws, we in ((LUNCH_START, LUNCH_END), (DINNER_START, DINNER_END)):
            if _overlaps(start, end, ws, we):
                return _minutes(we)
        return None

    @staticmethod
    def _skip_meal(cursor: int) -> int:
        """若游标落在用餐窗口内，推过窗口末尾（等价于「去吃午饭」）。"""
        if _minutes(LUNCH_START) <= cursor < _minutes(LUNCH_END):
            return max(cursor, _minutes(LUNCH_START) + LUNCH_MINUTES)
        if _minutes(DINNER_START) <= cursor < _minutes(DINNER_END):
            return max(cursor, _minutes(DINNER_START) + DINNER_MINUTES)
        return cursor


def _parse_time(raw: str) -> time:
    """``"09:00"`` -> ``time(9, 0)``。"""
    hour, minute = raw.split(":")[:2]
    return time(int(hour), int(minute))


def build_reasons(
    day_plans: Iterable[DayPlan],
    weather_by_day: Mapping[date | None, str],
    weights: Weights,
    *,
    day_limit_minutes: int = DAILY_LIMIT_MINUTES,
    allow_repeat: bool = False,
) -> tuple[str, ...]:
    """生成至少 3 条推荐理由，并附数据来源标注（Issue #6 任务清单第 6 条）。"""
    plans = list(day_plans)
    reasons: list[str] = []

    hostile_days = [d for d in plans if is_weather_hostile(weather_for(weather_by_day, d.day))]
    unknown_days = [
        d
        for d in plans
        if weather_for(weather_by_day, d.day) is None and d not in hostile_days and d.activity_count
    ]
    if hostile_days:
        names = "、".join(d.day.strftime("%m-%d") for d in hostile_days)
        reasons.append(f"{names} 天气不适宜户外，已全部改排室内景点（依据：天气预报 BR-08）")
    if unknown_days:
        names = "、".join(d.day.strftime("%m-%d") for d in unknown_days)
        reasons.append(
            f"{names} 未取到天气预报，户外行程未做天气校验；出发前请确认天气（依据：BR-08 降级策略）"
        )

    busy = [a for d in plans for a in d.activities if a.crowd_shifted]
    if busy:
        preview = "、".join(a.name for a in busy[:2])
        reasons.append(f"{preview} 等人流密集景区已避开 10:00–15:00 高峰（依据：历史人流量 BR-09）")

    long_legs = [a for d in plans for a in d.activities if a.long_transfer]
    if long_legs:
        preview = "、".join(f"{a.name}（{a.travel_minutes} 分钟）" for a in long_legs[:2])
        reasons.append(f"已标注长距离通勤：{preview}（依据：实时路况 BR-07）")

    spread_days = [d for d in plans if d.activity_count >= 2 and d.span_km > 0]
    if spread_days:
        widest = max(spread_days, key=lambda d: d.span_km)
        reasons.append(
            f"按片区排程：{widest.day.strftime('%m-%d')} 的活动集中在 {widest.span_km:.1f} 公里内，"
            f"跨区景点已拆到不同天（依据：单日片区半径 {DAY_RADIUS_KM:.0f} 公里）"
        )

    order = sorted(
        (
            {"pref": "偏好", "weather": "天气", "crowd": "人流", "travel": "通勤", "cost": "预算"}
        ).items(),
        key=lambda kv: -getattr(weights, kv[0]),
    )
    top2 = "、".join(f"{label}({getattr(weights, key):.2f})" for key, label in order[:2])
    reasons.append(f"本方案的权重侧重：{top2}（依据：问卷 Q5 的约束重要性排序，BR-23）")

    total_activities = sum(d.activity_count for d in plans)
    free_days = [d for d in plans if d.free_slot]
    if free_days:
        names = "、".join(d.day.strftime("%m-%d") for d in free_days)
        reasons.append(f"{names} 可安排景点不足，已预留自由活动时段（依据：候选池规模）")

    if total_activities:
        reasons.append(
            f"共安排 {total_activities} 个活动，日均 {total_activities / len(plans):.1f} 个"
        )

    if allow_repeat:
        repeats = _repeated_names(plans)
        if repeats:
            # 插到第二条：理由最多保留 6 条，追加到末尾会被截掉，
            # 而「为什么同一个点出现两次」正是用户最想看到的解释。
            reasons.insert(
                min(1, len(reasons)),
                f"按你的选择允许重复：{'、'.join(repeats[:3])} 在行程中出现了不止一次（依据：可重复偏好）",
            )
    # 兜底：至少 3 条
    while len(reasons) < 3:
        hours = day_limit_minutes / 60
        limit_text = f"{hours:g} 小时" if hours != int(hours) else f"{int(hours)} 小时"
        reasons.append(f"行程已按每天 {limit_text} 的游览上限与用餐时段约束校验通过（依据：BR-06）")
    return tuple(reasons[:6])


def _repeated_names(plans: Sequence[DayPlan]) -> list[str]:
    """找出在整个行程里出现超过一次的点，按出现次数降序。"""
    counts: dict[str, int] = {}
    for day in plans:
        for act in day.activities:
            counts[act.name] = counts.get(act.name, 0) + 1
    names = [name for name, count in counts.items() if count > 1]
    return sorted(names, key=lambda name: counts[name], reverse=True)


__all__ = [
    "OUTDOOR_CATEGORIES",
    "Activity",
    "DayPlan",
    "PackError",
    "Packer",
    "PlanResult",
    "build_reasons",
    "is_outdoor",
]
