"""UC-02 出行条件的接口与页面测试。"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

VALID_PAYLOAD = {
    "originCity": "杭州",
    "destCity": "西安",
    "startDate": "2026-12-01",
    "endDate": "2026-12-04",
    "budget": 6000,
    "partySize": 2,
    "partyType": "COUPLE",
    "preferenceTags": ["人文历史", "美食"],
    "mustVisit": [205],
    "avoidPOI": [310],
}


def _post_valid(client: TestClient) -> dict:
    response = client.post("/api/conditions/validate", json=VALID_PAYLOAD)
    assert response.status_code == 200, response.text
    return response.json()


def test_validate_accepts_valid_condition(client: TestClient) -> None:
    body = _post_valid(client)

    assert body["code"] == "OK"
    assert body["data"]["valid"] is True
    assert body["data"]["days"] == 4
    assert body["data"]["resolved"]["origin"]["city"] == "杭州"
    assert body["data"]["resolved"]["dest"]["city"] == "西安"
    assert body["data"]["budgetBreakdownHint"]["perDay"] == 1500.0
    assert body["data"]["budgetBreakdownHint"]["perPersonPerDay"] == 750.0


def test_validate_rejects_reversed_dates(client: TestClient) -> None:
    payload = {**VALID_PAYLOAD, "startDate": "2026-12-04", "endDate": "2026-12-01"}
    response = client.post("/api/conditions/validate", json=payload)

    assert response.status_code == 400
    assert response.json()["code"] == "CONDITION_INVALID_DATE_RANGE"


def test_validate_rejects_duration_over_15_days(client: TestClient) -> None:
    payload = {**VALID_PAYLOAD, "endDate": "2026-12-16"}
    response = client.post("/api/conditions/validate", json=payload)

    assert response.status_code == 400
    assert response.json()["code"] == "CONDITION_DURATION_OUT_OF_RANGE"


def test_validate_rejects_budget_below_500(client: TestClient) -> None:
    payload = {**VALID_PAYLOAD, "budget": 100}
    response = client.post("/api/conditions/validate", json=payload)

    assert response.status_code == 400
    assert response.json()["code"] == "CONDITION_BUDGET_OUT_OF_RANGE"


def test_validate_rejects_more_than_six_tags(client: TestClient) -> None:
    payload = {**VALID_PAYLOAD, "preferenceTags": ["a", "b", "c", "d", "e", "f", "g"]}
    response = client.post("/api/conditions/validate", json=payload)

    assert response.status_code == 400
    assert response.json()["code"] == "CONDITION_TOO_MANY_TAGS"


def test_validate_rejects_must_visit_overlap(client: TestClient) -> None:
    payload = {**VALID_PAYLOAD, "mustVisit": [205], "avoidPOI": [205]}
    response = client.post("/api/conditions/validate", json=payload)

    assert response.status_code == 400
    assert response.json()["code"] == "CONDITION_MUST_VISIT_CONFLICT"


def test_validate_rejects_unknown_city(client: TestClient) -> None:
    payload = {**VALID_PAYLOAD, "destCity": "火星"}
    response = client.post("/api/conditions/validate", json=payload)

    assert response.status_code == 400
    assert response.json()["code"] == "CONDITION_CITY_UNRESOLVED"


def test_condition_page_renders_form(client: TestClient) -> None:
    response = client.get("/conditions/new")

    assert response.status_code == 200
    assert "出行条件" in response.text
    assert 'name="originCity"' in response.text
    assert "校验条件" in response.text


def test_condition_page_shows_validation_result(client: TestClient) -> None:
    data = {
        "originCity": "杭州",
        "destCity": "西安",
        "startDate": "2026-12-01",
        "endDate": "2026-12-04",
        "budget": "6000",
        "partySize": "2",
        "partyType": "COUPLE",
        "mustVisit": "205",
        "avoidPOI": "310",
        "preferenceTags": ["人文历史", "美食"],
    }
    response = client.post("/conditions/validate", data=data)

    assert response.status_code == 200
    assert "条件可用：4 天行程" in response.text
    assert "杭州" in response.text
    assert "西安" in response.text


def test_condition_page_rejects_non_numeric_budget_with_chinese_message(
    client: TestClient,
) -> None:
    data = {
        "originCity": "杭州",
        "destCity": "西安",
        "startDate": "2026-12-01",
        "endDate": "2026-12-04",
        "budget": "abc",
        "partySize": "2",
        "partyType": "COUPLE",
    }
    response = client.post("/conditions/validate", data=data)

    assert response.status_code == 200
    assert "预算 必须填写数字" in response.text
    assert "could not convert string to float" not in response.text


def test_validate_accepts_city_with_internal_whitespace(client: TestClient) -> None:
    payload = {**VALID_PAYLOAD, "originCity": "西安 市", "destCity": "西安 市"}
    response = client.post("/api/conditions/validate", json=payload)

    assert response.status_code == 200
    assert response.json()["data"]["resolved"]["origin"]["city"] == "西安"


def test_condition_page_shows_error_for_bad_date(client: TestClient) -> None:
    data = {
        "originCity": "杭州",
        "destCity": "西安",
        "startDate": "2026-12-04",
        "endDate": "2026-12-01",
        "budget": "6000",
        "partySize": "2",
        "partyType": "COUPLE",
    }
    response = client.post("/conditions/validate", data=data)

    assert response.status_code == 200
    assert "条件没有通过校验" in response.text
    assert "结束日期不能早于开始日期" in response.text


def test_form_accepts_poi_name_in_must_and_avoid(client: TestClient) -> None:
    """必去/必避填景点名称（不是编号）不能报「必须是逗号分隔的数字」。

    用户记不住 id，只输「西安钟楼」是常态；表单要把名称原样交给校验层。
    """
    from datetime import date, timedelta

    start = date.today() + timedelta(days=7)
    response = client.post(
        "/conditions/validate",
        data={
            "originCity": "杭州",
            "destCity": "西安",
            "startDate": start.isoformat(),
            "endDate": (start + timedelta(days=3)).isoformat(),
            "budget": "6000",
            "partySize": "2",
            "partyType": "COUPLE",
            "preferenceTags": ["人文历史"],
            "mustVisit": "兵马俑、大雁塔",
            "avoidPOI": "西安钟楼",
        },
    )
    assert response.status_code == 200
    body = response.text
    assert "必须是逗号分隔的数字" not in body
    assert "西安钟楼" in body
    # 只断言「没有中文报错」不够：schema 曾经是 list[int]，名称会在 Pydantic 层
    # 报 `mustVisit.0: Input should be a valid integer`，页面照样回填了「西安钟楼」，
    # 旧断言因此误通过。这里必须同时确认「真的校验通过」。
    assert "valid integer" not in body
    assert "条件可用" in body


def test_condition_form_prefills_from_map_picks(client: TestClient) -> None:
    """地图选点页带过来的城市与勾选景点要真的「看得见」。

    只把 id 塞进输入框（`value="101,102,103"`）用户根本不知道带回来了什么，
    所以这里断言：城市被预填、表单上方有话说明带入了几个景点、默认的 205 被清掉。
    """
    response = client.get("/conditions/new?dest=北京&must=101,102,103")
    assert response.status_code == 200
    body = response.text
    assert 'value="北京"' in body
    assert "已从地图选点带入" in body
    assert 'value="205"' not in body
    # 带入的景点要出现在「必去景点」输入框里（id 已被换成名称，至少不是空）
    assert 'name="mustVisit" value=""' not in body


def test_validate_accepts_poi_names_in_json(client: TestClient) -> None:
    """JSON 校验接口也要接受景点名，与页面表单同一套契约。"""
    payload = dict(VALID_PAYLOAD)
    payload["mustVisit"] = ["陕西历史博物馆", "碑林博物馆"]
    payload["avoidPOI"] = ["西安钟楼"]
    response = client.post("/api/conditions/validate", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["code"] == "OK"


def test_condition_conflict_message_works_with_names(client: TestClient) -> None:
    """必去与必避填同一个景点名时要报冲突，而不是因为排序报 TypeError。"""
    payload = dict(VALID_PAYLOAD)
    payload["mustVisit"] = ["西安钟楼"]
    payload["avoidPOI"] = ["西安钟楼"]
    response = client.post("/api/conditions/validate", json=payload)
    body = response.json()
    assert body["code"] != "OK"
    assert "重复" in str(body)


def test_condition_page_carries_form_to_generate_page(client: TestClient) -> None:
    """条件页的「去生成行程」必须把整张表单带过去（formaction + GET）。"""
    body = client.get("/conditions/new").text
    assert 'formaction="/itineraries/new"' in body
    assert 'formmethod="get"' in body or "formmethod='get'" in body
    # 旧实现是裸链接，点过去就是一张默认西安的空表
    assert '<a class="btn btn-ghost" href="/itineraries/new">去生成行程</a>' not in body


def test_itinerary_new_prefills_from_condition_query(client: TestClient) -> None:
    """从条件页带 query 进生成页：城市/日期/预算/人数/偏好/必去都要预填并提示。"""
    response = client.get(
        "/itineraries/new",
        params={
            "originCity": "杭州",
            "destCity": "南昌",
            "startDate": "2027-01-07",
            "endDate": "2027-01-10",
            "budget": "5000",
            "partySize": "3",
            "pace": "LIGHT",
            "preferenceTags": ["人文历史"],
            "mustVisit": "滕王阁、八一广场",
            "avoidPOI": "秋水广场",
        },
    )
    assert response.status_code == 200
    body = response.text
    assert "已从「规划条件」带入" in body
    assert 'name="destCity" value="南昌"' in body
    assert 'name="mustVisit" value="滕王阁、八一广场"' in body
    assert 'name="avoidPOI" value="秋水广场"' in body
    assert 'name="budget" value="5000"' in body
    assert 'name="partySize" value="3"' in body
    assert 'value="2027-01-07"' in body and 'value="2027-01-10"' in body
    # 强度档跟着条件页走
    assert '<option value="LIGHT" selected>' in body
    # 偏好标签只勾带过来的那个（未带的要取消默认勾选）
    assert re.search(r'name="preferenceTags" value="人文历史"\s*checked', body) is not None
    assert re.search(r'name="preferenceTags" value="美食"\s*checked', body) is None


def test_itinerary_new_defaults_without_query(client: TestClient) -> None:
    """直接点导航栏进来时不该出现「已带入」提示，也不该把默认值改掉。"""
    body = client.get("/itineraries/new").text
    assert "已从「规划条件」带入" not in body
    assert 'name="destCity" value="西安"' in body
