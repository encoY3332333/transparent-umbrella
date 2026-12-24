"""景点候选接口与「必去/必避支持名称」的回归测试。

这三条都来自现场演示会踩的坑：
- 页面上用户能看到的只有景点名，不知道 id；
- 城市打错时只回一句「可用景点不足」等于让用户猜；
- 全新机器上没跑迁移，接口直接 500。
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session, sessionmaker

from app.core.deps import get_db
from app.main import app
from app.models import Base
from app.services.poi_repository import available_cities, resolve_poi_refs
from app.core.errors import BusinessError


@pytest.fixture()
def client() -> Iterator[TestClient]:
    # 内存 SQLite 每条连接是独立库：必须 StaticPool 共用同一条连接，
    # 否则 create_all 建的表在请求会话里看不到（报 no such table）。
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


# ---------------------------------------------------------------- /api/pois
def test_list_pois_returns_seed_for_supported_city(client: TestClient) -> None:
    resp = client.get("/api/pois", params={"city": "西安"})
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["total"] >= 20
    assert len(data["items"]) == data["total"]
    names = {item["name"] for item in data["items"]}
    assert "秦始皇兵马俑" in names or any("兵马俑" in n for n in names)
    assert all(isinstance(item["id"], int) for item in data["items"])


def test_list_pois_accepts_city_suffix_and_echoes_unsupported_city(
    client: TestClient,
) -> None:
    """「西安市」与「西安」等价；不支持的城市返回空列表 + 可用城市清单。"""
    assert client.get("/api/pois", params={"city": "西安市"}).json()["data"]["total"] > 0

    resp = client.get("/api/pois", params={"city": "拉萨"})
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["total"] == 0
    assert "西安" in data["available_cities"]


def test_available_cities_covers_demo_cities() -> None:
    cities = available_cities()
    assert len(cities) >= 18
    for name in ("西安", "北京", "三亚", "大理"):
        assert name in cities


# ------------------------------------------------- 必去/必避支持名称
def test_generate_accepts_poi_names(client: TestClient) -> None:
    """用户填景点名而不是 id 也能生成——这是现场演示的主路径。"""
    start = date.today() + timedelta(days=30)
    resp = client.post(
        "/api/itineraries/generate",
        json={
            "destCity": "西安",
            "startDate": start.isoformat(),
            "endDate": (start + timedelta(days=2)).isoformat(),
            "budget": 6000,
            "partySize": 2,
            "mustVisit": ["秦始皇兵马俑"],
            "variantCount": 1,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert len(body["itineraries"]) == 1
    names = {
        act["poiName"]
        for day in body["itineraries"][0]["days"]
        for act in day["activities"]
    }
    assert any("兵马俑" in n for n in names), names


def test_generate_rejects_unknown_poi_name(client: TestClient) -> None:
    start = date.today() + timedelta(days=30)
    resp = client.post(
        "/api/itineraries/generate",
        json={
            "destCity": "西安",
            "startDate": start.isoformat(),
            "endDate": (start + timedelta(days=1)).isoformat(),
            "budget": 4000,
            "partySize": 2,
            "mustVisit": ["根本不存在的景点"],
        },
    )
    assert resp.status_code == 400
    err = resp.json()
    assert err["code"] == "PARAM_INVALID"
    assert "根本不存在的景点" in err["message"]
    assert err["details"][0]["field"] == "mustVisit"


def test_generate_reports_available_cities_for_unsupported_city(
    client: TestClient,
) -> None:
    start = date.today() + timedelta(days=30)
    resp = client.post(
        "/api/itineraries/generate",
        json={
            "destCity": "拉萨",
            "startDate": start.isoformat(),
            "endDate": (start + timedelta(days=1)).isoformat(),
            "budget": 5000,
            "partySize": 2,
        },
    )
    assert resp.status_code == 422
    err = resp.json()
    assert err["code"] == "PLAN_NO_CANDIDATE"
    assert "当前可用城市" in err["message"]
    assert "西安" in err["message"]


def test_resolve_poi_refs_prefers_exact_name_then_unique_contains() -> None:
    pois = [
        type("P", (), {"id": 1, "name": "大雁塔"})(),
        type("P", (), {"id": 2, "name": "大唐芙蓉园"})(),
    ]
    assert resolve_poi_refs([1, "大雁塔", "芙蓉园"], list(pois), field="mustVisit") == [1, 1, 2]

    with pytest.raises(BusinessError):
        resolve_poi_refs(["塔"], [], field="mustVisit")

def test_pois_carry_map_fields(client: TestClient) -> None:
    body = client.get("/api/pois", params={"city": "西安"}).json()["data"]
    first = body["items"][0]

    # 地图页需要坐标、开放时间、建议时长与一句介绍
    assert first["lat"] and first["lng"]
    assert first["open_time"] and first["close_time"]
    assert first["duration_minutes"] >= 30
    assert first["category_label"] in ("室内", "户外")
    assert first["intro"]
    assert first["free"] is (first["price"] <= 0)
