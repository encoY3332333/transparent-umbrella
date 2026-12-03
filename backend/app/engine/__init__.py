"""排程引擎包。

**纯净层**：只允许依赖标准库与本包内的 dataclass。
禁止 import `app.models` / `app.adapters` / `sqlalchemy`——
这样排程算法可以脱离数据库与网络单测（architecture.md 分层约束第 3 条）。

Issue #5 已落地候选筛选与拥挤度；Scorer / Packer / Feasibility / BudgetIterator 由 #4 落地。
"""

from __future__ import annotations

from app.engine.budget import (
    CATEGORIES,
    CATEGORY_LABELS,
    BudgetCalculator,
    BudgetLine,
    BudgetSummary,
)
from app.engine.budget_iterator import (
    BudgetIterator,
    CostInputs,
    IterationResult,
    ReductionStep,
)
from app.engine.crowd import CrowdIndexCalculator, apply_crowd_index, calculate_crowd_index
from app.engine.feasibility import FeasibilityChecker
from app.engine.selector import (
    Candidate,
    CandidateSelector,
    InsufficientPoiData,
    Poi,
    PoiSelectionError,
    SelectionCriteria,
)

# 按「分类分组」排列，不做字母序（见 pyproject.toml 的 per-file-ignores RUF022）。
__all__ = [
    # #5 候选与拥挤度
    "Candidate",
    "CandidateSelector",
    "CrowdIndexCalculator",
    "InsufficientPoiData",
    "Poi",
    "PoiSelectionError",
    "SelectionCriteria",
    "apply_crowd_index",
    "calculate_crowd_index",
    # #7 可行性校验与预算降本
    "CATEGORIES",
    "CATEGORY_LABELS",
    "BudgetCalculator",
    "BudgetLine",
    "BudgetSummary",
    "BudgetIterator",
    "CostInputs",
    "IterationResult",
    "ReductionStep",
    "FeasibilityChecker",
]
