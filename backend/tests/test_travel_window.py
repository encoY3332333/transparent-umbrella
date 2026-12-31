"""首日几点到、末日几点走的行程时间窗。

现场反馈（2026-12-31）：「这些大部分都是从早上九点开始的，万一我第一天下午
两点才到这个城市呢，最后一天中午十二点就离开了，这种情况怎么算？」

原来四天行程一律 09:00 起排，用户 14:00 落地会被排上上午两个点，最后一天
12:00 的高铁也照样排到晚上。这里守住：

1. 首日第一个活动的开始时间不早于到达时间；
2. 末日最后一个活动的结束时间不晚于离开时间；
3. 两项都不填时行为与改造前一致；
4. 时间格式写错要报在对应字段上，而不是静默忽略。
"""

from __future__ import annotations

from datetime import date, time

import pytest
from fastapi.testclient import TestClient

from app.engine.packer import Packer
from app.engine.scorer import Scorer, TouristProfile
from app.engine.selector import Candidate, Poi


def _candidates(count: int = 10) -> list[Candidate]:
    return [
        Candidate(
            poi=Poi(
                id=i + 1,
                name=f"景点{i + 1}",
                city="西安",
                category="INDOOR",
                lat=34.26,
                lng=108.94 + i * 0.002,
                open_time="09:00",
                close_time="21:00",
                price=30.0,
                capacity=5000,
                tags=("人文历史",),
                status="PUBLISHED",
            ),
            crowd_index=40,
            crowd_known=True,
        )
        for i in range(count)
    ]


def _plan(**kwargs):
    return Packer(Scorer()).plan(
        start_date=date(2027, 1, 7),
        days=2,
        candidates=_candidates(),
        tourist=TouristProfile(preference_tags=frozenset(), budget=8000.0),
        weather_by_day={},
        party_size=2,
        daily_limit_minutes=10 * 60,
        pace_max_activities=4,
        **kwargs,
    )


class TestWindow:
    def test_first_day_starts_after_arrival(self) -> None:
        result = _plan(arrival_time="14:00")
        first = result.days[0]
        assert first.activities, "首日一个点都没排，时间窗被当成全天占用"
        assert min(a.start for a in first.activities) >= time(14, 0)

    def test_last_day_ends_before_departure(self) -> None:
        result = _plan(departure_time="12:00")
        last = result.days[-1]
        assert last.activities, "末日一个点都没排，离开时间被忽略"
        assert max(a.end for a in last.activities) <= time(12, 0)

    def test_no_window_keeps_original_behaviour(self) -> None:
        result = _plan()
        assert result.days[0].activities
        assert min(a.start for a in result.days[0].activities) == time(9, 0)

    def test_window_can_shrink_the_day_to_nothing(self) -> None:
        # 到达 21:00、离开 21:30：排不进 90 分钟的点，应当老实留空而不是硬塞
        result = _plan(arrival_time="21:00", departure_time="21:30")
        assert result.days[0].activity_count == 0


def test_api_rejects_bad_window_format() -> None:
    from app.main import create_app

    payload = {
        "destCity": "西安",
        "startDate": "2027-01-07",
        "endDate": "2027-01-10",
        "budget": 6000,
        "partySize": 2,
        "pace": "STANDARD",
        "variantCount": 1,
        "arrivalTime": "下午两点",
    }
    with TestClient(create_app()) as client:
        response = client.post("/api/itineraries/generate", json=payload)
    assert response.status_code == 400
    body = response.json()
    assert "arrivalTime" in str(body), body


@pytest.mark.parametrize("raw", ["14:00", "09:05"])
def test_api_accepts_hh_mm(raw: str) -> None:
    from app.main import create_app

    payload = {
        "destCity": "西安",
        "startDate": "2027-01-07",
        "endDate": "2027-01-10",
        "budget": 6000,
        "partySize": 2,
        "pace": "STANDARD",
        "variantCount": 1,
        "arrivalTime": raw,
        "departureTime": "13:00",
    }
    with TestClient(create_app()) as client:
        response = client.post("/api/itineraries/generate", json=payload)
    assert response.status_code == 200, response.text
    plan_out = response.json()["data"]["itineraries"][0]
    assert plan_out["arrivalTime"] == raw
