"""行程反馈接口与页面测试（Issue #11 / UC-07）。

覆盖：登录要求、评分必填与范围、字数边界、非法标签、敏感词、策略版本快照、
24 小时覆盖更新、公开标签接口、反馈页渲染与行程 404。
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.deps import get_db
from app.core.security import create_access_token
from app.main import create_app
from app.models.base import Base
from app.models.feedback import ItineraryFeedback
from app.models.itinerary import Activity, Itinerary, ItineraryDay
from app.models.strategy import StrategyParameter
from app.models.tourist import Tourist
from app.schemas.feedback import ALLOWED_TAGS


def _seed(session: Session, *, strategy_version: int = 3) -> tuple[Tourist, Itinerary]:
    tourist = Tourist(phone="13800138000", nickname="测试游客")
    session.add(tourist)
    session.flush()

    session.add(
        StrategyParameter(
            version=strategy_version,
            w_pref=0.2,
            w_weather=0.2,
            w_crowd=0.2,
            w_travel=0.2,
            w_cost=0.2,
            note="测试版本",
            created_by="test",
            effective_from=datetime.now(UTC),
            created_at=datetime.now(UTC),
        )
    )

    itinerary = Itinerary(
        batch_id="feedback-batch-1",
        title="西安 2 日 · 反馈线",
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
    day = ItineraryDay(day_index=0, day_date=date(2026, 12, 1))
    day.activities.append(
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
    itinerary.day_plans.append(day)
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


def _valid_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "rating": 4,
        "tags": ["行程太赶", "预算估算偏差大"],
        "comment": "第三天安排有点满，希望留出休息时间。",
    }
    payload.update(overrides)
    return payload


def test_feedback_requires_login(client: TestClient, db: Session) -> None:
    _, itinerary = _seed(db)
    response = client.post(f"/api/itineraries/{itinerary.id}/feedback", json=_valid_payload())
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"


def test_submit_feedback_saves_snapshot_and_relations(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    response = client.post(
        f"/api/itineraries/{itinerary.id}/feedback",
        json=_valid_payload(),
        headers=_headers(tourist),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["id"] > 0
    assert data["strategyVersion"] == 3
    assert data["updated"] is False

    feedback = db.scalar(select(ItineraryFeedback).where(ItineraryFeedback.id == data["id"]))
    assert feedback is not None
    assert feedback.itinerary_id == itinerary.id
    assert feedback.tourist_id == tourist.id
    assert feedback.strategy_version == 3
    assert feedback.rating == 4
    assert "行程太赶" in feedback.tags_json
    assert feedback.comment.startswith("第三天")


def test_rating_is_required_and_bounded(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    headers = _headers(tourist)
    url = f"/api/itineraries/{itinerary.id}/feedback"

    missing = client.post(url, json={"tags": [], "comment": ""}, headers=headers)
    assert missing.status_code == 400

    zero = client.post(url, json=_valid_payload(rating=0), headers=headers)
    assert zero.status_code == 400

    too_high = client.post(url, json=_valid_payload(rating=6), headers=headers)
    assert too_high.status_code == 400


def test_comment_over_500_chars_rejected(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    response = client.post(
        f"/api/itineraries/{itinerary.id}/feedback",
        json=_valid_payload(comment="字" * 501),
        headers=_headers(tourist),
    )
    assert response.status_code == 400


def test_invalid_tag_rejected(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    response = client.post(
        f"/api/itineraries/{itinerary.id}/feedback",
        json=_valid_payload(tags=["不存在的标签"]),
        headers=_headers(tourist),
    )
    assert response.status_code == 400


def test_sensitive_word_rejected_with_hits(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    response = client.post(
        f"/api/itineraries/{itinerary.id}/feedback",
        json=_valid_payload(comment="这个赌博网站体验很差"),
        headers=_headers(tourist),
    )
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "PARAM_INVALID"
    assert any(
        detail["field"] == "comment" and "赌博" in detail["reason"] for detail in body["details"]
    )


def test_24h_repeat_updates_same_record(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    headers = _headers(tourist)
    url = f"/api/itineraries/{itinerary.id}/feedback"

    first = client.post(url, json=_valid_payload(rating=4, comment="第一次"), headers=headers)
    assert first.status_code == 200
    first_id = first.json()["data"]["id"]

    second = client.post(url, json=_valid_payload(rating=5, comment="第二次更新"), headers=headers)
    assert second.status_code == 200
    assert second.json()["data"]["id"] == first_id
    assert second.json()["data"]["updated"] is True

    rows = list(db.scalars(select(ItineraryFeedback)).all())
    assert len(rows) == 1
    assert rows[0].rating == 5
    assert rows[0].comment == "第二次更新"


def test_after_24h_window_creates_new_record(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    headers = _headers(tourist)
    url = f"/api/itineraries/{itinerary.id}/feedback"

    first = client.post(url, json=_valid_payload(), headers=headers)
    assert first.status_code == 200
    first_id = first.json()["data"]["id"]

    feedback = db.get(ItineraryFeedback, first_id)
    assert feedback is not None
    feedback.updated_at = datetime.now(UTC) - timedelta(hours=25)
    db.commit()

    second = client.post(url, json=_valid_payload(rating=3), headers=headers)
    assert second.status_code == 200
    assert second.json()["data"]["id"] != first_id
    assert len(list(db.scalars(select(ItineraryFeedback)).all())) == 2


def test_feedback_tags_endpoint_is_public(client: TestClient) -> None:
    response = client.get("/api/feedback/tags")
    assert response.status_code == 200
    assert response.json()["data"] == list(ALLOWED_TAGS)
    assert "交通衔接不合理" in response.json()["data"]


def test_feedback_page_renders_form(client: TestClient, db: Session) -> None:
    tourist, itinerary = _seed(db)
    response = client.get(f"/itineraries/{itinerary.id}/feedback", headers=_headers(tourist))
    assert response.status_code == 200
    body = response.text
    assert "总体满意度" in body
    assert "feedbackForm" in body
    # 字数上限由 textarea maxlength 与 Alpine 计数器共同保证（AC-4）
    assert 'maxlength="500"' in body
    assert "comment.length + '/500'" in body
    assert "提交反馈" in body
    # AC-3：未选星级时提交按钮禁用
    assert ':disabled="rating === 0' in body


def test_feedback_page_public_shows_login_hint(client: TestClient, db: Session) -> None:
    _, itinerary = _seed(db)
    response = client.get(f"/itineraries/{itinerary.id}/feedback")
    assert response.status_code == 200
    assert "需要先登录" in response.text


def test_feedback_404_for_missing_itinerary(client: TestClient, db: Session) -> None:
    tourist, _ = _seed(db)
    response = client.post(
        "/api/itineraries/99999/feedback",
        json=_valid_payload(),
        headers=_headers(tourist),
    )
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_feedback_page_keeps_alpine_component_intact(client: TestClient, db: Session) -> None:
    """星级、标签、提交按钮都靠 Alpine 驱动，`x-data` 一旦被 tojson 的双引号截断，
    整页交互就全哑（星点不动、按钮没字）。断言属性用单引号包住，内部 JSON 原样保留。
    """
    _, itinerary = _seed(db)
    html = client.get(f"/itineraries/{itinerary.id}/feedback").text

    assert "x-data='feedbackForm(" in html
    assert 'x-data="feedbackForm(' not in html, "x-data 必须用单引号，否则 JSON 的引号会截断属性"
    assert "star-rating" in html
    assert "提交反馈" in html
