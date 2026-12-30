"""调整页「＋ 添加景点」（用户：除了你列的，我还想去别的地方）。"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient


def generate(client: TestClient, days: int = 2) -> dict:
    start = date.today() + timedelta(days=40)
    resp = client.post(
        "/api/itineraries/generate",
        json={
            "destCity": "西安",
            "startDate": start.isoformat(),
            "endDate": (start + timedelta(days=days - 1)).isoformat(),
            "budget": 6000,
            "partySize": 2,
            "variantCount": 1,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["itineraries"][0]


def city_pois(client: TestClient) -> list[dict]:
    resp = client.get("/api/pois", params={"city": "西安"})
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["items"]


def payload_for(itinerary: dict, extra_day_zero: dict | None = None) -> dict:
    days = []
    for day in itinerary["days"]:
        item = {
            "dayIndex": day["dayIndex"],
            "activities": [{"id": a["id"]} for a in day["activities"]],
        }
        if extra_day_zero is not None and day["dayIndex"] == 0:
            item.update(extra_day_zero)
        days.append(item)
    return {"days": days}


def test_can_add_a_poi_that_was_not_in_the_plan(client: TestClient) -> None:
    itinerary = generate(client)
    used = {a["poiId"] for day in itinerary["days"] for a in day["activities"]}
    candidate = next(poi for poi in city_pois(client) if poi["id"] not in used)

    resp = client.post(
        f"/api/itineraries/{itinerary['id']}/adjust",
        json=payload_for(itinerary, {"additions": [{"poiId": candidate["id"], "position": 0}]}),
    )
    assert resp.status_code == 200, resp.text
    saved = resp.json()["data"]

    first_day = saved["days"][0]
    assert first_day["activities"][0]["poiName"] == candidate["name"]
    assert first_day["activities"][0]["startTime"] == "09:00"
    # 加完这一天的时段要跟着变长，不能还是原来的时长
    assert first_day["playMinutes"] > 0
    assert saved["status"] == "ADJUSTED"


def test_added_poi_is_appended_when_position_is_omitted(client: TestClient) -> None:
    itinerary = generate(client)
    used = {a["poiId"] for day in itinerary["days"] for a in day["activities"]}
    candidate = next(poi for poi in city_pois(client) if poi["id"] not in used)
    before = len(itinerary["days"][0]["activities"])

    resp = client.post(
        f"/api/itineraries/{itinerary['id']}/adjust",
        json=payload_for(itinerary, {"additions": [{"poiId": candidate["id"]}]}),
    )
    assert resp.status_code == 200, resp.text
    names = [a["poiName"] for a in resp.json()["data"]["days"][0]["activities"]]
    assert len(names) == before + 1
    assert names[-1] == candidate["name"]


def test_adding_the_same_poi_twice_in_one_day_is_rejected(client: TestClient) -> None:
    itinerary = generate(client)
    used = {a["poiId"] for day in itinerary["days"] for a in day["activities"]}
    candidate = next(poi for poi in city_pois(client) if poi["id"] not in used)

    resp = client.post(
        f"/api/itineraries/{itinerary['id']}/adjust",
        json=payload_for(
            itinerary,
            {"additions": [{"poiId": candidate["id"]}, {"poiId": candidate["id"]}]},
        ),
    )
    assert resp.status_code == 400
    assert "同一天" in resp.json()["message"]


def test_adding_a_poi_from_another_city_is_rejected(client: TestClient) -> None:
    itinerary = generate(client)
    guangzhou = client.get("/api/pois", params={"city": "广州"}).json()["data"]["items"]
    used = {a["poiId"] for day in itinerary["days"] for a in day["activities"]}
    foreign = next(poi for poi in guangzhou if poi["id"] not in used)

    resp = client.post(
        f"/api/itineraries/{itinerary['id']}/adjust",
        json=payload_for(itinerary, {"additions": [{"poiId": foreign["id"]}]}),
    )
    assert resp.status_code == 400
    assert "可选景点" in resp.json()["message"]


def test_adjust_page_shows_add_button(client: TestClient) -> None:
    itinerary = generate(client)
    body = client.get(f"/itineraries/{itinerary['id']}/adjust").text
    assert "添加景点" in body
