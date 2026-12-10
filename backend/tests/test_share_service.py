"""分享链接测试（Issue #10）。"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.security import TokenError
from app.models.base import Base
from app.models.itinerary import Itinerary
from app.models.tourist import Tourist
from app.services.share_service import ShareService

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        share_sign_salt="unit-test-share-salt-0123456789abcdef",
        share_link_ttl_days=7,
    )


def test_share_link_roundtrip(settings: Settings) -> None:
    service = ShareService(settings)
    link = service.create_link(42, now=NOW)

    assert link.itinerary_id == 42
    assert link.path.startswith("/share/v1.")
    assert link.expires_at == NOW + timedelta(days=7)
    assert service.resolve(link.token, now=NOW) == 42


def test_share_link_expires_after_seven_days(settings: Settings) -> None:
    service = ShareService(settings)
    link = service.create_link(42, now=NOW)

    with pytest.raises(TokenError):
        service.resolve(link.token, now=NOW + timedelta(days=8))


def test_share_link_rejects_tampering(settings: Settings) -> None:
    service = ShareService(settings)
    link = service.create_link(42, now=NOW)
    tampered = link.token[:-2] + ("aa" if not link.token.endswith("aa") else "bb")

    with pytest.raises(TokenError):
        service.resolve(tampered, now=NOW)


def test_share_link_does_not_embed_pii(settings: Settings) -> None:
    service = ShareService(settings)
    link = service.create_link(42, now=NOW)

    assert "138" not in link.token
    assert "phone" not in link.token.lower()


def test_save_service_claims_and_renames_itinerary(settings: Settings) -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        tourist = Tourist(phone="13900139000", nickname="保存测试")
        itinerary = Itinerary(
            batch_id="save-service-1",
            title="原行程名",
            status="PROPOSED",
            city="西安",
            start_date=date(2026, 12, 1),
            days=1,
            party_size=1,
            budget=1000.0,
            total_cost=0.0,
            total_minutes=0,
            reasons_json="[]",
            degraded_json="[]",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        session.add_all([tourist, itinerary])
        session.commit()

        saved = ShareService(settings).save(session, itinerary, tourist, name="我的行程")

        assert saved.tourist_id == tourist.id
        assert saved.title == "我的行程"
        session.refresh(saved)
        assert saved.tourist_id == tourist.id
    engine.dispose()
