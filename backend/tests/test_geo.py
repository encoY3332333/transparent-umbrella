"""地理距离与单日片区约束（Issue #86）。"""

from __future__ import annotations

from datetime import date

from app.engine import geo
from app.engine.packer import DAY_RADIUS_KM, Packer
from app.engine.scorer import Scorer, TouristProfile
from app.engine.selector import Poi


def make_poi(
    poi_id: int,
    name: str,
    lat: float,
    lng: float,
    *,
    category: str = "INDOOR",
) -> Poi:
    return Poi(
        id=poi_id,
        name=name,
        city="西安",
        category=category,
        lat=lat,
        lng=lng,
        open_time="09:00",
        close_time="18:00",
        price=0.0,
        capacity=5000,
        tags=("人文历史",),
        status="PUBLISHED",
    )


class TestDistance:
    def test_zero_coords_are_not_treated_as_valid(self) -> None:
        assert not geo.has_coords(make_poi(1, "脏数据", 0.0, 0.0))
        assert geo.has_coords(make_poi(2, "正常", 34.26, 108.95))

    def test_haversine_between_two_known_points(self) -> None:
        # 西安钟楼 → 大雁塔，实测直线约 4.5 公里
        distance = geo.haversine_km(34.2610, 108.9422, 34.2186, 108.9640)
        assert 4.0 < distance < 5.5

    def test_pair_distance_is_symmetric_and_none_when_missing(self) -> None:
        first = make_poi(1, "A", 34.26, 108.95)
        second = make_poi(2, "B", 34.22, 108.96)
        assert geo.pair_km(first, second) == geo.pair_km(second, first)
        assert geo.pair_km(first, make_poi(3, "脏数据", 0.0, 0.0)) is None

    def test_road_minutes_grows_with_distance(self) -> None:
        assert geo.road_minutes(3) < geo.road_minutes(15) < geo.road_minutes(40)
        assert geo.road_minutes(0) == 0
        # 再近的两点也要留出进出站时间，不能估成 0 分钟
        assert geo.road_minutes(0.5) >= 5

    def test_span_of_one_point_is_zero(self) -> None:
        assert geo.span_km([make_poi(1, "A", 34.26, 108.95)]) == 0.0
        cluster = [make_poi(1, "A", 34.260, 108.950), make_poi(2, "B", 34.262, 108.952)]
        assert geo.span_km(cluster) < 1.0


class TestPlanGeoCluster:
    """同一天不跨区：城中心三个点 + 45 公里外一个点，不该排进同一天。"""

    def build(self) -> tuple[Poi, Poi, Poi, Poi]:
        return (
            make_poi(1, "城中心一", 34.260, 108.950),
            make_poi(2, "城中心二", 34.262, 108.952),
            make_poi(3, "城中心三", 34.264, 108.954),
            make_poi(4, "远郊点", 34.600, 109.300),
        )

    def test_far_poi_is_not_scheduled_with_downtown_ones(self) -> None:
        downtown_one, downtown_two, downtown_three, far = self.build()
        candidates = [
            make_candidate(poi) for poi in (downtown_one, downtown_two, downtown_three, far)
        ]
        result = Packer(Scorer()).plan(
            start_date=date(2027, 1, 1),
            days=2,
            candidates=candidates,
            tourist=TouristProfile(preference_tags=frozenset(), budget=5000.0),
            weather_by_day={},
            must_poi_ids=frozenset({far.id}),
        )
        for day in result.days:
            names = {a.name for a in day.activities}
            if "远郊点" in names:
                assert names == {"远郊点"}, f"远郊点被排进了城中心那一天：{names}"

    def test_day_span_is_reported_in_reasons(self) -> None:
        downtown_one, downtown_two, _, far = self.build()
        candidates = [make_candidate(poi) for poi in (downtown_one, downtown_two, far)]
        result = Packer(Scorer()).plan(
            start_date=date(2027, 1, 1),
            days=2,
            candidates=candidates,
            tourist=TouristProfile(preference_tags=frozenset(), budget=5000.0),
            weather_by_day={},
        )
        assert any("按片区排程" in reason for reason in result.reasons)
        spans = [day.span_km for day in result.days]
        assert max(spans) <= DAY_RADIUS_KM * 1.6 + 0.1

    def test_travel_minutes_falls_back_to_distance_estimate(self) -> None:
        first = make_poi(1, "近", 34.260, 108.950)
        far = make_poi(2, "远", 34.600, 109.300)
        minutes = Packer._travel_minutes({}, first, far)
        # 约 45 公里，按 18 km/h 估算应超过 100 分钟；旧实现一律给 30 分钟
        assert minutes > 100

    def test_missing_coords_fall_back_to_30_minutes(self) -> None:
        dirty = make_poi(1, "脏数据", 0.0, 0.0)
        normal = make_poi(2, "正常", 34.26, 108.95)
        assert Packer._travel_minutes({}, dirty, normal) == 30


def make_candidate(poi: Poi):
    from app.engine.selector import Candidate

    return Candidate(poi=poi, crowd_index=40, crowd_known=True)
