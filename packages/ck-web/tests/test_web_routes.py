"""Web route smoke tests."""
from fastapi.testclient import TestClient

from ck_web.app import app


def test_health_endpoint():
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_list_lanes():
    client = TestClient(app)
    resp = client.get("/api/research/lanes")
    assert resp.status_code == 200
    lanes = resp.json()["lanes"]
    assert "trend" in lanes
    assert "small_cap" in lanes


def test_research_page_loads():
    client = TestClient(app)
    resp = client.get("/research")
    assert resp.status_code == 200
    assert 'id="combo-table"' in resp.text or "combo-table" in resp.text
    assert "研究" in resp.text
    assert 'id="compare-drawer"' in resp.text
    assert 'id="compare-chart"' in resp.text
    assert "echarts@5.5.0" in resp.text
    assert 'id="llm-advise"' in resp.text or 'id="btn-llm-analyze"' in resp.text


def test_compare_page_loads():
    client = TestClient(app)
    resp = client.get("/compare")
    assert resp.status_code == 200
    assert "Run Compare" in resp.text


def test_sim_page_has_disclaimer():
    client = TestClient(app)
    resp = client.get("/sim")
    assert resp.status_code == 200
    assert "Tencent intraday quotes" in resp.text


def test_trade_page_loads():
    client = TestClient(app)
    resp = client.get("/trade")
    assert resp.status_code == 200
    assert "交易仪表盘" in resp.text
    assert "自选监控" in resp.text
    assert "Top 800" in resp.text or "策略" in resp.text
    assert "watchlists_version" not in resp.text
