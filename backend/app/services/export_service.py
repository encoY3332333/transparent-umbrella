"""行程导出服务（Issue #10）。

只做「排程结果 → .ics」的纯转换，不依赖数据库与适配器。
保存 / 分享接口在 #8 的行程模型落地后接入。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass(frozen=True)
class IcsActivity:
    """一个可导出的活动；start/end 必须带时区。"""

    title: str
    start: datetime
    end: datetime
    location: str = ""
    description: str = ""
    uid: str | None = None


@dataclass(frozen=True)
class IcsExport:
    """一套待导出的行程。"""

    itinerary_id: int
    title: str
    activities: Sequence[IcsActivity] = field(default_factory=tuple)


def _as_utc(value: datetime) -> datetime:
    """naive 时间按 UTC 处理；带时区的统一转 UTC。"""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _format_dt(value: datetime) -> str:
    return _as_utc(value).strftime("%Y%m%dT%H%M%SZ")


def _escape(value: str) -> str:
    """RFC 5545 TEXT 转义。"""
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _fold(line: str) -> list[str]:
    """按 75 字节折行；中文按 UTF-8 字节切，避免切坏字符。

    续行以空格开头，因此续行正文最多 74 字节；否则会变成 76 字节。
    """
    if len(line.encode("utf-8")) <= 75:
        return [line]

    parts: list[str] = []
    rest = line
    while len(rest.encode("utf-8")) > 75:
        budget = 75 if not parts else 74
        used = 0
        cut = 0
        for char in rest:
            size = len(char.encode("utf-8"))
            if used + size > budget:
                break
            used += size
            cut += 1
        if cut == 0:
            cut = 1
        chunk = rest[:cut]
        parts.append(chunk if not parts else " " + chunk)
        rest = rest[cut:]
    parts.append(rest if not parts else " " + rest)
    return parts


class ExportService:
    """生成可被 Google 日历 / 手机系统日历导入的 .ics。"""

    def to_ics(self, export: IcsExport, *, now: datetime | None = None) -> str:
        stamp = _format_dt(now or datetime.now(UTC))
        lines: list[str] = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//SmartTrip//Itinerary Export//CN",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            f"X-WR-CALNAME:{_escape(export.title)}",
        ]

        for index, activity in enumerate(export.activities, 1):
            start = _as_utc(activity.start)
            end = _as_utc(activity.end)
            if end <= start:
                raise ValueError(f"activity {index}: end 必须晚于 start")
            uid = activity.uid or f"itinerary-{export.itinerary_id}-{index}@smarttrip"
            event = [
                "BEGIN:VEVENT",
                f"UID:{_escape(uid)}",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{_format_dt(start)}",
                f"DTEND:{_format_dt(end)}",
                f"SUMMARY:{_escape(activity.title)}",
            ]
            if activity.location:
                event.append(f"LOCATION:{_escape(activity.location)}")
            if activity.description:
                event.append(f"DESCRIPTION:{_escape(activity.description)}")
            event.append("END:VEVENT")
            lines.extend(event)

        lines.append("END:VCALENDAR")
        folded: list[str] = []
        for line in lines:
            folded.extend(_fold(line))
        return "\r\n".join(folded) + "\r\n"
