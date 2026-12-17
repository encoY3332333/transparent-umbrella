"""超预算降本迭代（Issue #7）。

当四类汇总后仍超预算时，按**固定顺序**迭代降本，每步记录「做了什么改动、
省了多少钱」，并在达标或到达迭代上限后输出最终方案与降本建议。

## 降本顺序（Issue #7 强制，不可调换）

    1. 住宿降档（舒适 → 经济，同区域替换）
    2. 付费景点替换为同类别免费景点
    3. 缩短天数（从最后一天往前删，保留首尾两天）
    循环，最多 STRATEGY_MAX_ITERATION（默认 30）次

顺序写死在 `_REDUCTION_ORDER` 里，测试通过 `ReductionStep.action` 序列断言。
每步只能做一次（住宿降档一次、门票清零一次、天数一天天减），所以真实收敛
很快；30 次上限是防止未来新增降本动作后死锁的安全阀。

## 超支兜底

迭代耗尽仍超预算：不抛异常、不返回空方案，而是带着 `over_budget=True`
与 `overspend` 金额返回，让用户在结果页看到「已降至最低仍超支 ¥N」，
对应 `PLAN_BUDGET_TOO_LOW` 的产品语义（API 层据此加提示，不拦截渲染）。

**纯净层**：只依赖标准库与本包 dataclass，金额模型用 `CostInputs` 表达，
`BudgetCalculator` 负责四类汇总，两者都不碰 ORM / FastAPI。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.engine.budget import (
    HOTEL_COST_PER_NIGHT,
    MEAL_COST_PER_PERSON_DAY,
    TRANSIT_COST_PER_HOUR,
    BudgetCalculator,
    BudgetLine,
    BudgetSummary,
)

logger = logging.getLogger(__name__)

# 经济档住宿单价（元/晚/人）。舒适档用 budget.HOTEL_COST_PER_NIGHT。
ECONOMY_HOTEL_COST_PER_NIGHT = 180.0

# 三步降本的内部标识，严格按此顺序尝试。
REDUCTION_LODGING = "lodging_downgrade"
REDUCTION_POI = "poi_swap_free"
REDUCTION_DAYS = "days_shortened"
_REDUCTION_ORDER = (REDUCTION_LODGING, REDUCTION_POI, REDUCTION_DAYS)

# 至少保留首尾两天——天数降本不能把行程删成 1 天。
MIN_DAYS = 2
DEFAULT_MAX_ITERATIONS = 30


@dataclass
class CostInputs:
    """一次迭代的可变成本状态。由 API 层从行程/需求换算后传入。

    - `ticket_total`：所有活动门票之和（真实价格）；
    - `days` / `party_size`：天数、人数，决定住宿晚数与餐饮；
    - `travel_minutes`：当日通勤总分钟数，用于估算交通；
    - 三个布尔标记记录三类降本是否已执行，保证每步只做一次。
    """

    ticket_total: float
    days: int
    party_size: int
    travel_minutes: int = 0
    hotel_downgraded: bool = False
    pois_replaced: bool = False
    # 体验档位：均衡 300/120、省钱 180/90、舒适 450/180（元/晚/人、元/人/天）。
    hotel_rate: float = HOTEL_COST_PER_NIGHT
    meal_rate: float = MEAL_COST_PER_PERSON_DAY
    # 舒适方案允许超过预算，但必须由页面显示“超预算”而不是被自动降成省钱方案。
    allow_over_budget: bool = False

    def clone(self) -> CostInputs:
        return CostInputs(**self.__dict__)


@dataclass(frozen=True)
class ReductionStep:
    """一步降本记录。"""

    order: int
    action: str
    detail: str
    saved: float


@dataclass(frozen=True)
class IterationResult:
    """迭代最终结果。"""

    summary: BudgetSummary
    steps: tuple[ReductionStep, ...]
    suggestions: tuple[str, ...]
    over_budget: bool
    overspend: float
    iterations: int


def _hotel_nights(days: int) -> int:
    return max(0, days - 1)


def _hotel_rate(inputs: CostInputs) -> float:
    return ECONOMY_HOTEL_COST_PER_NIGHT if inputs.hotel_downgraded else inputs.hotel_rate


def _lines(inputs: CostInputs) -> list[BudgetLine]:
    """把成本状态翻译成四类费用明细。门票是真实价，其余三类标预估。"""
    ticket = 0.0 if inputs.pois_replaced else inputs.ticket_total
    hotel = _hotel_nights(inputs.days) * _hotel_rate(inputs) * max(1, inputs.party_size)
    meal = inputs.days * inputs.party_size * inputs.meal_rate
    transit = inputs.travel_minutes / 60 * TRANSIT_COST_PER_HOUR
    return [
        BudgetLine(category="ticket", amount=round(ticket, 2), label="景点门票"),
        BudgetLine(category="meal", amount=round(meal, 2), label="餐饮", estimated=True),
        BudgetLine(category="hotel", amount=round(hotel, 2), label="住宿", estimated=True),
        BudgetLine(category="transit", amount=round(transit, 2), label="市内交通", estimated=True),
    ]


class BudgetIterator:
    """按固定顺序迭代降本，输出最终方案与建议。无状态，可单例复用。"""

    def __init__(self, max_iterations: int = DEFAULT_MAX_ITERATIONS) -> None:
        if max_iterations < 1:
            raise ValueError("max_iterations 必须 >= 1")
        self.max_iterations = max_iterations

    def iterate(self, inputs: CostInputs, budget: float) -> IterationResult:
        """返回降本结果。原始 `inputs` 不被修改（内部 clone）。"""
        state = inputs.clone()
        # 建议基于「原始状态」生成——超预算时用户要看到的是「当初能做哪些
        # 降本、各能省多少」，而不是降完之后一句「已省 ¥0」。迭代过程本身
        # 由 steps 记录，两者职责分开。
        original = inputs.clone()
        calculator = BudgetCalculator()
        summary = calculator.summarize(_lines(state), budget)
        steps: list[ReductionStep] = []

        iterations = 0
        while (
            iterations < self.max_iterations and summary.over_budget and not state.allow_over_budget
        ):
            step = self._next_reduction(state, calculator, budget)
            if step is None:
                # 三类降本都做完了仍超支——没有更多可降空间，提前收敛。
                logger.info(
                    "budget.iterate stop: no more reductions, total=%.2f budget=%.2f",
                    summary.total,
                    budget,
                )
                break
            iterations += 1
            state = step.state
            # 顺序编号在调用方统一重排，_next_reduction 里的 order 只是占位。
            record = ReductionStep(
                order=iterations,
                action=step.record.action,
                detail=step.record.detail,
                saved=step.record.saved,
            )
            steps.append(record)
            summary = step.summary
            logger.info(
                "budget.iterate step=%d action=%s saved=%.2f total=%.2f",
                record.order,
                record.action,
                record.saved,
                summary.total,
            )

        suggestions = self._suggestions(original, budget)
        over = summary.over_budget
        return IterationResult(
            summary=summary,
            steps=tuple(steps),
            suggestions=suggestions,
            over_budget=over,
            overspend=summary.overspend if over else 0.0,
            iterations=iterations,
        )

    # ------------------------------------------------------------------
    def _next_reduction(
        self, state: CostInputs, calculator: BudgetCalculator, budget: float
    ) -> _StepResult | None:
        """按 住宿 → 景点 → 天数 顺序找第一步能省钱的动作。"""
        before = calculator.summarize(_lines(state), budget).total

        # 1) 住宿降档
        if not state.hotel_downgraded and _hotel_nights(state.days) > 0:
            nxt = state.clone()
            nxt.hotel_downgraded = True
            after = calculator.summarize(_lines(nxt), budget).total
            return _StepResult(
                state=nxt,
                summary=calculator.summarize(_lines(nxt), budget),
                record=ReductionStep(
                    order=0,  # 由调用方按顺序重编号
                    action=REDUCTION_LODGING,
                    detail="住宿由舒适档降为经济档（同区域替换）",
                    saved=round(before - after, 2),
                ),
            )

        # 2) 付费景点 → 免费景点
        if not state.pois_replaced and state.ticket_total > 0:
            nxt = state.clone()
            nxt.pois_replaced = True
            after = calculator.summarize(_lines(nxt), budget).total
            return _StepResult(
                state=nxt,
                summary=calculator.summarize(_lines(nxt), budget),
                record=ReductionStep(
                    order=0,
                    action=REDUCTION_POI,
                    detail="付费景点替换为同类别免费景点",
                    saved=round(before - after, 2),
                ),
            )

        # 3) 缩短天数（保留首尾两天）
        if state.days > MIN_DAYS:
            nxt = state.clone()
            nxt.days -= 1
            after = calculator.summarize(_lines(nxt), budget).total
            return _StepResult(
                state=nxt,
                summary=calculator.summarize(_lines(nxt), budget),
                record=ReductionStep(
                    order=0,
                    action=REDUCTION_DAYS,
                    detail=f"缩短 1 天（由 {state.days} 天减为 {nxt.days} 天，保留首尾两天）",
                    saved=round(before - after, 2),
                ),
            )

        return None

    # ------------------------------------------------------------------
    def _suggestions(self, state: CostInputs, budget: float) -> tuple[str, ...]:
        """生成至少 3 条降本建议，每条带可量化金额。

        即使已经达标也给出「还能再省多少」，供用户在结果页主动选择；
        超支时这些金额就是明确的行动指引。
        """
        calculator = BudgetCalculator()
        current = calculator.summarize(_lines(state), budget)
        tips: list[str] = []

        # 1) 住宿降档（若还没降）
        if not state.hotel_downgraded and _hotel_nights(state.days) > 0:
            nxt = state.clone()
            nxt.hotel_downgraded = True
            saved = round(current.total - calculator.summarize(_lines(nxt), budget).total, 2)
            tips.append(f"住宿由舒适档降为经济档，预计节省 ¥{saved:.0f}")
        else:
            tips.append("住宿已为经济档，无进一步降档空间（预计节省 ¥0）")

        # 2) 景点免费替换
        if not state.pois_replaced and state.ticket_total > 0:
            tips.append(
                f"将付费景点替换为同类别免费景点，预计节省 ¥{round(state.ticket_total, 2):.0f}"
            )
        else:
            tips.append("付费景点已替换为免费景点（预计节省 ¥0）")

        # 3) 缩短一天
        if state.days > MIN_DAYS:
            nxt = state.clone()
            nxt.days -= 1
            saved = round(current.total - calculator.summarize(_lines(nxt), budget).total, 2)
            tips.append(f"缩短 1 天行程（保留首尾两天），预计节省 ¥{saved:.0f}")
        else:
            tips.append(f"已为最少 {MIN_DAYS} 天，无法再缩短（预计节省 ¥0）")

        return tuple(tips[:6])


@dataclass(frozen=True)
class _StepResult:
    state: CostInputs
    summary: BudgetSummary
    record: ReductionStep


__all__ = [
    "DEFAULT_MAX_ITERATIONS",
    "MIN_DAYS",
    "REDUCTION_DAYS",
    "REDUCTION_LODGING",
    "REDUCTION_POI",
    "BudgetIterator",
    "CostInputs",
    "IterationResult",
    "ReductionStep",
]
