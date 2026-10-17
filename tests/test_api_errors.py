"""Un fallo de la tool MCP es un 502 con su mensaje, no un 500 opaco."""

from fastapi.testclient import TestClient

from app import main
from app.mcp_client import McpToolError


def test_error_de_tool_es_502(monkeypatch):
    async def boom(name, args):
        raise McpToolError("El texto de entrada está vacío.")

    monkeypatch.setattr(main, "call_tool", boom)
    r = TestClient(main.app).post("/convert", json={"text": " ", "target_format": "pdf"})
    assert r.status_code == 502
    assert "vacío" in r.json()["detail"]


def test_download_no_sale_del_directorio(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "OUTPUT_DIR", tmp_path / "out")
    (tmp_path / "out").mkdir()
    (tmp_path / "secret.txt").write_text("x")
    c = TestClient(main.app)
    assert c.get("/files/..%2Fsecret.txt").status_code == 404
    assert c.get("/files/..").status_code == 404


def test_github_404_preserved_across_mcp(monkeypatch):
    from app.core.exceptions import GitHubResourceNotFoundException

    async def mock_not_found(name, args):
        raise GitHubResourceNotFoundException("Repositorio inexistente en GitHub")

    monkeypatch.setattr("app.api.v1.github.call_tool", mock_not_found)
    c = TestClient(main.app)
    resp = c.get("/api/v1/github/repo/octocat/no-repo/activity")
    assert resp.status_code == 404
    assert "inexistente" in resp.json()["detail"]


def test_github_429_rate_limit_preserved_across_mcp(monkeypatch):
    from app.core.exceptions import GitHubRateLimitException

    async def mock_rate_limit(name, args):
        raise GitHubRateLimitException("GitHub rate limit superado")

    monkeypatch.setattr("app.api.v1.github.call_tool", mock_rate_limit)
    c = TestClient(main.app)
    resp = c.get("/api/v1/github/repo/octocat/any-repo/activity")
    assert resp.status_code == 429
    assert "rate limit" in resp.json()["detail"].lower()


def test_github_invalid_identifier_returns_400_not_502():
    c = TestClient(main.app)
    resp = c.post("/api/v1/github/repo", json={"owner": "-bad", "repo": "hello"})
    assert resp.status_code == 400
    assert "no valido" in resp.json()["detail"].lower()

    resp2 = c.get("/api/v1/github/repo/-bad/hello/activity")
    assert resp2.status_code == 400
    assert "no valido" in resp2.json()["detail"].lower()

    resp3 = c.get("/api/v1/github/user/-bad/repos")
    assert resp3.status_code == 400
    assert "no valido" in resp3.json()["detail"].lower()

    resp4 = c.post("/github/repo", json={"owner": "-bad", "repo": "hello"})
    assert resp4.status_code == 400
    assert "no valido" in resp4.json()["detail"].lower()

