"""分享链接测试（Issue #10）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import Settings
from app.core.security import TokenError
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
