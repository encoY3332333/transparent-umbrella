"""必去点装不下时，先按片区成组，别把用户专程想去的景区挤掉。

现场反馈的原始场景（2026-12-31，第六组实测）：

萍乡共勾了 15 个景点、轻松档 4 天（每天最多 3 个点、共 12 个位置），结果
「武功山风景名胜区」没排进去，反而把**属于武功山片区的温泉**当成夜场补位
塞进了莲花县那一天，再顺手排上几个免费公园。用户的原话是：

    「都到武功山温泉了，肯定优先去玩武功山啊，怎么把武功山抛弃了，去更远的地方。」

根因不是天气也不是预算，而是排序方式：所有必去项只拿同一个 +10 加成，等于
先到先得，最后被淘汰的恰好是门票最高、白天限时、一去大半天的那个主景区，
留下来的是顺路的免费点和深夜还能进的温泉。

这里守住四条：
1. 必去数超过「天数 × 每天上限」时，同属一片区的主景区与温泉排在同一天；
2. 被裁掉的是免费顺路点，不是付费/白天限定的景区；
3. 每天的点仍落在一个片区里，不出现跨县拼盘；
4. 装得下的场合完全走原来的单池逻辑（不因这次改动打乱旧行程）。
"""

from __future__ import annotations

from datetime import date

from app.engine.packer import Packer
from app.engine.scorer import Scorer, TouristProfile
from app.engine.selector import Candidate, Poi

# 萍乡真实坐标（取 backend/app/seed/pois.json，id 1305–1326）。
_PINGXIANG = [
    (1305, "武功山风景名胜区", 27.45, 114.18, 70.0, "18:00"),
    (1306, "安源路矿工人运动纪念馆", 27.64, 113.88, 0.0, "17:00"),
    (1307, "秋收起义广场", 27.62, 113.86, 0.0, "23:59"),
    (1308, "萍乡博物馆", 27.63, 113.87, 0.0, "17:00"),
    (1309, "鹅湖公园", 27.62, 113.85, 0.0, "22:00"),
    (1310, "萍乡市人民公园", 27.615, 113.855, 0.0, "22:00"),
    (1311, "孽龙洞", 27.7, 113.85, 70.0, "17:30"),
    (1312, "杨岐山", 27.72, 113.9, 0.0, "17:30"),
    (1313, "杨岐普通寺", 27.725, 113.905, 0.0, "17:30"),
    (1316, "上栗花炮文化博物馆", 27.75, 113.78, 0.0, "17:00"),
    (1317, "莲花县荷花博览园", 27.18, 113.95, 0.0, "18:00"),
    (1318, "莲花一支枪纪念馆", 27.19, 113.96, 0.0, "17:00"),
    (1319, "芦溪古城", 27.5, 114.1, 0.0, "20:00"),
    (1321, "萍乡润达国际购物中心", 27.625, 113.875, 0.0, "22:00"),
    (1323, "武功山温泉", 27.47, 114.16, 160.0, "23:00"),
]

# 用户截图里勾选的 15 个（顺序无关紧要，取 seed 里的 id）。
_PICKED = {pid for pid, *_ in _PINGXIANG}


def _poi(row: tuple[int, str, float, float, float, str]) -> Poi:
    pid, name, lat, lng, price, close = row
    return Poi(
        id=pid,
        name=name,
        city="萍乡",
        category="OUTDOOR",
        lat=lat,
        lng=lng,
        open_time="08:00",
        close_time=close,
        price=price,
        capacity=5000,
        tags=(),
        status="PUBLISHED",
    )


def _plan(days: int = 4, *, limit: int, cap: int, must: set[int] | None = None):
    candidates = [Candidate(poi=_poi(row), crowd_index=40, crowd_known=True) for row in _PINGXIANG]
    return Packer(Scorer()).plan(
        start_date=date(2027, 1, 7),
        days=days,
        candidates=candidates,
        tourist=TouristProfile(preference_tags=frozenset(), budget=6000.0),
        weather_by_day={},
        party_size=2,
        daily_limit_minutes=limit,
        pace_max_activities=cap,
        must_poi_ids=frozenset(_PICKED if must is None else must),
    )


def _day_of(plan, poi_id: int) -> int | None:
    for index, day in enumerate(plan.days, start=1):
        if any(activity.poi_id == poi_id for activity in day.activities):
            return index
    return None


class TestMustCluster:
    def test_main_scenic_area_is_not_dropped_when_capacity_is_short(self) -> None:
        result = _plan(limit=6 * 60, cap=3)
        assert _day_of(result, 1305) is not None, "武功山风景名胜区没排进去"

    def test_spa_and_mountain_land_on_the_same_day(self) -> None:
        # 都到山脚泡温泉了，山却没上——这正是用户吐槽的那句
        result = _plan(limit=6 * 60, cap=3)
        mountain = _day_of(result, 1305)
        spa = _day_of(result, 1323)
        assert mountain is not None and spa is not None
        assert mountain == spa

    def test_free_detour_points_are_the_ones_dropped(self) -> None:
        result = _plan(limit=6 * 60, cap=3)
        placed = result.poi_ids
        # 付费、白天限定的区域景区必须都在
        for pid in (1305, 1311, 1323):
            assert pid in placed
        # 免费的公园/商场/广场是被裁的那一类：至少有一个没排进来
        free_detours = {1307, 1309, 1310, 1321}
        assert free_detours - placed

    def test_a_day_stays_inside_one_area(self) -> None:
        result = _plan(limit=6 * 60, cap=3)
        for day in result.days:
            # 单日跨度超过 40 公里就等于在两个县之间折返
            assert day.span_km <= 40.0, (day.day.days, day.span_km)

    def test_no_clustering_when_everything_fits(self) -> None:
        # 只勾 4 个点、给 4 天：原来的单池逻辑原样走，不该被分团改动影响
        result = _plan(
            limit=12 * 60,
            cap=5,
            must={1305, 1308, 1317, 1323},
        )
        assert {1305, 1308, 1317, 1323} <= result.poi_ids
