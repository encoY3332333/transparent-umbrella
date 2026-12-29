"""首页与静态资源的冒烟测试。

重点验证「断网可用」：页面里不得出现任何 http(s) 的 CDN 链接。
"""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_index_renders_html(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    body = response.text
    assert "SmartTrip" in body
    # 首页是产品首页，不是 Issue #1 的工程骨架页；主入口是「地图选点」
    assert "在地图上挑景点" in body
    assert "工程骨架" not in body


def test_index_references_local_assets_only(client: TestClient) -> None:
    body = client.get("/").text

    assert "/static/css/app.css" in body
    assert "/static/vendor/htmx.min.js" in body
    assert "/static/vendor/alpine.min.js" in body
    assert "https://unpkg.com" not in body
    assert "cdn.jsdelivr.net" not in body


def test_static_css_served(client: TestClient) -> None:
    response = client.get("/static/css/app.css")

    assert response.status_code == 200
    assert "--brand" in response.text


def test_static_vendor_bundles_served(client: TestClient) -> None:
    for path in ("/static/vendor/htmx.min.js", "/static/vendor/alpine.min.js"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert len(response.content) > 10_000, path


def test_unknown_path_returns_unified_error_body(client: TestClient) -> None:
    response = client.get("/no-such-page")

    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "NOT_FOUND"
    assert body["message"]
    assert body["traceId"]


def test_explore_page_renders_city_pois(client: TestClient) -> None:
    response = client.get("/explore")

    assert response.status_code == 200
    body = response.text
    assert "地图选点" in body
    # 首屏把整座城的景点以 JSON 内嵌，断网也能浏览与生成
    assert 'id="poi-data"' in body
    assert "兵马俑" in body
    assert "陕西历史博物馆" in body
    # Leaflet 走本地 vendor，不允许 CDN
    assert "/static/vendor/leaflet/leaflet.js" in body
    assert "unpkg.com" not in body


def test_explore_page_falls_back_to_supported_city(client: TestClient) -> None:
    response = client.get("/explore", params={"city": "拉萨"})

    assert response.status_code == 200
    assert 'value="西安" selected' in response.text


def test_explore_page_offers_add_own_poi(client: TestClient) -> None:
    """景点不够用时的出口：用户自己能在地图上加一个。"""
    body = client.get("/explore").text

    assert 'id="add-poi"' in body
    assert 'id="add-dialog"' in body
    assert 'id="add-hint"' in body
    assert "添加景点" in body


def test_index_reports_poi_scale_per_city(client: TestClient) -> None:
    """首页别再写死「每城 20 条」，也别承诺一个不存在的数字。"""
    body = client.get("/").text

    assert "每城 20 条" not in body
    assert "也可以自己在地图上添加" in body or "自己在地图上添加" in body


def test_explore_and_detail_share_one_basemap(client: TestClient) -> None:
    """两张地图必须用同一份底图逻辑，否则同一份数据在两页长得不一样。"""
    assert "/static/js/base-map.js" in client.get("/explore").text

    # 详情页有坐标时才会渲染地图容器，这里只查脚本引用（app.css 与 leaflet 也在同一页）
    body = client.get("/itineraries/1").text
    if 'id="itinerary-map"' in body:
        assert "/static/js/base-map.js" in body


def test_detail_page_loads_basemap_script(client: TestClient) -> None:
    """模板层的硬约束：详情页的脚本顺序是 leaflet → base-map → itinerary-map。"""
    with open("app/templates/itinerary/detail.html", encoding="utf-8") as handle:
        html = handle.read()
    assert html.index("base-map.js") < html.index("itinerary-map.js")
