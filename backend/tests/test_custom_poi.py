"""用户自己添加景点（地图选点页「在地图上添加」）的回归测试。

覆盖三件事，都是这个功能最容易坏的地方：
1. 添加的景点要能被列表读到、被生成用到（否则「加了却排不进去」）；
2. 入参 camelCase / snake_case 都要收（页面传 openTime，文档写 open_time）；
3. 校验失败要回 400 + 字段名，而不是 500。
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.deps import get_db
from app.main import app
from app.models import Base


@pytest.fixture()
def client() -> Iterator[TestClient]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def _override() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.pop(get_db, None)


def _create(client: TestClient, **overrides: object) -> dict[str, object]:
    body = {
        "city": "西安",
        "name": "宿舍楼下的面馆",
        "category": "INDOOR",
        "lat": 34.2512,
        "lng": 108.9466,
        "price": 35,
        "durationMinutes": 60,
        "openTime": "10:30",
        "closeTime": "21:30",
        "tags": ["美食"],
        "intro": "室友推荐，油泼面很正宗",
    }
    body.update(overrides)
    resp = client.post("/api/pois/custom", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def test_create_reads_camel_case_fields(client: TestClient) -> None:
    """页面传的是 openTime/closeTime，写库后要按用户填的时间返回。"""
    created = _create(client)

    assert created["custom"] is True
    assert created["open_time"] == "10:30"
    assert created["close_time"] == "21:30"
    assert created["duration_minutes"] == 60
    assert created["intro"] == "室友推荐，油泼面很正宗"
    assert created["id"] >= 900_000


def test_created_poi_shows_up_in_city_list(client: TestClient) -> None:
    created = _create(client)

    data = client.get("/api/pois", params={"city": "西安"}).json()["data"]
    hit = [item for item in data["items"] if item["id"] == created["id"]]
    assert len(hit) == 1
    assert hit[0]["custom"] is True
    assert hit[0]["name"] == "宿舍楼下的面馆"


def test_duplicate_name_rejected_with_field(client: TestClient) -> None:
    _create(client)

    resp = client.post(
        "/api/pois/custom",
        json={
            "city": "西安",
            "name": "宿舍楼下的面馆",
            "category": "INDOOR",
            "lat": 34.25,
            "lng": 108.94,
        },
    )

    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == "PARAM_INVALID"
    assert body["details"][0]["field"] == "name"
    assert "同名" in body["message"]


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"name": "  "}, "name"),
        ({"category": "MUSEUM"}, "category"),
        ({"closeTime": "08:00"}, "closeTime"),
        ({"openTime": "25:00"}, "openTime"),
        ({"price": 5000}, "price"),
        ({"durationMinutes": 5}, "durationMinutes"),
        ({"tags": ["随便写的"]}, "tags"),
    ],
)
def test_invalid_input_returns_field_error(
    client: TestClient, overrides: dict[str, object], field: str
) -> None:
    body = {
        "city": "西安",
        "name": "随便一个景点",
        "category": "INDOOR",
        "lat": 34.25,
        "lng": 108.94,
    }
    body.update(overrides)

    resp = client.post("/api/pois/custom", json=body)

    assert resp.status_code in (400, 422), resp.text
    if resp.status_code == 400:
        assert resp.json()["details"][0]["field"] == field


def test_delete_custom_poi_and_reject_builtin(client: TestClient) -> None:
    created = _create(client)

    assert client.delete(f"/api/pois/custom/{created['id']}").status_code == 200
    data = client.get("/api/pois", params={"city": "西安"}).json()["data"]
    assert all(item["id"] != created["id"] for item in data["items"])

    # 内置景点不许删：它不是用户的，删了会让种子数据缺一条
    resp = client.delete("/api/pois/custom/205")
    assert resp.status_code == 400
    assert resp.json()["details"][0]["field"] == "id"


def test_generate_uses_custom_poi_and_marks_it(client: TestClient) -> None:
    """勾了自己添加的景点，生成结果要把它排进去，并标成「必去」。"""
    created = _create(client)
    start = date.today() + timedelta(days=30)

    resp = client.post(
        "/api/itineraries/generate",
        json={
            "destCity": "西安",
            "startDate": start.isoformat(),
            "endDate": (start + timedelta(days=1)).isoformat(),
            "budget": 6000,
            "partySize": 2,
            "preferenceTags": ["美食"],
            "mustVisit": [created["id"]],
            "variantCount": 1,
        },
    )

    assert resp.status_code == 200, resp.text
    plan = resp.json()["data"]["itineraries"][0]
    assert plan["title"].startswith("按你选的 1 个景点")
    activities = [act for day in plan["days"] for act in day["activities"]]
    hit = [act for act in activities if act["poiName"] == "宿舍楼下的面馆"]
    assert hit, [act["poiName"] for act in activities]
    assert hit[0]["mustVisit"] is True
    assert hit[0]["categoryLabel"] == "室内"

    # 结果页要明确写出「按你在地图上勾的景点排的」和排进的时间
    html = client.get(f"/itineraries/{plan['id']}").text
    assert "按你在地图上勾的景点排的" in html
    assert "已排入：宿舍楼下的面馆" in html
    assert "chip-must" in html
