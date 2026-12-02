"""预算汇总与四类费用计算（Issue #7）。

把一套行程的活动费用按**交通 / 住宿 / 门票 / 餐饮**四类汇总，算占用率、
结余与超支金额，供可行性校验与页面展示共用。

**纯净层**：只依赖标准库与本包 dataclass，不 import adapters / models /
SQLAlchemy。四类归类用到的全部信息都在 `ActivityDraft.poi` 上（category、price、
tags），不需要查库。

## 四类费用从哪来

SRS / `docs/api.md` 3.1 的 `budgetBreakdown` 写明了四类，但排程引擎产出的
`ActivityDraft` 只有「景点门票」这一项真实价格。其余三类按 `architecture.md`
的口径**估算**（并在明细里标 `estimated=True`，页面据此显示「预估」）：

- **门票 ticket**：`poi.price`，活动自带的真实价格；
- **交通 transit**：按相邻活动的通勤分钟数 × 单位成本估算（默认 30 元/小时）；
- **住宿 hotel**：按 `days - 1` 晚 × 目的地均价估算（默认 300 元/晚/人）；
- **餐饮 meal**：按 `days × party_size` × 每日餐标估算（默认 120 元/人/天）。

这不是财务系统，估算参数刻意集中在模块顶部的常量里，改口径只改一处。
BR-11 明确「不允许『其他费用』占位」：无法归类的费用一律归到它产生的位置
（通勤分钟归交通、活动门票归门票），**不新建第五类兜底**；确实取不到价格
的门票记为 `amount=None` 并标 `pending=True`，在明细里显示「待确认」。
"""

from __future__ import annotations

from dataclasses import dataclass

# 四类费用的对外键名，与 docs/api.md 3.1 的 budgetBreakdown 一致。
CATEGORIES: tuple[str, ...] = ("ticket", "meal", "hotel", "transit")

# 中文展示名，页面环形图图例用。键与 CATEGORIES 一一对应。
CATEGORY_LABELS: dict[str, str] = {
    "ticket": "门票",
    "meal": "餐饮",
    "hotel": "住宿",
    "transit": "交通",
}

# 估算参数（元）。集中放置，改口径只改这里。
TRANSIT_COST_PER_HOUR = 30.0
HOTEL_COST_PER_NIGHT = 300.0
MEAL_COST_PER_PERSON_DAY = 120.0
# 通勤与门票都按「元/分钟·人」换算的最小粒度，避免浮点尾差。
ROUND_DIGITS = 2


@dataclass(frozen=True)
class BudgetLine:
    """一条费用明细。

    `amount=None` 表示「待确认」——POI 没给价格，不能当成 0（当成 0 会让
    占用率偏低、结余虚高）。汇总时它按 0 计入四类之和，但会被收进 `pending`
    列表，页面据此显示「预估 / 待确认」。
    """

    category: str
    amount: float | None
    label: str
    estimated: bool = False

    @property
    def pending(self) -> bool:
        return self.amount is None


@dataclass(frozen=True)
class BudgetSummary:
    """一次汇总的结果。

    `breakdown` 只含四类键，且**四类之和恒等于 `total`**（误差 ≤ 1 元由
    `_round` 保证），页面环形图直接用它算占比。`usage_rate` 是占用率，
    `remaining` 是结余（可为负），`overspend` 是超支金额（未超支时为 0）。
    """

    breakdown: dict[str, float]
    total: float
    budget: float
    remaining: float
    usage_rate: float
    pending: tuple[str, ...] = ()
    estimated: tuple[str, ...] = ()

    @property
    def over_budget(self) -> bool:
        return self.overspend > 0

    @property
    def overspend(self) -> float:
        return round(max(0.0, self.total - self.budget), ROUND_DIGITS)

    @property
    def breakdown_percent(self) -> dict[str, float]:
        """四类占比（0–100，保留 1 位）。total 为 0 时全 0，避免除零。"""
        if self.total <= 0:
            return {cat: 0.0 for cat in CATEGORIES}
        return {
            cat: round(self.breakdown.get(cat, 0.0) / self.total * 100, 1) for cat in CATEGORIES
        }


class BudgetCalculator:
    """把费用明细汇总成 `BudgetSummary`。

    无状态，可安全作为单例复用。所有金额在出口统一 round，避免
    「四类明细相加 = 总费用 ±0.01」这种验收标准边缘翻车。
    """

    def summarize(self, lines: list[BudgetLine], budget: float) -> BudgetSummary:
        """按四类汇总。

        - `budget <= 0`：占用率记为 0（不除零），结余 = -total，等价于全额超支；
        - `lines` 为空：四类全 0，total=0；
        - 未知 category：视为数据缺陷，抛 `ValueError`——BR-11 不允许静默吞进
          「其他」兜底分类。
        """
        breakdown: dict[str, float] = {cat: 0.0 for cat in CATEGORIES}
        pending: list[str] = []
        estimated: list[str] = []

        for line in lines:
            if line.category not in CATEGORIES:
                raise ValueError(
                    f"未知费用类别 {line.category!r}（BR-11 不允许兜底分类）；"
                    f"允许的类别：{CATEGORIES}"
                )
            if line.pending:
                pending.append(line.label)
                continue  # 待确认按 0 计入，但不能伪装成 0 元费用
            assert line.amount is not None
            breakdown[line.category] += line.amount
            if line.estimated:
                estimated.append(line.category)

        breakdown = {cat: _round(breakdown[cat]) for cat in CATEGORIES}
        total = _round(sum(breakdown.values()))
        remaining = _round(budget - total)
        usage_rate = 0.0 if budget <= 0 else round(total / budget, 4)

        return BudgetSummary(
            breakdown=breakdown,
            total=total,
            budget=budget,
            remaining=remaining,
            usage_rate=usage_rate,
            pending=tuple(pending),
            estimated=tuple(dict.fromkeys(estimated)),  # 去重且保序
        )


def _round(value: float) -> float:
    return round(value + 0.0, ROUND_DIGITS)


__all__ = [
    "CATEGORIES",
    "CATEGORY_LABELS",
    "BudgetCalculator",
    "BudgetLine",
    "BudgetSummary",
]
