import json

import pytest

from app.core.exceptions import GitHubResourceNotFoundException
from app.mcp.server import convert_document, generate_audit_report, github_repo_info, github_service


@pytest.mark.asyncio
async def test_mcp_convert_document_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_OUTPUT_DIR", str(tmp_path))
    res = await convert_document(text="# Test MCP\n\nContenido", target_format="html", title="Test MCP")
    assert res["format"] == "html"
    assert (tmp_path / res["filename"]).exists()


@pytest.mark.asyncio
async def test_mcp_server_structured_error_on_github_failure(monkeypatch):
    async def mock_fail(owner, repo):
        raise GitHubResourceNotFoundException("Repositorio inexistente: foo/bar")

    monkeypatch.setattr(github_service, "get_repo_overview", mock_fail)
    res = await github_repo_info("foo", "bar")
    assert res.isError is True
    assert len(res.content) == 1
    data = json.loads(res.content[0].text)
    assert data["__mcp_error__"] is True
    assert data["error_type"] == "GitHubResourceNotFoundException"
    assert data["status_code"] == 404
    assert "inexistente" in data["message"]


@pytest.mark.asyncio
async def test_generate_audit_report_propagates_nested_error_without_type_error(monkeypatch):
    async def mock_fail(owner, repo):
        raise GitHubResourceNotFoundException("Repositorio inexistente para reporte: missing/repo")

    monkeypatch.setattr(github_service, "get_repo_overview", mock_fail)
    res = await generate_audit_report("missing", "repo")
    # Must return CallToolResult with structured error, NOT raise a TypeError
    assert res.isError is True
    assert len(res.content) == 1
    data = json.loads(res.content[0].text)
    assert data["__mcp_error__"] is True
    assert data["error_type"] == "GitHubResourceNotFoundException"
    assert data["status_code"] == 404
    assert "missing/repo" in data["message"]
