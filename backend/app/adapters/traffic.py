"""历史人流量适配器（Issue #5 / #86 演示源）。

历史人流量本来走批量异步服务代理 `TrafficServerAdapter`（Issue #5），
但生成主链路是同步 `PlanService`，且没有真实历史客流服务可接（默认地址是
`traffic.example.edu` 占位），导致 `PlanContext` 里一直没有人群数据，
BR-09（拥挤度 ≥ 80 错峰）和拥挤度权重 0.23 在真实生成中全空转。

本文件新增与 `adapters/weather.py` 对称的同步演示源：

1. `demo_historical_volume`：按 POI + 出发日做确定性哈希，产出约为承载量
   5%~115% 的历史人流量，再经 `engine.crowd.calculate_crowd_index` 得到
   5~100 的拥挤度——其中约三成 ≥ 80，能让 BR-09 错峰与「拥挤」标签在演示里
   真的触发。同一 POI 同一出发日永远同一个结果，刷新行程不会忽高忽低。
2. `TrafficForecastAdapter.forecast`：真实服务优先（配了 Key 且 base_url 非占位），
   无 Key / 请求失败时回落演示源，并打 `traffic:demo` 降级标记。页面会写明
   「演示人流」，不把模拟数据冒充真实客流。

`TrafficServerAdapter` 与其测试保持不变，供将来接真实批量异步服务使用。
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Final

import httpx

from app.adapters.base import BaseAdapter
from app.core.config import Settings

logger = logging.getLogger(__name__)

BATCH_SIZE = 50


def _parse_volume_payload(payload: Any) -> dict[int, int]:
    """兼容两种响应，且对「裸数组」不抛异常：

    {"data": {"205": 12000, ...}}
    {"data": [{"poiId": 205, "volume": 12000}, ...]}
    [{"poiId": 205, "volume": 12000}, ...]
    """
    raw = payload.get("data", payload) if isinstance(payload, dict) else payload
    result: dict[int, int] = {}

    if isinstance(raw, dict):
        for key, value in raw.items():
            try:
                poi_id = int(key)
            except (TypeError, ValueError):
                continue
            if isinstance(value, dict):
                value = value.get("volume") or value.get("historicalVolume")
            try:
                result[poi_id] = int(value)
            except (TypeError, ValueError):
                continue
        return result

    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            raw_id = item.get("poiId", item.get("poi_id"))
            raw_volume = item.get("volume", item.get("historicalVolume"))
            if raw_id is None or raw_volume is None:
                continue
            try:
                result[int(raw_id)] = int(raw_volume)
            except (TypeError, ValueError):
                continue

    return result


class TrafficServerAdapter(BaseAdapter):
    """人流量服务代理；没有 Key 时整体降级。"""

    name = "traffic"
    cache_ttl_seconds = 24 * 60 * 60

    async def get_historical_volume(
        self,
        poi_ids: Sequence[int],
        date_range: tuple[date, date],
    ) -> dict[int, int]:
        """批量返回 `{poi_id: historical_volume}`；失败时返回空 dict。"""
        ids = sorted({int(poi_id) for poi_id in poi_ids})
        if not ids:
            return {}

        if not self.available:
            self.degraded = True
            return {}

        result: dict[int, int] = {}
        for start in range(0, len(ids), BATCH_SIZE):
            chunk = ids[start : start + BATCH_SIZE]
            params = {
                "poiIds": ",".join(str(poi_id) for poi_id in chunk),
                "startDate": date_range[0].isoformat(),
                "endDate": date_range[1].isoformat(),
            }
            payload = await self.get_json("/traffic/historical", params)
            if payload is None:
                continue
            result.update(_parse_volume_payload(payload))

        return result


# ----------------------------------------------------------------------
# 同步演示源 + 真实源优先（对齐 adapters/weather.py，供同步生成主链路使用）
# ----------------------------------------------------------------------
# 演示人流量缓存 1 小时（与天气一致；同一行程详情页按同一 key 命中）。
DEMO_CACHE_TTL_SECONDS: Final = 3600


def demo_historical_volume(poi_id: int, capacity: int, day: date) -> int:
    """确定性演示历史人流量：同一 POI 同一出发日永远同一个结果。

    用 sha256 取 [0, 1) 的均匀值，映射到承载量的 5%~115%；承载量非正时
    返回 0，由 `calculate_crowd_index` 判成 UNKNOWN（不臆造拥挤度）。
    """
    if capacity <= 0:
        return 0
    digest = hashlib.sha256(f"traffic|{poi_id}|{day.isoformat()}".encode()).digest()
    roll = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF
    return round(capacity * (0.05 + roll * 1.10))


@dataclass
class TrafficForecast:
    """一次生成用到的历史人流量（POI id → 人流量）。"""

    volume_by_poi: dict[int, int] = field(default_factory=dict)
    source: str = "none"
    degraded: tuple[str, ...] = ()
    note: str = ""


class TrafficForecastAdapter:
    """历史人流量代理：真实服务优先，失败或无 Key 时回落确定性演示源。"""

    name = "traffic"

    def __init__(self, settings: Settings, *, client: httpx.Client | None = None) -> None:
        self._settings = settings
        self._api_key = settings.traffic_api_key.strip()
        self._base_url = settings.traffic_base_url.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(
                connect=settings.external_connect_timeout,
                read=settings.external_read_timeout,
                write=settings.external_read_timeout,
                pool=settings.external_connect_timeout,
            ),
        )
        self._cache: dict[
            tuple[tuple[tuple[int, int], ...], date], tuple[float, TrafficForecast]
        ] = {}
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        """配了 Key 且不是占位地址时才走真实服务。"""
        return bool(self._api_key) and "example.edu" not in self._base_url

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def forecast(
        self,
        capacity_by_poi: Mapping[int, int],
        start_date: date,
    ) -> TrafficForecast:
        """返回 `{poi_id: historical_volume}`；永远不会抛异常，失败就回落演示。"""
        key = (tuple(sorted(capacity_by_poi.items())), start_date)
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None and time.time() - cached[0] <= DEMO_CACHE_TTL_SECONDS:
            return cached[1]

        forecast: TrafficForecast | None = None
        if self.available and capacity_by_poi:
            forecast = self._fetch(capacity_by_poi, start_date)
        if forecast is None:
            forecast = self._demo(capacity_by_poi, start_date)
        with self._lock:
            self._cache[key] = (time.time(), forecast)
        return forecast

    def _fetch(
        self,
        capacity_by_poi: Mapping[int, int],
        start_date: date,
    ) -> TrafficForecast | None:
        """按 BATCH_SIZE 分批调用真实 /traffic/historical；任何失败都回落演示。

        复用 `TrafficServerAdapter` 的「每批最多 50 个 POI」约束，避免接真实服务后
        POI 数量一多就把超长 poiIds 拼进单个请求。逐批重试、单批失败只跳过该批，
        最后若没有任何有效数据则整体回落确定性演示人流。
        """
        base = self._base_url.removesuffix("/api")
        url = f"{base}/traffic/historical"
        ids = sorted(capacity_by_poi)
        volumes: dict[int, int] = {}
        last_error: Exception | None = None
        for start in range(0, len(ids), BATCH_SIZE):
            chunk = ids[start : start + BATCH_SIZE]
            payload: Any = None
            for attempt in range(self._settings.external_max_retries + 1):
                try:
                    response = self._client.get(
                        url,
                        params={
                            "poiIds": ",".join(str(poi_id) for poi_id in chunk),
                            "startDate": start_date.isoformat(),
                            "endDate": start_date.isoformat(),
                        },
                        headers={"key": self._api_key},
                    )
                    if response.status_code == 200:
                        payload = response.json()
                        break
                    last_error = RuntimeError(f"HTTP {response.status_code}")
                except (httpx.HTTPError, ValueError) as exc:
                    last_error = exc
                time.sleep(min(0.2 * (attempt + 1), 0.6))
            if payload is not None:
                volumes.update(_parse_volume_payload(payload))
        valid = {pid: vol for pid, vol in volumes.items() if pid in capacity_by_poi}
        if not valid:
            logger.warning("历史人流接口不可用（%s），本次使用演示人流", last_error)
            return None
        return TrafficForecast(
            volume_by_poi=valid,
            source="traffic",
            note="历史人流量来自人流服务（每批最多 50 个 POI 分批查询）",
        )

    def _demo(
        self,
        capacity_by_poi: Mapping[int, int],
        start_date: date,
    ) -> TrafficForecast:
        volumes = {
            poi_id: demo_historical_volume(poi_id, capacity, start_date)
            for poi_id, capacity in capacity_by_poi.items()
        }
        return TrafficForecast(
            volume_by_poi=volumes,
            source="demo",
            degraded=("traffic:demo",),
            note="未配置历史人流量服务，使用按景点与出发日生成的演示人流（非实时）",
        )


_ADAPTER: TrafficForecastAdapter | None = None
_ADAPTER_LOCK = threading.Lock()


def get_traffic_adapter(settings: Settings | None = None) -> TrafficForecastAdapter:
    """进程内单例：缓存与连接池复用。"""
    global _ADAPTER
    with _ADAPTER_LOCK:
        if _ADAPTER is None:
            _ADAPTER = TrafficForecastAdapter(settings or Settings())
        return _ADAPTER


def reset_traffic_adapter() -> None:
    """测试与配置热更新用：丢掉旧实例。"""
    global _ADAPTER
    with _ADAPTER_LOCK:
        if _ADAPTER is not None:
            _ADAPTER.close()
        _ADAPTER = None
