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
