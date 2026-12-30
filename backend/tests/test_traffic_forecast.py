"""历史人流量演示源与主链路接入（Issue #86）。

覆盖四类行为：
1. 无真实服务时回落确定性演示人流，打 `traffic:demo` 降级标记；
2. 同一 POI 同一出发日恒定、不同 POI 有差异，且拥挤度分布能触发 BR-09；
3. 真实服务优先，失败时回落演示；
4. 生成主链路真正把拥挤度落库、进响应，并在页面标注「演示人流」，
   不再让 BR-09 与拥挤度权重 0.23 空转。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters.traffic import (
    BATCH_SIZE,
    TrafficForecastAdapter,
    demo_historical_volume,
    get_traffic_adapter,
    reset_traffic_adapter,
)
from app.core.config import Settings
from app.engine.crowd import calculate_crowd_index


def make_adapter(**overrides: Any) -> TrafficForecastAdapter:
    settings = Settings(**overrides)
    return TrafficForecastAdapter(settings)


class TestDemoForecast:
    def test_without_key_uses_demo_and_marks_degraded(self) -> None:
        adapter = make_adapter(traffic_api_key="")
        forecast = adapter.forecast({205: 5000, 206: 3000}, date(2027, 1, 1))
        assert forecast.source == "demo"
        assert forecast.degraded == ("traffic:demo",)
        assert set(forecast.volume_by_poi) == {205, 206}

    def test_demo_is_deterministic(self) -> None:
        caps = {205: 5000, 206: 3000, 207: 800}
        first = make_adapter(traffic_api_key="").forecast(caps, date(2027, 1, 1))
        second = make_adapter(traffic_api_key="").forecast(caps, date(2027, 1, 1))
        assert first.volume_by_poi == second.volume_by_poi

    def test_demo_differs_between_pois(self) -> None:
        caps = {poi_id: 5000 for poi_id in range(1, 40)}
        volumes = make_adapter(traffic_api_key="").forecast(caps, date(2027, 1, 1))
        assert len(set(volumes.volume_by_poi.values())) > 20

    def test_demo_produces_some_busy_pois_for_br09(self) -> None:
        """拥挤度分布要能真正触发 BR-09（≥80）与「拥挤」标签，否则演示没意义。"""
        caps = {poi_id: 5000 for poi_id in range(1, 60)}
        volumes = make_adapter(traffic_api_key="").forecast(caps, date(2027, 1, 1))
        indices = [calculate_crowd_index(volumes.volume_by_poi[pid], 5000) for pid in caps]
        assert any(idx is not None and idx >= 80 for idx in indices)
        assert any(idx is not None and idx < 80 for idx in indices)

    def test_capacity_zero_stays_unknown(self) -> None:
        """承载量非正时不能臆造拥挤度。"""
        assert demo_historical_volume(205, 0, date(2027, 1, 1)) == 0
        assert calculate_crowd_index(0, 0) is None
        forecast = make_adapter(traffic_api_key="").forecast({205: 0}, date(2027, 1, 1))
        assert calculate_crowd_index(forecast.volume_by_poi[205], 0) is None

    def test_cache_returns_same_object_within_ttl(self) -> None:
        adapter = make_adapter(traffic_api_key="")
        first = adapter.forecast({205: 5000}, date(2027, 1, 1))
        second = adapter.forecast({205: 5000}, date(2027, 1, 1))
        assert first is second


class TestRealSourcePriority:
    def test_real_service_when_configured(self, monkeypatch: pytest.MonkeyPatch) -> None:
        adapter = make_adapter(
            traffic_api_key="demo-key",
            traffic_base_url="https://traffic.real.edu/api",
            external_max_retries=0,
        )
        assert adapter.available is True

        def fake_get(url: str, **_: Any) -> httpx.Response:
            assert url.endswith("/traffic/historical")
            return httpx.Response(200, json={"data": {"205": 4200}})

        monkeypatch.setattr(adapter._client, "get", fake_get)
        forecast = adapter.forecast({205: 5000}, date(2027, 1, 1))
        assert forecast.source == "traffic"
        assert forecast.degraded == ()
        assert forecast.volume_by_poi == {205: 4200}

    def test_failure_falls_back_to_demo(self, monkeypatch: pytest.MonkeyPatch) -> None:
        adapter = make_adapter(
            traffic_api_key="demo-key",
            traffic_base_url="https://traffic.real.edu/api",
            external_max_retries=0,
        )

        def fake_get(url: str, **_: Any) -> httpx.Response:
            return httpx.Response(503)

        monkeypatch.setattr(adapter._client, "get", fake_get)
        forecast = adapter.forecast({205: 5000}, date(2027, 1, 1))
        assert forecast.source == "demo"
        assert forecast.degraded == ("traffic:demo",)
        assert 205 in forecast.volume_by_poi

    def test_placeholder_url_never_calls_real(self) -> None:
        adapter = make_adapter(
            traffic_api_key="demo-key",
            traffic_base_url="https://traffic.example.edu/api",
        )
        assert adapter.available is False

    def test_real_service_batches_at_most_50_pois(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """真实源按 BATCH_SIZE 分批，不能把超长 poiIds 一次拼进单请求。"""
        adapter = make_adapter(
            traffic_api_key="demo-key",
            traffic_base_url="https://traffic.real.edu/api",
            external_max_retries=0,
        )
        caps = {poi_id: 5000 for poi_id in range(1, 121)}  # 120 个 POI → 3 批
        batch_sizes: list[int] = []

        def fake_get(url: str, params: dict[str, Any], **_: Any) -> httpx.Response:
            ids = [int(x) for x in params["poiIds"].split(",")]
            batch_sizes.append(len(ids))
            return httpx.Response(200, json={"data": {str(pid): pid * 10 for pid in ids}})

        monkeypatch.setattr(adapter._client, "get", fake_get)
        forecast = adapter.forecast(caps, date(2027, 1, 1))
        assert forecast.source == "traffic"
        assert forecast.degraded == ()
        assert all(size <= BATCH_SIZE for size in batch_sizes)
        assert len(batch_sizes) == 3
        assert sum(batch_sizes) == 120
        assert forecast.volume_by_poi == {pid: pid * 10 for pid in caps}

    def test_partial_batch_failure_keeps_succeeded_batches(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """单批失败只跳过该批，其余批结果仍然保留，不整体回落演示。"""
        adapter = make_adapter(
            traffic_api_key="demo-key",
            traffic_base_url="https://traffic.real.edu/api",
            external_max_retries=0,
        )
        caps = {poi_id: 5000 for poi_id in range(1, 121)}
        calls = 0

        def fake_get(url: str, params: dict[str, Any], **_: Any) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 2:
                return httpx.Response(503)
            ids = [int(x) for x in params["poiIds"].split(",")]
            return httpx.Response(200, json={"data": {str(pid): pid * 10 for pid in ids}})

        monkeypatch.setattr(adapter._client, "get", fake_get)
        forecast = adapter.forecast(caps, date(2027, 1, 1))
        assert forecast.source == "traffic"
        assert forecast.degraded == ()
        assert len(forecast.volume_by_poi) == 70  # 第 2 批 50 个失败，其余 50+20 成功


class TestGeneratePipeline:
    def test_generate_persists_crowd_and_marks_demo(self, client: TestClient) -> None:
        """真实生成链路：拥挤度进方案、进响应，并标 traffic:demo。"""
        reset_traffic_adapter()
        start = date.today() + timedelta(days=30)
        resp = client.post(
            "/api/itineraries/generate",
            json={
                "destCity": "西安",
                "startDate": start.isoformat(),
                "endDate": (start + timedelta(days=2)).isoformat(),
                "budget": 6000,
                "partySize": 2,
                "variantCount": 1,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert "traffic:demo" in data["degraded"]
        activities = [act for day in data["itineraries"][0]["days"] for act in day["activities"]]
        assert activities
        assert all(act["crowdIndex"] is not None for act in activities)
        assert all(act["crowdDemo"] is True for act in activities)
        assert all(0 <= act["crowdIndex"] <= 100 for act in activities)

    def test_drawer_and_timeline_label_demo_traffic(self, client: TestClient) -> None:
        """详情页与抽屉要写出「演示人流」，不把模拟数据当真实客流。"""
        reset_traffic_adapter()
        start = date.today() + timedelta(days=30)
        plan = client.post(
            "/api/itineraries/generate",
            json={
                "destCity": "西安",
                "startDate": start.isoformat(),
                "endDate": (start + timedelta(days=1)).isoformat(),
                "budget": 6000,
                "partySize": 2,
                "variantCount": 1,
            },
        ).json()["data"]["itineraries"][0]
        detail = client.get(f"/itineraries/{plan['id']}").text
        assert "演示" in detail
        first_act = plan["days"][0]["activities"][0]
        drawer = client.get(f"/itineraries/{plan['id']}/activities/{first_act['id']}").text
        assert "演示人流" in drawer

    def test_singleton_can_be_reset(self) -> None:
        first = get_traffic_adapter()
        reset_traffic_adapter()
        assert get_traffic_adapter() is not first
