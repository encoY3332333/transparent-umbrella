"""UC-05 行程调整页测试。

调整页曾经渲染一份写死的「杭州 → 西安 4 日」示例，页面内容和用户真实生成的
方案毫无关系；这里断言它读的是库里那条行程。
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient


def _generate(client: TestClient, *, days: int = 3, budget: int = 6000) -> dict:
    start = date.today() + timedelta(days=30)
    resp = client.post(
        "/api/itineraries/generate",
        json={
            "destCity": "西安",
            "startDate": start.isoformat(),
            "endDate": (start + timedelta(days=days - 1)).isoformat(),
            "budget": budget,
            "partySize": 2,
            "variantCount": 1,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["itineraries"][0]


def test_adjust_page_renders_real_itinerary(client: TestClient) -> None:
    itinerary = _generate(client)
    body = client.get(f"/itineraries/{itinerary['id']}/adjust").text

    assert "行程调整" in body
    assert itinerary["title"] in body
    for day in itinerary["days"]:
        assert f'data-day="{day["dayIndex"] + 1}"' in body
        for activity in day["activities"]:
            assert activity["poiName"] in body


def test_adjust_page_budget_matches_generated_plan(client: TestClient) -> None:
    itinerary = _generate(client, budget=8000)
    body = client.get(f"/itineraries/{itinerary['id']}/adjust").text

    assert 'id="budget-total"' in body
    assert f"¥{itinerary['budget']:.0f}" in body


def test_adjust_page_has_no_hardcoded_demo_content(client: TestClient) -> None:
    """真实的西安 3 日行程里不会出现示例文案里的「杭州」。"""
    itinerary = _generate(client)
    body = client.get(f"/itineraries/{itinerary['id']}/adjust").text

    assert "杭州" not in body


def test_adjust_page_404_for_missing_itinerary(client: TestClient) -> None:
    resp = client.get("/itineraries/999999/adjust")

    assert resp.status_code == 404
    assert "找不到这条行程" in resp.text


def test_adjust_page_exposes_local_action_hooks(client: TestClient) -> None:
    itinerary = _generate(client)
    body = client.get(f"/itineraries/{itinerary['id']}/adjust").text

    assert 'data-action="move-up"' in body
    assert 'data-action="move-down"' in body
    assert 'data-action="delete"' in body
    assert "data-lock" in body
    assert "data-undo" in body
    assert "data-redo" in body
    assert "最多撤销 5 步" in body
