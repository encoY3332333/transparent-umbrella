"""每天玩多久（强度）与「允许重复景点」。

用户现场反馈两件事：

1. 「生成后一天的游玩时间会不会太短了」——原来单日上限写死 10 小时，
   没有可以调的地方，轻松一点或想多跑几个都只能忍着。
2. 「这些景点是不是一次行程只能去一次」——原来是硬规则，用户想去第二遍也没得选。

这里守住三条：强度真的改变每天排几个点；默认仍然不重复；
打开开关后同一个点可以出现在不同天，但不会霸占每一天。
"""

from __future__ import annotations

from datetime import date

from app.engine.packer import (
    PACE_LIMIT_MINUTES,
    PACE_MAX_ACTIVITIES,
    PACE_VISIT_MINUTES,
    Packer,
    build_reasons,
)
from app.engine.scorer import Scorer, TouristProfile
from app.engine.selector import Candidate, Poi


def make_poi(poi_id: int, name: str, lat: float = 34.26, lng: float = 108.95) -> Poi:
    return Poi(
        id=poi_id,
        name=name,
        city="西安",
        category="INDOOR",
        lat=lat,
        lng=lng,
        open_time="09:00",
        close_time="18:00",
        price=30.0,
        capacity=5000,
        tags=("人文历史",),
        status="PUBLISHED",
    )


def candidates(count: int = 8) -> list[Candidate]:
    # 坐标沿经度小步铺开，保证都在同一个片区里，不会因为跨区被拆掉
    return [
        Candidate(
            poi=make_poi(i + 1, f"景点{i + 1}", 34.26, 108.94 + i * 0.002),
            crowd_index=40,
            crowd_known=True,
        )
        for i in range(count)
    ]


def plan(days: int, *, limit: int, cap: int | None, allow_repeat: bool = False):
    return Packer(Scorer()).plan(
        start_date=date(2027, 1, 1),
        days=days,
        candidates=candidates(),
        tourist=TouristProfile(preference_tags=frozenset(), budget=8000.0),
        weather_by_day={},
        party_size=2,
        daily_limit_minutes=limit,
        pace_max_activities=cap,
        allow_repeat=allow_repeat,
    )


class TestPace:
    def test_light_day_holds_at_most_two_activities(self) -> None:
        result = plan(2, limit=PACE_LIMIT_MINUTES["LIGHT"], cap=2)
        assert all(day.activity_count <= 2 for day in result.days)

    def test_intense_packs_more_than_light(self) -> None:
        light = plan(2, limit=PACE_LIMIT_MINUTES["LIGHT"], cap=2)
        intense = plan(2, limit=PACE_LIMIT_MINUTES["INTENSE"], cap=6)
        assert sum(d.activity_count for d in intense.days) > sum(
            d.activity_count for d in light.days
        )

    def test_standard_limit_covers_the_whole_day(self) -> None:
        # 标准档按「全天」算：09:00 到 20:30，含午饭和晚饭后的一个点。
        # 早期是 10 小时，用户反馈「选了 10 小时却只排 2–3 个点」后提到 12 小时，
        # 真正的「每天玩几个点」由 PACE_MAX_ACTIVITIES 与单点时长共同决定。
        assert PACE_LIMIT_MINUTES["STANDARD"] == 12 * 60

    def test_paces_are_strictly_increasing(self) -> None:
        assert PACE_LIMIT_MINUTES["LIGHT"] < PACE_LIMIT_MINUTES["STANDARD"]
        assert PACE_LIMIT_MINUTES["STANDARD"] < PACE_LIMIT_MINUTES["INTENSE"]
        assert PACE_MAX_ACTIVITIES["LIGHT"] < PACE_MAX_ACTIVITIES["INTENSE"]
        # 档次越高、单点停留越短，密集档才排得出更多点
        assert PACE_VISIT_MINUTES["LIGHT"] >= PACE_VISIT_MINUTES["INTENSE"]


class TestRepeat:
    def test_by_default_a_poi_is_used_once(self) -> None:
        result = plan(1, limit=10 * 60, cap=5, allow_repeat=False)
        ids = [a.poi_id for day in result.days for a in day.activities]
        assert len(ids) == len(set(ids))

    def test_repeat_allows_the_same_poi_on_another_day(self) -> None:
        # 3 个候选排 2 天、每天 2 个：不重复的话池子根本不够，打开开关才能凑满
        result = Packer(Scorer()).plan(
            start_date=date(2027, 1, 1),
            days=2,
            candidates=candidates(3),
            tourist=TouristProfile(preference_tags=frozenset(), budget=8000.0),
            weather_by_day={},
            party_size=2,
            daily_limit_minutes=6 * 60,
            pace_max_activities=2,
            allow_repeat=True,
        )
        ids = [a.poi_id for day in result.days for a in day.activities]
        assert len(ids) > len(set(ids)), "打开开关后应允许不同天重复同一个点"

    def test_repeat_still_never_puts_one_poi_twice_in_a_day(self) -> None:
        result = plan(3, limit=6 * 60, cap=3, allow_repeat=True)
        for day in result.days:
            ids = [a.poi_id for a in day.activities]
            assert len(ids) == len(set(ids))

    def test_reasons_explain_the_repeat(self) -> None:
        result = Packer(Scorer()).plan(
            start_date=date(2027, 1, 1),
            days=2,
            candidates=candidates(3),
            tourist=TouristProfile(preference_tags=frozenset(), budget=8000.0),
            weather_by_day={},
            party_size=2,
            daily_limit_minutes=6 * 60,
            pace_max_activities=2,
            allow_repeat=True,
        )
        assert any("允许重复" in reason for reason in result.reasons)

    def test_repeat_does_not_dominate_every_day(self) -> None:
        # 12 个候选、3 天，允许重复也不该出现「同一批点占满三天」的极端情况
        more = [
            Candidate(
                poi=make_poi(i + 1, f"点{i + 1}", 34.26, 108.94 + i * 0.002),
                crowd_index=40,
                crowd_known=True,
            )
            for i in range(12)
        ]
        result = Packer(Scorer()).plan(
            start_date=date(2027, 1, 1),
            days=3,
            candidates=more,
            tourist=TouristProfile(preference_tags=frozenset(), budget=9000.0),
            weather_by_day={},
            party_size=2,
            daily_limit_minutes=8 * 60,
            pace_max_activities=4,
            allow_repeat=True,
        )
        distinct = {a.poi_id for day in result.days for a in day.activities}
        total = sum(day.activity_count for day in result.days)
        assert len(distinct) >= max(3, total - 2), "重复应是个别情况，不该让全城只出现两三个点"


def test_build_reasons_takes_the_limit_as_parameter() -> None:
    reasons = build_reasons([], {}, Scorer().weights, day_limit_minutes=13 * 60)
    assert any("13 小时" in reason for reason in reasons)
