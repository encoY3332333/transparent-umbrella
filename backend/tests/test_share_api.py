"""收藏、分享与 .ics 接口测试（Issue #10）。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.deps import get_db
from app.core.security import create_access_token
from app.main import create_app
from app.models.base import Base
from app.models.itinerary import Activity, Itinerary, ItineraryDay
from app.models.tourist import Tourist


def _seed(session: Session) -> tuple[Tourist, Itinerary]:
    tourist = Tourist(phone="13800138000", nickname="测试游客")
    session.add(tourist)
    session.flush()
    itinerary = Itinerary(
        batch_id="share-batch-1",
        title="西安 2 日 · 分享线",
        tourist_id=None,
        status="PROPOSED",
        city="西安",
        start_date=date(2026, 12, 1),
        days=2,
        party_size=2,
        budget=6000.0,
        total_cost=120.0,
        total_minutes=120,
        reasons_json="[]",
        degraded_json="[]",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    first = ItineraryDay(day_index=0, day_date=date(2026, 12, 1))
    first.activities.append(
        Activity(
            poi_id=205,
            poi_name="陕西历史博物馆",
            category="SIGHT",
            start_minute=540,
            end_minute=690,
            price=120.0,
            travel_minutes=75,
            crowd_index=42,
            crowd_shifted=False,
            long_transfer=False,
            locked=False,
        )
    )
    itinerary.day_plans.append(first)
    session.add(itinerary)
    session.commit()
    return tourist, itinerary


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
def client(db: Session) -> Iterator[TestClient]:
    settings = Settings(app_env="test", log_level="WARNING")
    app = create_app(settings)
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def _headers(tourist: Tourist) -> dict[str, str]:
    token, _ = create_access_token(tourist.id, Settings(app_env="test"))
    return {"Authorization": f"Bearer {token}"}


def test_save_requires_login_and_claims_itinerary(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)

    assert client.post(f"/api/itineraries/{itinerary.id}/save").status_code == 401
    response = client.post(
        f"/api/itineraries/{itinerary.id}/save",
        json={"name": "我的西安行"},
        headers=_headers(tourist),
    )
    assert response.status_code == 200
    assert response.json()["data"]["title"] == "我的西安行"
    db.refresh(itinerary)
    assert itinerary.tourist_id == tourist.id


def test_saved_itinerary_appears_in_my_list(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    headers = _headers(tourist)
    assert client.post(f"/api/itineraries/{itinerary.id}/save", headers=headers).status_code == 200

    response = client.get("/api/itineraries", headers=headers)
    assert response.status_code == 200
    assert [item["id"] for item in response.json()["data"]] == [itinerary.id]

    page = client.get("/itineraries", headers=headers)
    assert page.status_code == 200
    assert "西安 2 日 · 分享线" in page.text


def test_share_link_roundtrip_and_sanitized_payload(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    headers = _headers(tourist)

    response = client.post(f"/api/itineraries/{itinerary.id}/share", headers=headers)
    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["shareUrl"].startswith("http://testserver/share/v1.")
    token = payload["token"]

    shared = client.get(f"/api/share/{token}")
    assert shared.status_code == 200
    body = shared.text
    assert "13800138000" not in body
    assert "测试游客" not in body
    assert shared.json()["data"]["id"] == itinerary.id

    page = client.get(f"/share/{token}")
    assert page.status_code == 200
    assert "只读分享" in page.text
    assert "保存到我的行程" not in page.text


def test_tampered_share_token_is_rejected(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    token = client.post(f"/api/itineraries/{itinerary.id}/share", headers=_headers(tourist)).json()[
        "data"
    ]["token"]
    tampered = token[:-1] + ("a" if token[-1] != "a" else "b")

    response = client.get(f"/api/share/{tampered}")
    assert response.status_code == 400
    assert response.json()["code"] == "SHARE_TOKEN_INVALID"


def test_export_ics_has_one_event_per_activity(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    response = client.get(f"/api/itineraries/{itinerary.id}/ics", headers=_headers(tourist))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/calendar")
    body = response.text
    assert "BEGIN:VCALENDAR" in body
    assert body.count("BEGIN:VEVENT") == 1
    assert "SUMMARY:陕西历史博物馆" in body
    assert "DTSTART:20261201T010000Z" in body
