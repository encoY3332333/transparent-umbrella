"""天气预报适配器（Issue #86）。

**为什么现在才有这个文件**：`BR-08`（恶劣天气禁排户外）和 `WeatherFit`
（天气适合度权重 0.25）在引擎里早就写好了，但 `PlanContext.weather_by_day`
一直是空的——没有数据源，天气这一维等于没参与排程。行程理由里那句
「未取到天气预报，未做天气校验」就是这个缺口的表现。

数据源：

1. `openweathermap`：`/data/2.5/forecast`（5 天 / 3 小时，免费档可用），
   需要 `WEATHER_API_KEY`。按天取「当天最差天气」参与 BR-08——
   下午有雷阵雨，上午排户外同样会被中午的雨打断，取最差更保守。
2. `demo`：没有 Key 或请求失败时的确定性演示预报。按城市 + 日期做哈希，
   再按月份的气候分布取天气，同一城市同一天永远得到同一个结果
   （否则刷新一次行程就变一次，用户会以为系统在乱排）。
   它**不是实时天气**：响应里会带 `weather:demo` 降级标记，页面上也会写
   「演示天气」，不能拿它当真实预报用。

**为什么是同步实现**：行程生成走同步 `PlanService`（SQLAlchemy 同步会话），
在同步函数里 `asyncio.run` 会每次新建事件循环；直接把适配器写成同步
httpx 客户端，超时、重试、缓存都在一处，反而更简单。
本文件仍在 `adapters/` 下，service 层不直接碰 httpx 的分层约束不变。
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Final

import httpx

from app.core.config import Settings
from app.engine.scorer import (
    WEATHER_CLEAR,
    WEATHER_CLOUDY,
    WEATHER_HEAT,
    WEATHER_OVERCAST,
    WEATHER_RAIN,
    WEATHER_STORM,
    WEATHER_WIND,
)

logger = logging.getLogger(__name__)

# 缓存 1 小时：预报本身是 3 小时粒度，再密没有意义，还会浪费调用次数。
CACHE_TTL_SECONDS: Final = 3600
# 最多取 5 天：免费档只给 5 天，行程超过 5 天的部分按「最近一天」外推并标注。
MAX_FORECAST_DAYS: Final = 5

# 季度气候分布（月份 -> [(天气, 权重)]）。用于演示预报，不是真实气象数据。
_SEASON_TABLE: Final[dict[str, list[tuple[str, int]]]] = {
    "winter": [
        (WEATHER_CLEAR, 38),
        (WEATHER_CLOUDY, 30),
        (WEATHER_OVERCAST, 20),
        (WEATHER_RAIN, 8),
        (WEATHER_WIND, 4),
    ],
    "spring": [
        (WEATHER_CLEAR, 36),
        (WEATHER_CLOUDY, 30),
        (WEATHER_OVERCAST, 16),
        (WEATHER_RAIN, 16),
        (WEATHER_WIND, 2),
    ],
    "summer": [
        (WEATHER_CLEAR, 34),
        (WEATHER_CLOUDY, 26),
        (WEATHER_OVERCAST, 10),
        (WEATHER_RAIN, 18),
        (WEATHER_HEAT, 10),
        (WEATHER_WIND, 2),
    ],
    "autumn": [
        (WEATHER_CLEAR, 44),
        (WEATHER_CLOUDY, 30),
        (WEATHER_OVERCAST, 16),
        (WEATHER_RAIN, 10),
    ],
}


def _season(month: int) -> str:
    if month in (12, 1, 2):
        return "winter"
    if month in (3, 4, 5):
        return "spring"
    if month in (6, 7, 8):
        return "summer"
    return "autumn"


def _demo_temperature(month: int, roll: int) -> tuple[float, float]:
    """演示预报的温度区间：冬季 -3~8℃，盛夏 26~39℃。"""
    if month in (12, 1, 2):
        low, span = -3.0, 11.0
    elif month in (3, 4, 5):
        low, span = 9.0, 14.0
    elif month in (6, 7, 8):
        low, span = 26.0, 13.0
    else:
        low, span = 12.0, 13.0
    lowest = low + (roll % 7)
    return round(lowest, 1), round(lowest + span * 0.6, 1)


def _demo_weather(city: str, day: date) -> tuple[str, float, float]:
    """确定性演示天气：同一城市同一天永远同一个结果。"""
    digest = hashlib.sha256(f"{city}|{day.isoformat()}".encode()).digest()
    roll = int.from_bytes(digest[:4], "big")
    table = _SEASON_TABLE[_season(day.month)]
    total = sum(weight for _, weight in table)
    pick = roll % total
    code = table[-1][0]
    for candidate, weight in table:
        if pick < weight:
            code = candidate
            break
        pick -= weight
    low, high = _demo_temperature(day.month, roll >> 8)
    if code == WEATHER_HEAT:
        high = max(high, 38.5)
    if code == WEATHER_RAIN and roll % 3 == 0:
        # 少量雨天升级成暴雨：让 BR-08 在演示里真的能触发一次
        code = WEATHER_STORM
    return code, low, high


@dataclass
class WeatherForecast:
    """一次生成用到的天气数据。"""

    by_day: dict[date, str] = field(default_factory=dict)
    temps: dict[date, tuple[float, float]] = field(default_factory=dict)
    source: str = "none"
    degraded: tuple[str, ...] = ()
    note: str = ""

    def code_of(self, day: date) -> str | None:
        return self.by_day.get(day)

    def temp_of(self, day: date) -> tuple[float, float] | None:
        return self.temps.get(day)


class WeatherAdapter:
    """天气预报代理：真实接口优先，失败或多日超限时回落演示预报。"""

    name = "weather"

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self._settings = settings
        self._api_key = settings.weather_api_key.strip()
        self._base_url = settings.weather_base_url.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(
                connect=settings.external_connect_timeout,
                read=settings.external_read_timeout,
                write=settings.external_read_timeout,
                pool=settings.external_connect_timeout,
            ),
        )
        self._cache: dict[tuple[str, date, int], tuple[float, WeatherForecast]] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    @property
    def available(self) -> bool:
        """配了 Key 且不是纯演示档时走真实接口。"""
        return bool(self._api_key) and bool(self._base_url)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    # ------------------------------------------------------------------
    def forecast(
        self,
        city: str,
        start_date: date,
        days: int,
        *,
        lat: float | None = None,
        lng: float | None = None,
    ) -> WeatherForecast:
        """取 `days` 天的天气；永远不会抛异常，失败就回落演示预报。"""
        days = max(1, min(int(days), 15))
        key = (city, start_date, days)
        cached = self._cached(key)
        if cached is not None:
            return cached

        forecast: WeatherForecast | None = None
        if self.available and lat is not None and lng is not None:
            forecast = self._fetch(city, start_date, days, lat, lng)
        if forecast is None:
            forecast = self._demo(city, start_date, days)
        self._remember(key, forecast)
        return forecast

    # ------------------------------------------------------------------
    def _cached(self, key: tuple[str, date, int]) -> WeatherForecast | None:
        with self._lock:
            item = self._cache.get(key)
            if item is None:
                return None
            stamp, forecast = item
            if time.time() - stamp > CACHE_TTL_SECONDS:
                self._cache.pop(key, None)
                return None
            return forecast

    def _remember(self, key: tuple[str, date, int], forecast: WeatherForecast) -> None:
        with self._lock:
            self._cache[key] = (time.time(), forecast)

    # ------------------------------------------------------------------
    def _fetch(
        self, city: str, start_date: date, days: int, lat: float, lng: float
    ) -> WeatherForecast | None:
        """调用 OpenWeatherMap 5 天 / 3 小时预报，按天聚合成「当天最差天气」。"""
        base = self._base_url.removesuffix("/data/3.0").removesuffix("/data/2.5")
        url = f"{base}/data/2.5/forecast"
        params: dict[str, Any] = {
            "lat": round(lat, 4),
            "lon": round(lng, 4),
            "appid": self._api_key,
            "units": "metric",
            "lang": "zh_cn",
        }
        payload: dict[str, Any] | None = None
        last_error: Exception | None = None
        for attempt in range(self._settings.external_max_retries + 1):
            try:
                response = self._client.get(url, params=params)
                if response.status_code == 200:
                    payload = response.json()
                    break
                last_error = RuntimeError(f"HTTP {response.status_code}")
            except (httpx.HTTPError, ValueError) as exc:  # 网络/解析异常一律降级
                last_error = exc
            time.sleep(min(0.2 * (attempt + 1), 0.6))
        if not isinstance(payload, dict):
            logger.warning("天气接口不可用（%s），本次使用演示预报", last_error)
            return None

        slots = payload.get("list")
        if not isinstance(slots, list) or not slots:
            logger.warning("天气接口返回结构异常，本次使用演示预报")
            return None

        by_day: dict[date, str] = {}
        temps: dict[date, tuple[float, float]] = {}
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            stamp = slot.get("dt_txt")
            if not isinstance(stamp, str) or " " not in stamp:
                continue
            try:
                day = date.fromisoformat(stamp.split(" ")[0])
            except ValueError:
                continue
            if day < start_date or day >= start_date + timedelta(days=days):
                continue
            code = _map_openweather(slot)
            # 同一天多个时次取「最差」：上午晴、下午雷雨，不能当晴天排户外
            if day not in by_day or _severity(code) > _severity(by_day[day]):
                by_day[day] = code
            main = _as_dict(slot.get("main"))
            try:
                lowest = float(main.get("temp_min") or 0.0)
                highest = float(main.get("temp_max") or 0.0)
            except (TypeError, ValueError):
                continue
            current = temps.get(day)
            if current is None:
                temps[day] = (lowest, highest)
            else:
                temps[day] = (min(current[0], lowest), max(current[1], highest))

        if not by_day:
            return None

        # 免费档只有 5 天：超出部分按最后一个可用日期外推，并在提示里说明
        last_day = max(by_day)
        for offset in range(days):
            day = start_date + timedelta(days=offset)
            if day not in by_day:
                by_day[day] = by_day.get(last_day, WEATHER_CLOUDY)
                temps.setdefault(day, temps.get(last_day, (15.0, 22.0)))

        return WeatherForecast(
            by_day=dict(sorted(by_day.items())),
            temps=dict(sorted(temps.items())),
            source="openweathermap",
            degraded=(),
            note="天气预报来自 OpenWeatherMap（5 天 / 3 小时，按天取最差）",
        )

    # ------------------------------------------------------------------
    def _demo(self, city: str, start_date: date, days: int) -> WeatherForecast:
        by_day: dict[date, str] = {}
        temps: dict[date, tuple[float, float]] = {}
        for offset in range(days):
            day = start_date + timedelta(days=offset)
            code, low, high = _demo_weather(city, day)
            by_day[day] = code
            temps[day] = (low, high)
        return WeatherForecast(
            by_day=by_day,
            temps=temps,
            source="demo",
            degraded=("weather:demo",),
            note="未配置天气接口 Key，使用按城市与日期生成的演示天气（非实时）",
        )


# ----------------------------------------------------------------------
# OpenWeatherMap 天气码 → 本项目的 7 类天气
# ----------------------------------------------------------------------
def _as_dict(value: Any) -> dict[str, Any]:
    """OpenWeatherMap 的字段可能是 null / 非预期类型，统一收成空字典。"""
    return value if isinstance(value, dict) else {}


def _map_openweather(slot: dict[str, Any]) -> str:
    weather = slot.get("weather")
    code = 800
    if isinstance(weather, list) and weather:
        first = _as_dict(weather[0])
        try:
            code = int(first.get("id", 800))
        except (TypeError, ValueError):
            code = 800
    wind = _as_dict(slot.get("wind"))
    try:
        wind_speed = float(wind.get("speed", 0.0))
    except (TypeError, ValueError):
        wind_speed = 0.0
    main = _as_dict(slot.get("main"))
    try:
        temp_max = float(main.get("temp_max", 0.0))
    except (TypeError, ValueError):
        temp_max = 0.0

    # 雷暴（200–232）里带暴雨/冰雹的几个码按「暴雨」处理，其余按雨
    if code in (202, 210, 211, 212, 221) or 502 <= code <= 504:
        return WEATHER_STORM
    if 200 <= code < 600:
        return WEATHER_RAIN
    if 600 <= code < 700:
        # 雪按降雨处理：对户外行程的影响等价
        return WEATHER_RAIN
    if code == 781 or wind_speed >= 10.8:  # 10.8 m/s ≈ 6 级风
        return WEATHER_WIND
    if temp_max >= 38.0:
        return WEATHER_HEAT
    if code == 800:
        return WEATHER_CLEAR
    if code in (801, 802):
        return WEATHER_CLOUDY
    return WEATHER_OVERCAST


_SEVERITY: Final[dict[str, int]] = {
    WEATHER_CLEAR: 0,
    WEATHER_CLOUDY: 1,
    WEATHER_OVERCAST: 2,
    WEATHER_RAIN: 3,
    WEATHER_WIND: 4,
    WEATHER_HEAT: 4,
    WEATHER_STORM: 5,
}


def _severity(code: str) -> int:
    return _SEVERITY.get(code, 1)


_ADAPTER: WeatherAdapter | None = None
_ADAPTER_LOCK = threading.Lock()

# 天气码 → 中文（页面展示用，不参与判断）。
WEATHER_LABELS: Final[dict[str, str]] = {
    WEATHER_CLEAR: "晴",
    WEATHER_CLOUDY: "多云",
    WEATHER_OVERCAST: "阴",
    WEATHER_RAIN: "雨",
    WEATHER_STORM: "暴雨",
    WEATHER_WIND: "大风",
    WEATHER_HEAT: "高温",
}


def weather_label(code: str | None) -> str | None:
    """天气码 → 中文名；未知码返回 None，不猜。"""
    if not code:
        return None
    return WEATHER_LABELS.get(code)


def weather_text(forecast: WeatherForecast, day: date) -> str | None:
    """一天的展示文本：「晴 2–9℃」，演示源追加「· 演示天气」。"""
    code = forecast.code_of(day)
    label = weather_label(code)
    if label is None:
        return None
    temps = forecast.temp_of(day)
    text = f"{label} {temps[0]:.0f}–{temps[1]:.0f}℃" if temps else label
    if forecast.source == "demo":
        text += " · 演示天气"
    return text


def get_weather_adapter(settings: Settings | None = None) -> WeatherAdapter:
    """进程内单例：缓存与连接池复用，避免每次生成都新建客户端。"""
    global _ADAPTER
    with _ADAPTER_LOCK:
        if _ADAPTER is None:
            _ADAPTER = WeatherAdapter(settings or Settings())
        return _ADAPTER


def reset_weather_adapter() -> None:
    """测试与配置热更新用：丢掉旧实例（旧客户端一起关闭）。"""
    global _ADAPTER
    with _ADAPTER_LOCK:
        if _ADAPTER is not None:
            _ADAPTER.close()
        _ADAPTER = None


__all__ = [
    "MAX_FORECAST_DAYS",
    "WEATHER_LABELS",
    "WeatherAdapter",
    "WeatherForecast",
    "get_weather_adapter",
    "reset_weather_adapter",
    "weather_label",
    "weather_text",
]
