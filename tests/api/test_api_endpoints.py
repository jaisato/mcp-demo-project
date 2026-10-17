import pytest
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


def test_legacy_chat_preserves_tool_result_and_download_url(monkeypatch):
    async def mock_call_tool(name, args):
        if name == "convert_document":
            return {
                "id": "legacy-doc-1",
                "filename": "legacy-report.pdf",
                "format": "pdf",
                "path": "/tmp/legacy-report.pdf",
                "size_bytes": 1024,
            }
        raise ValueError(f"Unexpected tool: {name}")

    monkeypatch.setattr("app.services.agent_engine.call_tool", mock_call_tool)
    client = TestClient(app)
    resp = client.post(
        "/chat",
        json={"message": "convierte a pdf texto: Contenido de prueba"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["intent"] == "convert_document"
    assert "tool_result" in data
    assert isinstance(data["tool_result"], dict)
    assert data["tool_result"]["filename"] == "legacy-report.pdf"
    assert data["download_url"] == "/files/legacy-report.pdf"


def test_legacy_download_independent_of_db(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.OUTPUT_DIR", tmp_path)
    test_file = tmp_path / "sample.pdf"
    test_file.write_bytes(b"%PDF-1.4 sample content")

    from app.db.database import get_optional_db

    async def _failing_optional_db():
        # Simulate Postgres outage yielding None
        yield None

    app.dependency_overrides[get_optional_db] = _failing_optional_db
    try:
        client = TestClient(app)
        resp = client.get("/files/sample.pdf")
        assert resp.status_code == 200
        assert resp.content == b"%PDF-1.4 sample content"
    finally:
        app.dependency_overrides.pop(get_optional_db, None)


@pytest.mark.asyncio
async def test_get_optional_db_propagates_downstream_exception():
    from app.db.database import get_optional_db

    gen = get_optional_db()
    session = await gen.__anext__()
    assert session is not None
    # Downstream raises an exception
    with pytest.raises(RuntimeError, match="downstream error"):
        await gen.athrow(RuntimeError("downstream error"))


def test_legacy_download_returns_404_without_generator_error(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.OUTPUT_DIR", tmp_path)
    client = TestClient(app)
    resp = client.get("/files/definitely-missing-file.txt")
    assert resp.status_code == 404
    assert "Fichero no encontrado" in resp.json()["detail"]


