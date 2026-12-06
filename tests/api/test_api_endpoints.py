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


def test_cors_sin_origenes_configurados_no_abre_la_api_a_otras_webs():
    # La API no tiene autenticacion y llama a GitHub con el GITHUB_TOKEN del servidor:
    # con CORS abierto, cualquier web abierta en el navegador de quien la ejecuta podia
    # pasar el preflight de un POST JSON y leer la respuesta (repositorios privados
    # incluidos). Por defecto no se envia ninguna cabecera CORS.
    client = TestClient(app)
    resp = client.get("/health", headers={"Origin": "https://evil.example", "Cookie": "s=1"})
    assert resp.status_code == 200
    assert "access-control-allow-origin" not in resp.headers
    assert "access-control-allow-credentials" not in resp.headers

    preflight = client.options(
        "/api/v1/github/repo",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert "access-control-allow-origin" not in preflight.headers


def test_cors_solo_para_los_origenes_configurados_y_sin_credenciales():
    from fastapi import FastAPI

    from app.main import configure_cors

    test_app = FastAPI()

    @test_app.get("/ping")
    async def ping():
        return {"ok": True}

    configure_cors(test_app, ["https://panel.example"])
    client = TestClient(test_app)

    allowed = client.get("/ping", headers={"Origin": "https://panel.example", "Cookie": "s=1"})
    assert allowed.headers.get("access-control-allow-origin") == "https://panel.example"
    assert "access-control-allow-credentials" not in allowed.headers

    other = client.get("/ping", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in other.headers


@pytest.mark.parametrize("headers", [{}, {"Content-Type": "text/plain;charset=UTF-8"}])
def test_post_simple_de_otra_web_no_llega_a_la_tool(monkeypatch, headers):
    # CORS cerrado no basta: un fetch() de otra web con un Blob sin tipo (sin Content-Type) o con
    # text/plain es una peticion "simple" y el navegador la envia sin preflight. FastAPI anterior a la
    # 0.132 parseaba como JSON un cuerpo sin Content-Type, asi que esa web podia invocar cualquier tool
    # con el GITHUB_TOKEN del servidor aunque no leyera la respuesta (CSRF). Desde la 0.132
    # (strict_content_type, por defecto) es un 422 y la tool no se llega a llamar.
    calls = []

    async def fake_call_tool(name, args):
        calls.append(name)
        return {"ok": True}

    monkeypatch.setattr("app.api.v1.mcp.call_tool", fake_call_tool)
    client = TestClient(app)
    body = b'{"tool": "github_repo_info", "arguments": {"owner": "octocat", "repo": "privado"}}'

    resp = client.post("/api/v1/mcp/call", content=body, headers=headers)
    assert resp.status_code == 422
    assert calls == []

    same_body_as_json = client.post("/api/v1/mcp/call", content=body, headers={"Content-Type": "application/json"})
    assert same_body_as_json.status_code == 200
    assert calls == ["github_repo_info"]


def test_cors_allowed_origins_se_lee_separado_por_comas(monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", " https://a.example, https://b.example ,, ")
    assert Settings(_env_file=None).cors_allowed_origins == ["https://a.example", "https://b.example"]

    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "")
    assert Settings(_env_file=None).cors_allowed_origins == []


def test_mcp_server_legacy_es_el_mismo_modulo():
    from app import mcp_server
    from app.mcp import server

    assert mcp_server is server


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
async def test_get_optional_db_propagates_downstream_exception(monkeypatch):
    # The dependency is called directly, so the app's overrides do not apply:
    # it must be pointed at a database that exists wherever the suite runs
    # (CI has no Postgres), or it yields None and the test proves nothing.
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    import app.db.database as database

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    monkeypatch.setattr(database, "async_session_factory", async_sessionmaker(engine, expire_on_commit=False))
    monkeypatch.setattr(database, "_db_initialized", True)

    try:
        gen = database.get_optional_db()
        session = await gen.__anext__()
        assert session is not None
        # Downstream raises an exception
        with pytest.raises(RuntimeError, match="downstream error"):
            await gen.athrow(RuntimeError("downstream error"))
    finally:
        await engine.dispose()


def test_legacy_download_returns_404_without_generator_error(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.OUTPUT_DIR", tmp_path)
    client = TestClient(app)
    resp = client.get("/files/definitely-missing-file.txt")
    assert resp.status_code == 404
    assert "Fichero no encontrado" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_get_optional_db_yields_none_when_probe_fails(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    import app.db.database as db_module
    from app.db.database import get_optional_db

    monkeypatch.setattr(db_module, "_db_initialized", True)

    mock_session = AsyncMock()
    mock_session.execute.side_effect = RuntimeError("Postgres connection dropped")
    mock_session.__aenter__.return_value = mock_session
    mock_session.__aexit__.return_value = None

    mock_factory = MagicMock(return_value=mock_session)
    monkeypatch.setattr(db_module, "async_session_factory", mock_factory)

    gen = get_optional_db()
    session = await gen.__anext__()
    assert session is None


@pytest.mark.asyncio
async def test_agent_engine_falls_back_when_chat_repo_fails(monkeypatch):
    from unittest.mock import AsyncMock

    from app.services.agent_engine import AgentEngine

    mock_session = AsyncMock()
    engine = AgentEngine(db=mock_session)

    # Force chat_repo to fail on get_or_create_session
    engine.chat_repo.get_or_create_session = AsyncMock(side_effect=RuntimeError("DB query failed"))

    # Running help message should succeed and fall back gracefully
    resp = await engine.run("ayuda")
    assert resp.intent == "help"
    assert "Puedo ayudarte" in resp.answer
    assert engine.chat_repo is None
    # Ensure rollback was executed on the failing database session
    mock_session.rollback.assert_awaited()


def test_mcp_call_bounds_metric_label_for_unknown_tool(monkeypatch):
    from app.core.observability import TOOL_LATENCY
    from app.mcp_client import McpToolError

    async def mock_call_unknown(name, args):
        raise McpToolError("Tool desconocida")

    monkeypatch.setattr("app.api.v1.mcp.call_tool", mock_call_unknown)

    client = TestClient(app)
    resp = client.post("/api/v1/mcp/call", json={"tool": "unregistered_random_tool_12345", "arguments": {}})
    assert resp.status_code == 502

    # Check that mcp_call_unknown is recorded, but NOT mcp_call_unregistered_random_tool_12345
    metric_samples = [s.labels.get("operation") for s in TOOL_LATENCY.collect()[0].samples]
    assert "mcp_call_unknown" in metric_samples
    assert "mcp_call_unregistered_random_tool_12345" not in metric_samples






@pytest.mark.asyncio
async def test_registered_mcp_tools_match_the_server():
    # github_dependency_audit y compare_repositories faltaban: sus llamadas por
    # /api/v1/mcp/call se median como "mcp_call_unknown".
    from app.api.v1.mcp import REGISTERED_MCP_TOOLS
    from app.mcp.server import mcp

    assert {tool.name for tool in await mcp.list_tools()} == REGISTERED_MCP_TOOLS
