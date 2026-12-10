"""ICS 导出测试（Issue #10）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.services.export_service import ExportService, IcsActivity, IcsExport

CST = timezone(timedelta(hours=8))


def test_single_activity_is_exported_in_utc() -> None:
    export = IcsExport(
        itinerary_id=1,
        title="西安 4 日行程",
        activities=(
            IcsActivity(
                title="陕西历史博物馆",
                start=datetime(2026, 12, 1, 9, 0, tzinfo=CST),
                end=datetime(2026, 12, 1, 11, 30, tzinfo=CST),
                location="西安市雁塔区",
                description="提前预约",
            ),
        ),
    )

    ics = ExportService().to_ics(export, now=datetime(2026, 11, 16, tzinfo=UTC))

    assert "BEGIN:VCALENDAR" in ics
    assert "DTSTART:20261201T010000Z" in ics
    assert "DTEND:20261201T033000Z" in ics
    assert "SUMMARY:陕西历史博物馆" in ics
    assert "LOCATION:西安市雁塔区" in ics
    assert "DESCRIPTION:提前预约" in ics
    assert ics.endswith("\r\n")


def test_cross_day_activity_keeps_instants() -> None:
    export = IcsExport(
        itinerary_id=2,
        title="跨天",
        activities=(
            IcsActivity(
                title="夜游",
                start=datetime(2026, 12, 1, 23, 0, tzinfo=CST),
                end=datetime(2026, 12, 2, 2, 0, tzinfo=CST),
            ),
        ),
    )

    ics = ExportService().to_ics(export, now=datetime(2026, 11, 16, tzinfo=UTC))

    assert "DTSTART:20261201T150000Z" in ics
    assert "DTEND:20261201T180000Z" in ics


def test_text_is_escaped() -> None:
    export = IcsExport(
        itinerary_id=3,
        title="A, B; C\\D",
        activities=(
            IcsActivity(
                title="活动,一;二\n三",
                start=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
                end=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
                description="第一行\n第二行",
            ),
        ),
    )

    ics = ExportService().to_ics(export, now=datetime(2026, 11, 16, tzinfo=UTC))

    assert "SUMMARY:活动\\,一\\;二\\n三" in ics
    assert "DESCRIPTION:第一行\\n第二行" in ics


def test_rejects_invalid_time_range() -> None:
    export = IcsExport(
        itinerary_id=4,
        title="bad",
        activities=(
            IcsActivity(
                title="倒置",
                start=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
                end=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            ),
        ),
    )

    with pytest.raises(ValueError):
        ExportService().to_ics(export)


def test_long_lines_are_folded_to_75_bytes() -> None:
    export = IcsExport(
        itinerary_id=5,
        title="长标题" * 40,
        activities=(
            IcsActivity(
                title="活动" * 50,
                start=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
                end=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
            ),
        ),
    )

    ics = ExportService().to_ics(export, now=datetime(2026, 11, 16, tzinfo=UTC))

    assert all(len(line.encode("utf-8")) <= 75 for line in ics.split("\r\n"))
