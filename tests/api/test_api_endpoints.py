from fastapi.testclient import TestClient

from app.main import app
from app.mcp.client import McpToolError


def test_health_endpoint():
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "RepoLens" in data["app"]


def test_error_tool_is_502(monkeypatch):
    async def mock_fail(name, args):
        raise McpToolError("Fallo simulado en tool MCP")

    monkeypatch.setattr("app.main.call_tool", mock_fail)
    client = TestClient(app)
    resp = client.post("/convert", json={"text": "demo", "target_format": "pdf"})
    assert resp.status_code == 502
    assert "Fallo simulado" in resp.json()["detail"]


def test_path_traversal_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr("app.config.settings.APP_OUTPUT_DIR", tmp_path)
    client = TestClient(app)
    resp = client.get("/files/..%2Fsecret.txt")
    assert resp.status_code == 404
    resp2 = client.get("/files/..")
    assert resp2.status_code == 404
