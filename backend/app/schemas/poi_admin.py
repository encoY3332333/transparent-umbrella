"""POI 后台维护接口的输入/输出模型（Issue #12 / UC-08）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

PoiStatus = Literal["DRAFT", "PUBLISHED", "INACTIVE"]
PoiCategory = Literal["INDOOR", "OUTDOOR"]
HHMM_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"


class PoiAdminIn(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    name: str = Field(min_length=1, max_length=80)
    city: str = Field(min_length=1, max_length=64)
    category: PoiCategory = "INDOOR"
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    open_time: str = Field(default="09:00", pattern=HHMM_PATTERN)
    close_time: str = Field(default="18:00", pattern=HHMM_PATTERN)
    cross_midnight: bool = False
    price: float = Field(default=0.0, ge=0)
    capacity: int = Field(default=1, ge=1, le=200_000)
    tags: list[str] = Field(default_factory=list)
    status: PoiStatus = "DRAFT"


class PoiAdminOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: int
    name: str
    city: str
    category: str
    lat: float
    lng: float
    open_time: str
    close_time: str
    cross_midnight: bool
    price: float
    capacity: int
    tags: list[str]
    status: str
    source: str = "SEED"
    import_batch: str = ""
    updated_at: datetime | None = None


class PoiAdminListOut(BaseModel):
    page: int
    size: int
    total: int
    items: list[PoiAdminOut]


class PoiStatusIn(BaseModel):
    status: PoiStatus


class PoiImportFailure(BaseModel):
    row: int
    reason: str


class PoiImportOut(BaseModel):
    total: int
    success: int
    failed: int
    batch: str
    failures: list[PoiImportFailure] = Field(default_factory=list)


class PoiAuditOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: int
    poi_id: int
    action: str
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    operator: str
    created_at: datetime
