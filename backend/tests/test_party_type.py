"""家庭团型（`FAMILY`）必须真的降档。

评审意见（PR #96，铁昳萱）：条件页传的团型实值是 `FAMILY`，引擎里比的却是
中文「亲子」，两边永远对不上——实测选「家庭」每天照样排 3 个点，选「亲子」
标签反而只有 2 个点。另外两个生成入口（新建行程页、地图选点带回来的条件）
压根没把团型往下传。这里守住四件事：

1. 团型归一：`FAMILY` 与「亲子」是同一个团型，`None` / 未知值不炸；
2. 亲子团型每天最多 2 个活动，不依赖偏好标签里有没有「亲子」；
3. 只有「亲子」标签、团型不是家庭时不降档（标签只说明这个点适合带娃）；
4. 生成入口把团型真的传到引擎，页面选择的团型在生成页也保留。
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.engine.packer import Packer
from app.engine.party import is_family, normalize_party_type
from app.engine.scorer import Scorer, TouristProfile
from app.engine.selector import Candidate, Poi
from app.engine.strategy_engine import PlanRequest, StrategyEngine
from app.main import create_app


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


def _plan(*, party_type: str | None, tags: frozenset[str] = frozenset()):
    return Packer(Scorer()).plan(
        start_date=date(2027, 1, 7),
        days=2,
        candidates=_candidates(),
        tourist=TouristProfile(preference_tags=tags, budget=8000.0, party_type=party_type),
        weather_by_day={},
        party_size=2,
        daily_limit_minutes=12 * 60,
        pace_max_activities=5,
    )


def _plans(*, party_type: str | None, tags: frozenset[str] = frozenset()):
    request = PlanRequest(
        start_date=date(2027, 1, 7),
        days=2,
        tourist=TouristProfile(preference_tags=tags, budget=8000.0, party_type=party_type),
        weather_by_day={},
        party_size=2,
        daily_limit_minutes=12 * 60,
        pace_max_activities=5,
    )
    return StrategyEngine().plan(_candidates(), request)


class TestNormalize:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("FAMILY", "FAMILY"),
            ("family", "FAMILY"),
            ("亲子", "FAMILY"),
            ("家庭", "FAMILY"),
            ("情侣", "COUPLE"),
            ("COUPLE", "COUPLE"),
            ("SOLO", "SOLO"),
            ("朋友结伴", "FRIENDS"),
            (None, None),
            ("", None),
        ],
    )
    def test_normalize(self, raw: str | None, expected: str | None) -> None:
        assert normalize_party_type(raw) == expected

    def test_unknown_kept_but_not_family(self) -> None:
        assert normalize_party_type("GROUP") == "GROUP"
        assert is_family("GROUP") is False

    @pytest.mark.parametrize("raw", ["FAMILY", "亲子", "家庭"])
    def test_family_tokens(self, raw: str) -> None:
        assert is_family(raw) is True


class TestFamilyCap:
    @pytest.mark.parametrize("party_type", ["FAMILY", "亲子", "家庭"])
    def test_family_holds_at_most_two_activities(self, party_type: str) -> None:
        result = _plan(party_type=party_type)
        assert all(day.activity_count <= 2 for day in result.days), (
            f"团型 {party_type!r} 没有降档：{[d.activity_count for d in result.days]}"
        )

    def test_family_does_not_borrow_unused_quota(self) -> None:
        """4 天里前面排不满，额度不能承接到后面把 2 个加成 3–4 个。

        演示版实测过：西安 4 天、家庭团型，第 4 天被承接额度排了 3 个，
        等于「每天最多 2 个」在真实行程里没生效。
        """
        result = Packer(Scorer()).plan(
            start_date=date(2027, 1, 7),
            days=4,
            candidates=_candidates(10),
            tourist=TouristProfile(preference_tags=frozenset(), budget=8000.0, party_type="FAMILY"),
            weather_by_day={},
            party_size=2,
            daily_limit_minutes=12 * 60,
            pace_max_activities=5,
            # 首日 20:00 才到：当天最多一个点，空出来的额度最容易承接到第二天
            arrival_time="20:00",
        )
        assert all(day.activity_count <= 2 for day in result.days), [
            d.activity_count for d in result.days
        ]

    def test_couple_with_family_tag_is_not_downgraded(self) -> None:
        # 标签里的「亲子」只说明景点适合带娃，不代表这一家人带娃
        couple = _plan(party_type="COUPLE", tags=frozenset({"亲子"}))
        family = _plan(party_type="FAMILY", tags=frozenset({"亲子"}))
        assert max(d.activity_count for d in couple.days) > 2
        assert max(d.activity_count for d in family.days) <= 2

    def test_reason_text_follows_party_type_not_tag(self) -> None:
        family = _plans(party_type="FAMILY", tags=frozenset({"亲子"}))
        couple = _plans(party_type="COUPLE", tags=frozenset({"亲子"}))
        family_text = " ".join(family[0].reasons)
        couple_text = " ".join(couple[0].reasons)
        assert "亲子团型：每天最多 2 个活动" in family_text
        assert "每天最多 2 个活动" not in couple_text, "标签「亲子」不该冒充团型"


class TestEntryPassesPartyType:
    def test_json_api_family_is_capped(self) -> None:
        payload = {
            "destCity": "西安",
            "startDate": "2027-01-07",
            "endDate": "2027-01-08",
            "budget": 6000,
            "partySize": 2,
            "partyType": "FAMILY",
            "pace": "STANDARD",
            "variantCount": 1,
        }
        with TestClient(create_app()) as client:
            response = client.post("/api/itineraries/generate", json=payload)
        assert response.status_code == 200, response.text
        days = response.json()["data"]["itineraries"][0]["days"]
        assert days, "没排出任何一天"
        assert all(len(day["activities"]) <= 2 for day in days), [
            len(d["activities"]) for d in days
        ]

    def test_json_api_accepts_chinese_family_token(self) -> None:
        payload = {
            "destCity": "西安",
            "startDate": "2027-01-07",
            "endDate": "2027-01-08",
            "budget": 6000,
            "partySize": 2,
            "partyType": "亲子",
            "pace": "STANDARD",
            "variantCount": 1,
        }
        with TestClient(create_app()) as client:
            response = client.post("/api/itineraries/generate", json=payload)
        assert response.status_code == 200, response.text
        days = response.json()["data"]["itineraries"][0]["days"]
        assert all(len(day["activities"]) <= 2 for day in days)

    def test_generate_page_keeps_party_type_from_query(self) -> None:
        with TestClient(create_app()) as client:
            response = client.get("/itineraries/new?destCity=西安&partyType=FAMILY")
        assert response.status_code == 200
        html = response.text
        assert 'value="FAMILY" selected' in html, "生成页没有把条件页选的团型带回来"
