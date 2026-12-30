"""后台 POI 维护接口（Issue #12 / UC-08）的契约测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient


def _detail_payload(detail: dict[str, object]) -> dict[str, object]:
    return {
        key: detail[key]
        for key in (
            "name",
            "city",
            "category",
            "lat",
            "lng",
            "openTime",
            "closeTime",
            "crossMidnight",
            "price",
            "capacity",
            "tags",
            "status",
        )
    }


def test_list_shows_seed_pois_with_camel_case(client: TestClient) -> None:
    body = client.get("/api/admin/pois", params={"city": "西安", "size": 100}).json()
    assert body["code"] == "OK"
    assert body["data"]["total"] >= 20
    item = next(row for row in body["data"]["items"] if row["id"] == 205)
    assert item["name"] == "陕西历史博物馆"
    assert item["openTime"] == "09:00"
    assert item["crossMidnight"] is False
    assert item["source"] == "SEED"


def test_update_seed_poi_and_disable_hides_from_candidate_pool(client: TestClient) -> None:
    detail = client.get("/api/admin/pois/205").json()["data"]
    payload = _detail_payload(detail)
    payload["name"] = "陕西历史博物馆（后台核对）"
    payload["status"] = "INACTIVE"

    resp = client.put("/api/admin/pois/205", json=payload)
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["name"] == "陕西历史博物馆（后台核对）"
    assert resp.json()["data"]["status"] == "INACTIVE"

    visible = client.get("/api/pois", params={"city": "西安"}).json()["data"]["items"]
    assert 205 not in [row["id"] for row in visible]

    # 再发布后恢复可见
    resp = client.patch("/api/admin/pois/205/status", json={"status": "PUBLISHED"})
    assert resp.status_code == 200
    visible = client.get("/api/pois", params={"city": "西安"}).json()["data"]["items"]
    assert 205 in [row["id"] for row in visible]


def test_create_poi_requires_publish_before_entering_candidate_pool(client: TestClient) -> None:
    payload = {
        "name": "后台新增的测试景点",
        "city": "西安",
        "category": "INDOOR",
        "lat": 34.25,
        "lng": 108.94,
        "openTime": "09:00",
        "closeTime": "18:00",
        "crossMidnight": False,
        "price": 0,
        "capacity": 100,
        "tags": ["人文历史"],
        "status": "DRAFT",
    }
    created = client.post("/api/admin/pois", json=payload)
    assert created.status_code == 201, created.text
    poi = created.json()["data"]
    assert poi["id"] >= 600_000
    assert poi["status"] == "DRAFT"

    draft_items = client.get("/api/pois", params={"city": "西安"}).json()["data"]["items"]
    assert poi["id"] not in [row["id"] for row in draft_items]

    client.patch(f"/api/admin/pois/{poi['id']}/status", json={"status": "PUBLISHED"})
    published_items = client.get("/api/pois", params={"city": "西安"}).json()["data"]["items"]
    assert poi["id"] in [row["id"] for row in published_items]


def test_capacity_zero_is_rejected_with_field(client: TestClient) -> None:
    detail = client.get("/api/admin/pois/205").json()["data"]
    payload = _detail_payload(detail)
    payload["capacity"] = 0
    resp = client.put("/api/admin/pois/205", json=payload)
    assert resp.status_code == 400
    assert resp.json()["code"] == "PARAM_INVALID"
    assert resp.json()["details"][0]["field"] == "capacity"


def test_csv_import_partial_failure_and_audit(client: TestClient) -> None:
    csv_text = (
        "name,city,category,lat,lng,openTime,closeTime,crossMidnight,price,capacity,tags,status\n"
        "CSV成功景点,西安,INDOOR,34.25,108.94,09:00,18:00,false,0,100,人文历史,DRAFT\n"
        "CSV第二个成功景点,西安,INDOOR,34.25,108.94,09:00,18:00,false,0,100,人文历史,DRAFT\n"
        "CSV失败景点,西安,INDOOR,34.25,108.94,09:00,18:00,false,0,0,人文历史,DRAFT\n"
    )
    resp = client.post(
        "/api/admin/pois/import",
        files={"file": ("pois.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["total"] == 3
    assert data["success"] == 2
    assert data["failed"] == 1
    assert data["failures"][0]["row"] == 4

    imported = client.get(
        "/api/admin/pois", params={"city": "西安", "keyword": "CSV", "size": 100}
    ).json()["data"]["items"]
    assert len({row["id"] for row in imported}) == 2

    audit = client.get("/api/admin/pois/audit", params={"limit": 20}).json()["data"]
    assert audit
    assert audit[0]["action"] == "CREATE"
    assert {row["after"]["name"] for row in audit[:2]} == {
        "CSV成功景点",
        "CSV第二个成功景点",
    }


def test_admin_poi_page_renders(client: TestClient) -> None:
    resp = client.get("/admin/poi")
    assert resp.status_code == 200
    assert "POI 维护" in resp.text
