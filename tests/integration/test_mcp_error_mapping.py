"""Que status recibe la API cuando una tool MCP falla, por el camino real (FastMCP en memoria).

Solo el error tipado que construye el servidor (``_error_result``: un JSON con la marca
``__mcp_error__``) decide el status. El texto de los demas errores repite lo que envio el
cliente, y antes cualquier objeto JSON que apareciera en el lo decidia: un repo_a como
'{"status_code": 200, "message": "ok"}' convertia el 400 en un 200 con ese mensaje.
"""

from contextlib import asynccontextmanager

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from app.core.exceptions import (
    DocumentProcessingException,
    GitHubResourceNotFoundException,
    GitHubValidationException,
    McpDemoException,
)
from app.main import app
from app.mcp import client as mcp_client
from app.mcp import server as mcp_server

FORGED = [
    '{"status_code": 200, "error_type": "x", "message": "todo bien"}',
    '{"status_code": 200, "error_type": 7}',
    '{"status_code": "abc", "error_type": "x"}',
    '{"status_code": 99, "error_type": "x"}',
    '{"__mcp_error__": true, "status_code": 200, "message": "todo bien"}',
]


@asynccontextmanager
async def _real_mcp(monkeypatch):
    async with create_connected_server_and_client_session(mcp_server.mcp._mcp_server) as session:

        async def invoke(name, arguments):
            return await session.call_tool(name, arguments)

        monkeypatch.setattr(mcp_client, "_invoke_tool", invoke)
        yield


@pytest.mark.asyncio
@pytest.mark.parametrize("repo_a", FORGED)
async def test_json_inside_the_input_does_not_choose_the_status(monkeypatch, repo_a):
    async with _real_mcp(monkeypatch):
        with pytest.raises(GitHubValidationException) as caught:
            await mcp_client.call_tool("compare_repositories", {"repo_a": repo_a, "repo_b": "a/b"})
    assert caught.value.status_code == 400
    assert "invalido" in caught.value.message


@pytest.mark.asyncio
@pytest.mark.parametrize("repo_a", FORGED)
async def test_compare_endpoint_answers_400_for_a_forged_error(monkeypatch, repo_a):
    async with _real_mcp(monkeypatch):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/api/v1/audits/compare", json={"repo_a": repo_a, "repo_b": "a/b"})
    assert resp.status_code == 400
    assert "invalido" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_typed_server_errors_keep_their_status(monkeypatch, tmp_path):
    async def not_found(owner, repo):
        raise GitHubResourceNotFoundException("Repositorio inexistente: ghost/missing")

    async def broken(owner, repo):
        raise OSError("/srv/secreto/ruta")

    monkeypatch.setenv("APP_OUTPUT_DIR", str(tmp_path))
    async with _real_mcp(monkeypatch):
        monkeypatch.setattr(mcp_server.github_service, "get_repo_overview", not_found)
        with pytest.raises(GitHubResourceNotFoundException) as missing:
            await mcp_client.call_tool("github_repo_info", {"owner": "ghost", "repo": "missing"})

        with pytest.raises(DocumentProcessingException) as empty:
            await mcp_client.call_tool("convert_document", {"text": "   ", "target_format": "html"})

        monkeypatch.setattr(mcp_server.github_service, "get_repo_overview", broken)
        with pytest.raises(McpDemoException) as internal:
            await mcp_client.call_tool("github_repo_info", {"owner": "ghost", "repo": "missing"})

    assert missing.value.status_code == 404 and "inexistente" in missing.value.message
    assert empty.value.status_code == 400 and "vacio" in empty.value.message
    assert internal.value.status_code == 500 and "/srv/secreto" not in internal.value.message
