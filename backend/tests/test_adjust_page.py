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


# ---------------------------------------------------------------- 保存调整
def _days_payload(itinerary: dict, ids_per_day: list[list[int]], locks: dict | None = None):
    locks = locks or {}
    days = []
    for index, ids in enumerate(ids_per_day):
        days.append(
            {
                "dayIndex": index,
                "activities": [
                    {"id": activity_id, "locked": bool(locks.get(activity_id))}
                    for activity_id in ids
                ],
            }
        )
    return {"days": days}


def _ids_by_day(itinerary: dict) -> list[list[int]]:
    return [[activity["id"] for activity in day["activities"]] for day in itinerary["days"]]


def test_adjust_saves_new_order(client: TestClient) -> None:
    itinerary = _generate(client, days=3)
    ids = _ids_by_day(itinerary)
    # 第 1 天整体倒序，模拟用户把两个活动换个先后
    reversed_first = list(reversed(ids[0]))
    expected_names = [
        next(a["poiName"] for a in itinerary["days"][0]["activities"] if a["id"] == activity_id)
        for activity_id in reversed_first
    ]

    resp = client.post(
        f"/api/itineraries/{itinerary['id']}/adjust",
        json=_days_payload(itinerary, [reversed_first] + ids[1:]),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["code"] == "OK"
    saved = body["data"]
    assert saved["status"] == "ADJUSTED"
    assert [a["poiName"] for a in saved["days"][0]["activities"]] == expected_names
    # 时间轴要重排成递增，不能两条活动都压在 09:00
    starts = [a["startMinute"] for a in saved["days"][0]["activities"]]
    assert starts == sorted(starts)
    assert len(set(starts)) == len(starts)

    # 再查一次，确认真的落库了
    again = client.get(f"/api/itineraries/{itinerary['id']}").json()["data"]
    assert [a["poiName"] for a in again["days"][0]["activities"]] == expected_names


def test_adjust_deletes_activity(client: TestClient) -> None:
    itinerary = _generate(client, days=2)
    ids = _ids_by_day(itinerary)
    removed_name = next(
        a["poiName"] for a in itinerary["days"][0]["activities"] if a["id"] == ids[0][0]
    )
    remaining = ids[0][1:]

    resp = client.post(
        f"/api/itineraries/{itinerary['id']}/adjust",
        json=_days_payload(itinerary, [remaining] + ids[1:]),
    )
    assert resp.status_code == 200, resp.text
    saved = resp.json()["data"]

    assert len(saved["days"][0]["activities"]) == len(remaining)
    assert all(a["poiName"] != removed_name for d in saved["days"] for a in d["activities"])


def test_adjust_replaces_poi(client: TestClient) -> None:
    itinerary = _generate(client, days=2)
    ids = _ids_by_day(itinerary)
    used = {a["poiId"] for day in itinerary["days"] for a in day["activities"]}
    candidates = client.get("/api/pois", params={"city": "西安"}).json()["data"]["items"]
    candidate = next(item for item in candidates if item["id"] not in used)

    payload = _days_payload(itinerary, ids)
    payload["days"][0]["activities"][0]["poiId"] = candidate["id"]
    resp = client.post(f"/api/itineraries/{itinerary['id']}/adjust", json=payload)

    assert resp.status_code == 200, resp.text
    first = resp.json()["data"]["days"][0]["activities"][0]
    assert first["poiId"] == candidate["id"]
    assert first["poiName"] == candidate["name"]
    assert first["cost"] == candidate["price"]


def test_adjust_rejects_foreign_activity(client: TestClient) -> None:
    itinerary = _generate(client, days=2)
    payload = _days_payload(itinerary, _ids_by_day(itinerary))
    payload["days"][0]["activities"].append({"id": 999999, "locked": False})

    resp = client.post(f"/api/itineraries/{itinerary['id']}/adjust", json=payload)

    assert resp.status_code == 400, resp.text
    assert resp.json()["code"] == "PARAM_INVALID"


def test_adjust_keeps_lock_flag(client: TestClient) -> None:
    itinerary = _generate(client, days=2)
    ids = _ids_by_day(itinerary)
    locked_id = ids[0][0]

    resp = client.post(
        f"/api/itineraries/{itinerary['id']}/adjust",
        json=_days_payload(itinerary, ids, locks={locked_id: True}),
    )

    assert resp.status_code == 200, resp.text
    first = resp.json()["data"]["days"][0]["activities"][0]
    assert first["id"] == locked_id
    assert first["locked"] is True
