"""可行性校验（Issue #7）。

对排程引擎产出的 `PlanDraft` 做四类校验，返回结构化的 `Conflict` 列表：

1. **时间冲突**：相邻活动重叠、通勤时长不足、超出当日时长上限；
2. **预算超限**：四类汇总后门票费用超预算（WARN，降本迭代在下一层处理）；
3. **开放时间**：活动开始/结束超出 POI 的 `open_time` / `close_time`；
4. **天气约束**：恶劣天气仍安排户外 POI（BR-08）。

`severity` 语义（与 `protocols.Conflict` 一致）：
- `ERROR`：硬性不可行，`PlanService.generate()` 会丢弃这套方案；
- `WARN`：可用但需提示，预算超支、门票待确认属于此类。

**纯净层**：只依赖标准库与本包 dataclass。校验所需的预算、天气、通勤矩阵
从 `PlanContext` 经构造器注入（`from_context`），`PlanDraft` 自身的活动已含
`poi`（开放时间/类别/价格），无需查库。缺省构造时只做不依赖外部上下文的
校验（时间、开放时间），方便纯单测造一个 `PlanDraft` 就能测。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import pairwise

from app.engine.budget import BudgetCalculator, BudgetLine
from app.engine.packer import DAILY_LIMIT_MINUTES, PACE_LIMIT_MINUTES
from app.engine.protocols import Conflict, PlanContext, PlanDraft
from app.engine.scorer import is_outdoor, is_weather_hostile
from app.engine.selector import Poi

BUDGET_CONFLICT_CODE = "BUDGET_EXCEEDED"
TIME_OVERLAP_CODE = "TIME_OVERLAP"
TRANSFER_SHORT_CODE = "TRANSFER_INSUFFICIENT"
DAILY_LIMIT_CODE = "DAILY_LIMIT_EXCEEDED"
OPEN_HOURS_CODE = "OUT_OF_OPEN_HOURS"
WEATHER_CODE = "WEATHER_UNSUITABLE"
UNPRICED_CODE = "PRICE_PENDING"
MUST_VISIT_MISSED_CODE = "MUST_VISIT_MISSED"


def _to_minute(value: str | None) -> int | None:
    """``"09:00"`` → 540；空值/坏值返回 None（表示数据源没给，跳过该校验）。"""
    if not value:
        return None
    try:
        hour_str, minute_str = value.split(":")[:2]
        return int(hour_str) * 60 + int(minute_str)
    except (ValueError, TypeError):
        return None


def _clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


@dataclass(frozen=True)
class FeasibilityChecker:
    """四类校验器。无状态，可作为单例复用。

    构造参数让编排层把 `PlanContext` 里的预算/天气/通勤信息透传进来；缺省时
    只做「不依赖外部上下文」的校验（时间、开放时间）。
    """

    budget: float | None = None
    start_date: date | None = None
    weather_by_day: dict[date | None, str] | None = None
    travel_matrix: dict[tuple[int, int], int] | None = None
    daily_limit_minutes: int = DAILY_LIMIT_MINUTES
    # 必去项：`{poi_id: 名称}`。空 dict 表示用户没指定，跳过这项校验。
    must_visit: dict[int, str] = field(default_factory=dict)

    def validate(self, plan: PlanDraft) -> list[Conflict]:
        """返回冲突列表；空列表表示通过。"""
        conflicts: list[Conflict] = []
        conflicts.extend(self._time_conflicts(plan))
        conflicts.extend(self._budget_conflicts(plan))
        conflicts.extend(self._open_hours_conflicts(plan))
        conflicts.extend(self._weather_conflicts(plan))
        conflicts.extend(self._must_visit_conflicts(plan))
        return conflicts

    @classmethod
    def from_context(cls, context: PlanContext) -> FeasibilityChecker:
        """从编排上下文构造，把预算、起始日期、天气与通勤矩阵带进校验。"""
        requirement = context.requirement
        return cls(
            budget=requirement.budget,
            start_date=requirement.start_date,
            weather_by_day=dict(context.weather_by_day),
            travel_matrix=dict(context.travel_matrix),
            must_visit={
                poi.id: poi.name for poi in context.pois if poi.id in set(requirement.must_visit)
            },
            # 用户选「密集」时上限是 13 小时：校验器必须跟排程用同一条线，
            # 否则引擎排出来的方案会被校验器按 10 小时判死（表现为「无法生成方案」）。
            daily_limit_minutes=PACE_LIMIT_MINUTES.get(
                getattr(requirement, "pace", "STANDARD"), DAILY_LIMIT_MINUTES
            ),
        )

    # ------------------------------------------------------------------
    # 0. 必去项有没有落地
    # ------------------------------------------------------------------
    def _must_visit_conflicts(self, plan: PlanDraft) -> list[Conflict]:
        """用户点名要去的景点没排进方案时必须说出来。

        排程受通勤/时长/开放时间约束，确实可能排不进去；但**静默忽略**
        会让用户以为系统漏了他的要求，这比「去不了」更难排查。
        """
        if not self.must_visit:
            return []
        placed = {act.poi.id for act in plan.activities}
        return [
            Conflict(
                code=MUST_VISIT_MISSED_CODE,
                message=(
                    f"必去景点「{name}」未能排入方案：受通勤时长/开放时间限制，"
                    "建议减少当天其它景点、延长行程天数或换一套方案"
                ),
                severity="WARN",
            )
            for poi_id, name in self.must_visit.items()
            if poi_id not in placed
        ]

    # ------------------------------------------------------------------
    # 1. 时间冲突
    # ------------------------------------------------------------------
    def _time_conflicts(self, plan: PlanDraft) -> list[Conflict]:
        conflicts: list[Conflict] = []
        by_day: dict[int, list] = {}
        for act in plan.activities:
            by_day.setdefault(act.day_index, []).append(act)

        for day_index, acts in sorted(by_day.items()):
            ordered = sorted(acts, key=lambda a: a.start_minute)
            # 当日行程跨度（第一个开始 → 最后一个结束），含其间通勤
            if ordered:
                span = max(a.end_minute for a in ordered) - min(a.start_minute for a in ordered)
                if span > self.daily_limit_minutes:
                    conflicts.append(
                        Conflict(
                            code=DAILY_LIMIT_CODE,
                            message=(
                                f"第 {day_index + 1} 天行程跨度 {span} 分钟，"
                                f"超过单日 {self.daily_limit_minutes} 分钟上限"
                            ),
                            day_index=day_index,
                            severity="ERROR",
                        )
                    )

            for prev, curr in pairwise(ordered):
                # 活动重叠：后一个的开始早于前一个的结束
                if curr.start_minute < prev.end_minute:
                    conflicts.append(
                        Conflict(
                            code=TIME_OVERLAP_CODE,
                            message=(
                                f"第 {day_index + 1} 天「{prev.poi.name}」"
                                f"（{_clock(prev.start_minute)}–{_clock(prev.end_minute)}）与"
                                f"「{curr.poi.name}」"
                                f"（{_clock(curr.start_minute)}–{_clock(curr.end_minute)}）时间重叠"
                            ),
                            day_index=day_index,
                            severity="ERROR",
                        )
                    )
                travel = self._travel_minutes(prev.poi, curr.poi, curr.travel_minutes)
                gap = curr.start_minute - prev.end_minute
                # 通勤时长不足：空档装不下从一个 POI 到下一个的通勤
                if gap < travel:
                    conflicts.append(
                        Conflict(
                            code=TRANSFER_SHORT_CODE,
                            message=(
                                f"第 {day_index + 1} 天「{prev.poi.name}」到「{curr.poi.name}」"
                                f"仅留 {gap} 分钟，少于所需通勤 {travel} 分钟"
                            ),
                            day_index=day_index,
                            severity="ERROR",
                        )
                    )
        return conflicts

    def _travel_minutes(self, prev: Poi, curr: Poi, fallback: int) -> int:
        if self.travel_matrix is None:
            return fallback
        return int(self.travel_matrix.get((prev.id, curr.id), fallback))

    # ------------------------------------------------------------------
    # 2. 预算超限（WARN，不拦截）
    # ------------------------------------------------------------------
    def _budget_conflicts(self, plan: PlanDraft) -> list[Conflict]:
        lines = [
            BudgetLine(category="ticket", amount=act.poi.price, label=act.poi.name)
            for act in plan.activities
        ]
        # 预算缺省时不判断超支，但仍要报「未定价门票待确认」。
        budget = self.budget if self.budget is not None else 0.0
        summary = BudgetCalculator().summarize(lines, budget)
        conflicts: list[Conflict] = []
        if self.budget is not None and summary.over_budget:
            conflicts.append(
                Conflict(
                    code=BUDGET_CONFLICT_CODE,
                    message=(
                        f"门票费用 ¥{summary.total:.0f} 超出预算 ¥{self.budget:.0f} "
                        f"¥{summary.overspend:.0f}，建议查看降本方案"
                    ),
                    severity="WARN",
                )
            )
        # 未定价门票：计入预估并标「待确认」（验收标准最后一条）
        for label in summary.pending:
            conflicts.append(
                Conflict(
                    code=UNPRICED_CODE,
                    message=f"「{label}」尚无门票定价，费用按预估处理（待确认）",
                    severity="WARN",
                )
            )
        return conflicts

    # ------------------------------------------------------------------
    # 3. 开放时间
    # ------------------------------------------------------------------
    def _open_hours_conflicts(self, plan: PlanDraft) -> list[Conflict]:
        conflicts: list[Conflict] = []
        for act in plan.activities:
            poi = act.poi
            open_m = _to_minute(poi.open_time)
            close_m = _to_minute(poi.close_time)
            if open_m is not None and act.start_minute < open_m:
                conflicts.append(
                    Conflict(
                        code=OPEN_HOURS_CODE,
                        message=(
                            f"第 {act.day_index + 1} 天「{poi.name}」"
                            f"{_clock(act.start_minute)} 开始，早于开放时间 {poi.open_time}"
                        ),
                        day_index=act.day_index,
                        severity="ERROR",
                    )
                )
            if close_m is not None and act.end_minute > close_m:
                conflicts.append(
                    Conflict(
                        code=OPEN_HOURS_CODE,
                        message=(
                            f"第 {act.day_index + 1} 天「{poi.name}」"
                            f"{_clock(act.end_minute)} 结束，晚于闭园时间 {poi.close_time}"
                        ),
                        day_index=act.day_index,
                        severity="ERROR",
                    )
                )
        return conflicts

    # ------------------------------------------------------------------
    # 4. 天气约束（BR-08）
    # ------------------------------------------------------------------
    def _weather_conflicts(self, plan: PlanDraft) -> list[Conflict]:
        if self.weather_by_day is None:
            return []
        conflicts: list[Conflict] = []
        seen: set[tuple[int, str]] = set()
        for act in plan.activities:
            day_date = self._date_for(act.day_index)
            weather = self.weather_by_day.get(day_date) or self.weather_by_day.get(None)
            if not is_weather_hostile(weather) or not is_outdoor(act.poi):
                continue
            key = (act.day_index, weather or "")
            if key in seen:
                continue
            seen.add(key)
            conflicts.append(
                Conflict(
                    code=WEATHER_CODE,
                    message=(
                        f"第 {act.day_index + 1} 天 {weather} 天气不适宜户外，"
                        f"仍安排了户外景点「{act.poi.name}」"
                    ),
                    day_index=act.day_index,
                    severity="ERROR",
                )
            )
        return conflicts

    def _date_for(self, day_index: int) -> date | None:
        if self.start_date is None:
            return None
        return self.start_date + timedelta(days=day_index)


__all__ = [
    "BUDGET_CONFLICT_CODE",
    "DAILY_LIMIT_CODE",
    "OPEN_HOURS_CODE",
    "TIME_OVERLAP_CODE",
    "TRANSFER_SHORT_CODE",
    "WEATHER_CODE",
    "FeasibilityChecker",
]
