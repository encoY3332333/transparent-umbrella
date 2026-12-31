"""出行团型：把「页面上的中文团型」和「接口里的枚举」收成一个口径。

历史包袱：条件页传的是 `FAMILY`，而引擎里判断亲子降档时比的是「亲子」，
两边永远对不上——用户选了「家庭」，实际每天仍按标准档排满两点以上。
这个模块只做一件事：任何来源的团型都先归一成 `SOLO / COUPLE / FAMILY /
FRIENDS`，谁要判断亲子团型就调 `is_family()`，不许再各自写字符串比较。
"""

from __future__ import annotations

PARTY_TYPE_LABELS: dict[str, str] = {
    "SOLO": "独自出行",
    "COUPLE": "情侣/伴侣",
    "FAMILY": "家庭",
    "FRIENDS": "朋友结伴",
}

_ALIASES: dict[str, str] = {
    "SOLO": "SOLO",
    "独自": "SOLO",
    "独自出行": "SOLO",
    "单人": "SOLO",
    "COUPLE": "COUPLE",
    "情侣": "COUPLE",
    "情侣/伴侣": "COUPLE",
    "伴侣": "COUPLE",
    "两人": "COUPLE",
    "FAMILY": "FAMILY",
    "家庭": "FAMILY",
    "亲子": "FAMILY",
    "亲子家庭": "FAMILY",
    "带娃": "FAMILY",
    "FRIENDS": "FRIENDS",
    "朋友": "FRIENDS",
    "朋友结伴": "FRIENDS",
    "结伴": "FRIENDS",
}


def normalize_party_type(value: str | None) -> str | None:
    """把任意来源的团型归一成枚举值；认不出来的原样大写保留。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return _ALIASES.get(text) or _ALIASES.get(text.upper()) or text.upper()


def is_family(value: str | None) -> bool:
    """是否亲子/家庭团型。中文「亲子」与枚举 `FAMILY` 都算。"""
    return normalize_party_type(value) == "FAMILY"
