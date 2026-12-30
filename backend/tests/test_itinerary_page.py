"""UC-04 行程结果页测试（Issue #8）。

断言的是页面结构里的稳定钩子（data-*、关键文案），不是“页面能打开”。
坐标表在测试库里没有 POI 数据，因此默认走地图降级；正常地图由
`test_detail_renders_map_when_coordinates_exist` 用替身 POI 覆盖。
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.pages import _detail_context
from app.core.config import Settings
from app.core.deps import get_db
from app.main import create_app
from app.models.base import Base
from app.models.itinerary import Activity, Itinerary, ItineraryDay
from app.services.poi_repository import PoiRepository


def _seed(session: Session) -> Itinerary:
    itinerary = Itinerary(
        batch_id="batch-page-1",
        title="西安 2 日 · 人文线",
        status="PROPOSED",
        city="西安",
        start_date=date(2026, 12, 1),
        days=2,
        party_size=2,
        budget=6000.0,
        total_cost=120.0,
        total_minutes=120,
        reasons_json='[{"text": "偏好匹配：人文历史", "basis": "BR-23"}]',
        degraded_json="[]",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    first = ItineraryDay(day_index=0, day_date=date(2026, 12, 1))
    second = ItineraryDay(day_index=1, day_date=date(2026, 12, 2))
    first.activities.append(
        Activity(
            poi_id=205,
            poi_name="陕西历史博物馆",
            category="SIGHT",
            start_minute=540,
            end_minute=690,
            price=120.0,
            travel_minutes=75,
            crowd_index=86,
            crowd_shifted=True,
            long_transfer=True,
            locked=False,
        )
    )
    second.activities.append(
        Activity(
            poi_id=206,
            poi_name="大雁塔",
            category="SIGHT",
            start_minute=600,
            end_minute=720,
            price=0.0,
            travel_minutes=30,
            crowd_index=42,
            crowd_shifted=False,
            long_transfer=False,
            locked=True,
        )
    )
    itinerary.day_plans.extend([first, second])
    session.add(itinerary)
    session.commit()
    return itinerary


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        yield session
    engine.dispose()


@pytest.fixture
def page_client(db: Session) -> Iterator[TestClient]:
    app = create_app(Settings(app_env="test", log_level="WARNING"))
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_detail_renders_timeline_and_activity_hooks(page_client: TestClient, db: Session) -> None:
    itinerary = _seed(db)
    response = page_client.get(f"/itineraries/{itinerary.id}")

    assert response.status_code == 200
    body = response.text
    assert "西安 2 日 · 人文线" in body
    assert f'data-itinerary-id="{itinerary.id}"' in body
    assert 'data-day="1"' in body
    assert 'data-day="2"' in body
    assert f'data-activity-id="{itinerary.day_plans[0].activities[0].id}"' in body
    assert 'data-view="timeline"' in body
    assert 'data-view="map"' in body
    assert 'data-crowd="high"' in body
    assert "拥挤" in body
    assert f"/itineraries/{itinerary.id}/adjust" in body


def test_detail_budget_has_four_categories(page_client: TestClient, db: Session) -> None:
    itinerary = _seed(db)
    body = page_client.get(f"/itineraries/{itinerary.id}").text

    for key in ("ticket", "meal", "hotel", "transit"):
        assert f'data-budget-key="{key}"' in body
    assert "conic-gradient" in body
    assert "¥120" in body or "¥120.0" in body


def test_detail_map_falls_back_without_poi_coordinates(
    page_client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    itinerary = _seed(db)
    monkeypatch.setattr(PoiRepository, "read_pois", lambda self, session, city: [])
    body = page_client.get(f"/itineraries/{itinerary.id}").text

    assert "地图暂不可用" in body
    assert "已降级为按天列表" in body
    assert "大雁塔" in body


def test_detail_renders_map_when_coordinates_exist(
    page_client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    itinerary = _seed(db)

    class FakePoi:
        def __init__(self, poi_id: int, name: str, lat: float, lng: float) -> None:
            self.id = poi_id
            self.name = name
            self.lat = lat
            self.lng = lng

    monkeypatch.setattr(
        PoiRepository,
        "read_pois",
        lambda self, session, city: [
            FakePoi(205, "陕西历史博物馆", 34.22, 108.94),
            FakePoi(206, "大雁塔", 34.20, 108.96),
        ],
    )
    body = page_client.get(f"/itineraries/{itinerary.id}").text

    assert 'id="itinerary-map"' in body
    assert 'id="itinerary-map-data"' in body
    assert "leaflet.css" in body
    assert "陕西历史博物馆" in body
    assert "大雁塔" in body


def test_map_legend_items_can_locate_and_highlight_on_map(
    page_client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """景点列表项与地图 marker 一一对应，点击可定位并高亮橙色地标。"""

    class FakePoi:
        def __init__(self, poi_id: int, name: str, lat: float, lng: float) -> None:
            self.id = poi_id
            self.name = name
            self.lat = lat
            self.lng = lng

    itinerary = _seed(db)
    monkeypatch.setattr(
        PoiRepository,
        "read_pois",
        lambda self, session, city: [
            FakePoi(205, "陕西历史博物馆", 34.22, 108.94),
            FakePoi(206, "大雁塔", 34.20, 108.96),
        ],
    )
    body = page_client.get(f"/itineraries/{itinerary.id}").text
    # 列表项带连续索引，与 map_points / Leaflet markers 顺序一致
    indexes = [int(x) for x in re.findall(r'data-point-index="(\d+)"', body)]
    assert indexes == list(range(len(indexes)))
    assert len(indexes) >= 2
    assert 'role="button" tabindex="0"' in body
    assert 'id="itinerary-map-legend"' in body

    # 静态资源提供「点击定位居中 + 橙色地标」实现
    js = page_client.get("/static/js/itinerary-map.js").text
    assert "selectPoint" in js
    assert "map.flyTo" in js
    assert "trip-pin-active" in js
    assert "setIcon" in js
    css = page_client.get("/static/css/app.css").text
    assert ".trip-pin-active-dot" in css
    assert "#f97316" in css


def test_map_segments_do_not_cross_days(
    page_client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    itinerary = _seed(db)
    itinerary.day_plans[0].activities.append(
        Activity(
            poi_id=207,
            poi_name="西安城墙",
            category="SIGHT",
            start_minute=840,
            end_minute=960,
            price=54.0,
            travel_minutes=20,
            crowd_index=30,
            crowd_shifted=False,
            long_transfer=False,
            locked=False,
        )
    )
    itinerary.day_plans[1].activities.append(
        Activity(
            poi_id=208,
            poi_name="回民街",
            category="FOOD",
            start_minute=840,
            end_minute=960,
            price=80.0,
            travel_minutes=25,
            crowd_index=70,
            crowd_shifted=False,
            long_transfer=False,
            locked=False,
        )
    )
    db.commit()

    class FakePoi:
        def __init__(self, poi_id: int, name: str, lat: float, lng: float) -> None:
            self.id = poi_id
            self.name = name
            self.lat = lat
            self.lng = lng

    monkeypatch.setattr(
        PoiRepository,
        "read_pois",
        lambda self, session, city: [
            FakePoi(205, "陕西历史博物馆", 34.22, 108.94),
            FakePoi(207, "西安城墙", 34.25, 108.95),
            FakePoi(206, "大雁塔", 34.20, 108.96),
            FakePoi(208, "回民街", 34.26, 108.93),
        ],
    )
    context = _detail_context(db, itinerary.id)
    segments = context["map_segments"]

    assert len(segments) == 2
    assert {segment["day_no"] for segment in segments} == {1, 2}
    assert all(segment["from_index"] != segment["to_index"] for segment in segments)


def test_activity_drawer_returns_details(page_client: TestClient, db: Session) -> None:
    itinerary = _seed(db)
    activity = itinerary.day_plans[0].activities[0]
    response = page_client.get(f"/itineraries/{itinerary.id}/activities/{activity.id}")

    assert response.status_code == 200
    body = response.text
    assert "陕西历史博物馆" in body
    assert "09:00" in body
    assert "¥120" in body
    assert "拥挤度" in body


def test_missing_itinerary_is_404(page_client: TestClient) -> None:
    assert page_client.get("/itineraries/99999").status_code == 404
    assert page_client.get("/api/itineraries/99999").status_code == 404


def test_detail_api_returns_same_itinerary(page_client: TestClient, db: Session) -> None:
    itinerary = _seed(db)
    response = page_client.get(f"/api/itineraries/{itinerary.id}")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["id"] == itinerary.id
    assert data["title"] == "西安 2 日 · 人文线"
    assert {"ticket", "meal", "hotel", "transit"} <= set(data["budgetSummary"]["breakdown"])
