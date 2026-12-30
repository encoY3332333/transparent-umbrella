"""天气适配器（Issue #86）。

覆盖三类行为：
1. 没有 Key 时回落确定性演示预报，并打 `weather:demo` 降级标记；
2. OpenWeatherMap 响应按「当天最差天气」聚合成 7 类天气码；
3. 页面展示文本带上来源，避免把演示天气当真实预报。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.adapters.weather import (
    WeatherAdapter,
    _map_openweather,
    weather_label,
    weather_text,
)
from app.core.config import Settings


def make_adapter(**overrides: Any) -> WeatherAdapter:
    settings = Settings(**overrides)
    return WeatherAdapter(settings)


class TestDemoForecast:
    def test_without_key_uses_demo_and_marks_degraded(self) -> None:
        adapter = make_adapter(weather_api_key="")
        forecast = adapter.forecast("西安", date(2027, 1, 1), 4)
        assert forecast.source == "demo"
        assert forecast.degraded == ("weather:demo",)
        assert len(forecast.by_day) == 4
        assert all(day in forecast.temps for day in forecast.by_day)

    def test_demo_forecast_is_deterministic(self) -> None:
        first = make_adapter(weather_api_key="").forecast("西安", date(2027, 1, 1), 5)
        second = make_adapter(weather_api_key="").forecast("西安", date(2027, 1, 1), 5)
        assert first.by_day == second.by_day

    def test_demo_forecast_differs_between_cities(self) -> None:
        xian = make_adapter(weather_api_key="").forecast("西安", date(2027, 1, 1), 5)
        beijing = make_adapter(weather_api_key="").forecast("北京", date(2027, 1, 1), 5)
        assert xian.by_day != beijing.by_day

    def test_weather_text_marks_demo_source(self) -> None:
        adapter = make_adapter(weather_api_key="")
        forecast = adapter.forecast("西安", date(2027, 1, 1), 2)
        text = weather_text(forecast, date(2027, 1, 1))
        assert text is not None
        assert "演示天气" in text

    def test_unknown_code_has_no_label(self) -> None:
        assert weather_label(None) is None
        assert weather_label("VOLCANO") is None
        assert weather_label("CLEAR") == "晴"


class TestOpenWeatherMapping:
    def slot(self, code: int, temp_max: float = 25.0, wind: float = 3.0) -> dict[str, Any]:
        return {
            "weather": [{"id": code}],
            "main": {"temp_max": temp_max},
            "wind": {"speed": wind},
        }

    def test_clear_and_cloudy(self) -> None:
        assert _map_openweather(self.slot(800)) == "CLEAR"
        assert _map_openweather(self.slot(802)) == "CLOUDY"
        assert _map_openweather(self.slot(804)) == "OVERCAST"

    def test_rain_and_storm(self) -> None:
        assert _map_openweather(self.slot(500)) == "RAIN"
        assert _map_openweather(self.slot(502)) == "STORM"
        assert _map_openweather(self.slot(211)) == "STORM"

    def test_wind_and_heat_take_precedence(self) -> None:
        assert _map_openweather(self.slot(800, wind=12.0)) == "WIND"
        assert _map_openweather(self.slot(800, temp_max=39.5)) == "HEAT"

    def test_missing_fields_default_to_clear(self) -> None:
        assert _map_openweather({}) == "CLEAR"


class TestForecastShape:
    def test_days_are_clipped_to_a_sane_range(self) -> None:
        adapter = make_adapter(weather_api_key="")
        forecast = adapter.forecast("西安", date(2027, 1, 1), 99)
        assert len(forecast.by_day) == 15

    def test_cache_returns_same_object_within_ttl(self) -> None:
        adapter = make_adapter(weather_api_key="")
        first = adapter.forecast("西安", date(2027, 1, 1), 3)
        second = adapter.forecast("西安", date(2027, 1, 1), 3)
        assert first is second
