"""演示导航与登录页测试（#11 之后的演示便利改动）。"""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_home_nav_has_generate_mytrips_and_login(client: TestClient) -> None:
    body = client.get("/").text

    assert 'href="/itineraries/new"' in body
    assert 'href="/itineraries"' in body
    assert 'href="/login"' in body
    assert "第六组" in body


def test_conditions_page_links_to_generation(client: TestClient) -> None:
    body = client.get("/conditions/new").text

    assert "去生成行程" in body
    assert 'href="/itineraries/new"' in body


def test_login_page_renders_demo_login_in_non_prod(client: TestClient) -> None:
    body = client.get("/login").text

    assert "手机号登录" in body
    assert "13800138000" in body
    assert "演示一键登录" in body
    assert 'href="/itineraries/new"' in body


def test_generation_form_accepts_default_budget(client: TestClient) -> None:
    body = client.get("/itineraries/new").text

    assert 'name="budget" value="6000" min="500" step="1"' in body
