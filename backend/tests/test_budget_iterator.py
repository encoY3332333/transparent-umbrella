"""降本迭代测试（Issue #7）。

覆盖验收标准：
- 一次降本成功、三次降本成功、无法降本（输出超预算方案）；
- 降本顺序严格为 住宿 → 景点 → 天数；
- 超预算时 ≥ 3 条建议，每条含金额；
- 达上限仍超支标记 overBudget + 超支金额；
- 有迭代上限保护，不死锁。
"""

from __future__ import annotations

from app.engine.budget_iterator import (
    REDUCTION_DAYS,
    REDUCTION_LODGING,
    REDUCTION_POI,
    BudgetIterator,
    CostInputs,
)


def actions(result: object) -> list[str]:
    return [s.action for s in result.steps]  # type: ignore[attr-defined]


class TestOneStepSuccess:
    def test_lodging_downgrade_alone_reaches_budget(self) -> None:
        # 2 天 1 人：舒适档住宿 300 + 餐饮 240 = 540；经济档后 180 + 240 = 420。
        inputs = CostInputs(ticket_total=0.0, days=2, party_size=1, travel_minutes=0)
        result = BudgetIterator().iterate(inputs, budget=450.0)

        assert result.over_budget is False
        assert result.summary.total == 420.0
        assert actions(result) == [REDUCTION_LODGING]
        assert result.iterations == 1


class TestThreeStepSuccess:
    def test_all_three_reductions_then_success(self) -> None:
        # 3 天 1 人，门票 200：
        #   舒适 600+360+200=1160 → 经济 920 → 免费景点 720 → 缩 1 天 420
        inputs = CostInputs(ticket_total=200.0, days=3, party_size=1, travel_minutes=0)
        result = BudgetIterator().iterate(inputs, budget=500.0)

        assert result.over_budget is False
        assert result.summary.total == 420.0
        assert actions(result) == [REDUCTION_LODGING, REDUCTION_POI, REDUCTION_DAYS]
        assert [s.order for s in result.steps] == [1, 2, 3]
        assert all(s.saved >= 0 for s in result.steps)


class TestCannotReduce:
    def test_still_over_budget_outputs_plan_with_flag(self) -> None:
        # 已是最少 2 天、门票 0，只剩一次住宿降档仍远超预算。
        inputs = CostInputs(ticket_total=0.0, days=2, party_size=1, travel_minutes=0)
        result = BudgetIterator().iterate(inputs, budget=100.0)

        assert result.over_budget is True
        assert result.summary.total == 420.0
        assert result.overspend == 320.0
        assert actions(result) == [REDUCTION_LODGING]  # 无更多降本空间，提前收敛


class TestSuggestions:
    def test_at_least_three_suggestions_with_amounts(self) -> None:
        inputs = CostInputs(ticket_total=300.0, days=4, party_size=2, travel_minutes=60)
        result = BudgetIterator().iterate(inputs, budget=100.0)

        assert len(result.suggestions) >= 3
        for tip in result.suggestions:
            assert "¥" in tip  # 每条含可量化金额


class TestOrderAndLimit:
    def test_strict_order_lodging_before_poi_before_days(self) -> None:
        inputs = CostInputs(ticket_total=500.0, days=5, party_size=2, travel_minutes=120)
        result = BudgetIterator().iterate(inputs, budget=50.0)
        seq = actions(result)
        # 住宿、景点各至多一次且排在最前；天数降本可重复（5→4→3→2），
        # 但绝不能出现「先缩天数再降住宿/换景点」这种乱序。
        assert seq[0] == REDUCTION_LODGING
        assert REDUCTION_POI in seq
        assert seq.index(REDUCTION_LODGING) < seq.index(REDUCTION_POI)
        assert seq.index(REDUCTION_POI) < seq.index(REDUCTION_DAYS)
        assert all(a in (REDUCTION_LODGING, REDUCTION_POI, REDUCTION_DAYS) for a in seq)

    def test_iteration_limit_respected(self) -> None:
        # 上限设为 2：即使还有第 3 步（缩天数）也不执行。
        inputs = CostInputs(ticket_total=200.0, days=4, party_size=1, travel_minutes=0)
        result = BudgetIterator(max_iterations=2).iterate(inputs, budget=10.0)
        assert result.iterations == 2
        assert len(result.steps) == 2

    def test_zero_max_iterations_rejected(self) -> None:
        import pytest

        with pytest.raises(ValueError, match=">= 1"):
            BudgetIterator(max_iterations=0)
