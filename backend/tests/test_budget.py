"""预算四类汇总测试（Issue #7）。

覆盖验收标准：
- 四类之和 = 总费用（误差 ≤ 1 元）；
- 零预算、超大金额、单项为 null（待确认）；
- 四类占比之和 = 100%（误差 1%）；
- BR-11：未知类别必须报错，不许兜底成「其他」。
"""

from __future__ import annotations

import pytest

from app.engine.budget import (
    CATEGORIES,
    BudgetCalculator,
    BudgetLine,
)


def line(category: str, amount: float | None, estimated: bool = False) -> BudgetLine:
    return BudgetLine(category=category, amount=amount, label=category, estimated=estimated)


class TestSumFourCategories:
    def test_four_categories_sum_equals_total(self) -> None:
        lines = [
            line("ticket", 120.0),
            line("meal", 480.0, estimated=True),
            line("hotel", 600.0, estimated=True),
            line("transit", 60.0, estimated=True),
        ]
        summary = BudgetCalculator().summarize(lines, 6000.0)

        assert summary.breakdown == {
            "ticket": 120.0,
            "meal": 480.0,
            "hotel": 600.0,
            "transit": 60.0,
        }
        assert summary.total == 1260.0
        assert abs(sum(summary.breakdown.values()) - summary.total) <= 1
        assert summary.remaining == 4740.0
        assert summary.over_budget is False
        assert summary.overspend == 0.0

    def test_usage_rate(self) -> None:
        lines = [line("ticket", 500.0), line("hotel", 500.0, estimated=True)]
        summary = BudgetCalculator().summarize(lines, 2000.0)
        assert summary.usage_rate == 0.5


class TestEdgeCases:
    def test_zero_budget_no_division_by_zero(self) -> None:
        summary = BudgetCalculator().summarize([line("ticket", 100.0)], 0.0)
        assert summary.usage_rate == 0.0
        assert summary.remaining == -100.0
        assert summary.over_budget is True
        assert summary.overspend == 100.0

    def test_huge_amounts_precise(self) -> None:
        lines = [
            line("ticket", 1_000_000.55),
            line("meal", 2_000_000.10, estimated=True),
        ]
        summary = BudgetCalculator().summarize(lines, 10_000_000.0)
        assert summary.total == 3_000_000.65
        assert abs(sum(summary.breakdown.values()) - summary.total) <= 1

    def test_null_amount_is_pending_not_zero_cost(self) -> None:
        """单项为 null：计入预估、标待确认，但不伪装成 0 元费用。"""
        lines = [
            line("ticket", None),  # 未定价门票
            line("hotel", 300.0, estimated=True),
        ]
        summary = BudgetCalculator().summarize(lines, 1000.0)
        assert summary.breakdown["ticket"] == 0.0
        assert summary.breakdown["hotel"] == 300.0
        assert summary.total == 300.0
        assert summary.pending == ("ticket",)  # label 用的是 category
        assert "estimated" in summary.estimated or "hotel" in summary.estimated

    def test_empty_lines(self) -> None:
        summary = BudgetCalculator().summarize([], 500.0)
        assert summary.total == 0.0
        assert set(summary.breakdown) == set(CATEGORIES)
        assert all(v == 0.0 for v in summary.breakdown.values())

    def test_unknown_category_rejected(self) -> None:
        """BR-11：不允许「其他费用」兜底分类。"""
        with pytest.raises(ValueError, match="未知费用类别"):
            BudgetCalculator().summarize([line("other", 50.0)], 1000.0)


class TestPercentages:
    def test_percent_sum_is_100(self) -> None:
        lines = [
            line("ticket", 100.0),
            line("meal", 200.0, estimated=True),
            line("hotel", 300.0, estimated=True),
            line("transit", 400.0, estimated=True),
        ]
        summary = BudgetCalculator().summarize(lines, 2000.0)
        percent = summary.breakdown_percent
        assert set(percent) == set(CATEGORIES)
        assert abs(sum(percent.values()) - 100.0) <= 1
        assert percent["transit"] == 40.0

    def test_percent_zero_total(self) -> None:
        summary = BudgetCalculator().summarize([], 1000.0)
        assert all(v == 0.0 for v in summary.breakdown_percent.values())
