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


@pytest.mark.asyncio
async def test_mcp_github_dependency_audit_tool(monkeypatch):
    from app.mcp.server import github_dependency_audit

    async def mock_manifests(owner, repo):
        return {"requirements.txt": "fastapi==0.115.0\npydantic>=2.0"}

    monkeypatch.setattr(github_service, "get_dependency_manifests", mock_manifests)
    res = await github_dependency_audit("owner", "repo")
    assert res["total_dependencies"] == 2
    assert res["pinned_count"] == 1
    assert res["unpinned_count"] == 1


@pytest.mark.asyncio
async def test_mcp_compare_repositories_tool(monkeypatch):
    from app.domain.github import RepoActivity, RepoOverview
    from app.mcp.server import compare_repositories

    async def mock_overview(owner, repo):
        return RepoOverview(owner=owner, name=repo, full_name=f"{owner}/{repo}", stars=100, url="https://github.com")

    async def mock_activity(owner, repo):
        return RepoActivity(recent_commits_count=5)

    async def mock_stack(owner, repo):
        return []

    monkeypatch.setattr(github_service, "get_repo_overview", mock_overview)
    monkeypatch.setattr(github_service, "get_repo_activity", mock_activity)
    monkeypatch.setattr(github_service, "get_tech_stack", mock_stack)

    res = await compare_repositories("ownerA/repo1", "ownerB/repo2")
    assert res["repo_a"] == "ownerA/repo1"
    assert res["repo_b"] == "ownerB/repo2"
    assert res["winner"] in {"repo_a", "repo_b", "tie"}
    # Mismos datos en ambos lados: misma puntuacion y empate tecnico.
    assert res["score_a"] == res["score_b"]
    assert 0.0 <= res["score_a"] <= 100.0
    assert res["grade_a"] == res["grade_b"]
    assert res["winner"] == "tie"
    assert "ownerA/repo1" in res["summary"] and "ownerB/repo2" in res["summary"]


@pytest.mark.asyncio
async def test_mcp_github_dependency_audit_tool_propagates_not_found(monkeypatch):
    from app.mcp.server import github_dependency_audit

    async def mock_manifests(owner, repo):
        raise GitHubResourceNotFoundException("Recurso no encontrado en GitHub: /repos/ghost/missing")

    monkeypatch.setattr(github_service, "get_dependency_manifests", mock_manifests)
    res = await github_dependency_audit("ghost", "missing")
    assert res.isError is True
    data = json.loads(res.content[0].text)
    assert data["error_type"] == "GitHubResourceNotFoundException"
    assert data["status_code"] == 404


@pytest.mark.asyncio
async def test_repo_health_audit_and_compare_repositories_share_the_same_score(monkeypatch):
    from app.domain.github import RepoActivity, RepoOverview
    from app.mcp.server import _execute_repo_health_audit, compare_repositories

    async def mock_overview(owner, repo):
        # GitHub cuenta los PR abiertos dentro de open_issues_count: 140 = 105 issues + 35 PRs.
        return RepoOverview(
            owner=owner, name=repo, full_name=f"{owner}/{repo}", stars=100, open_issues=140,
            description="demo", license="MIT", url="https://github.com",
        )

    async def mock_activity(owner, repo):
        return RepoActivity(recent_commits_count=5, open_pull_requests_count=35)

    async def mock_stack(owner, repo):
        return []

    monkeypatch.setattr(github_service, "get_repo_overview", mock_overview)
    monkeypatch.setattr(github_service, "get_repo_activity", mock_activity)
    monkeypatch.setattr(github_service, "get_tech_stack", mock_stack)

    audit = await _execute_repo_health_audit("owner", "repo")
    comparison = await compare_repositories("owner/repo", "owner/repo")

    assert audit["health_score"] == comparison["score_a"] == comparison["score_b"]
    # Los PR se descuentan una sola vez: 105 issues puros (> 100) disparan el riesgo; con la
    # resta duplicada quedaban 70 y el riesgo no aparecia.
    assert audit["open_issues"] == 105
    assert "HIGH_ISSUE_COUNT" in {r["code"] for r in audit["risks"]}
    assert "105 issues abiertos" in audit["summary"]


@pytest.mark.asyncio
@pytest.mark.parametrize("owner,repo", [("..", ".."), ("octocat", ".."), ("bad owner", "x")])
async def test_repo_overview_resource_validates_identifiers(monkeypatch, owner, repo):
    from app.mcp.server import repo_overview_resource

    async def must_not_call(*_args, **_kwargs):
        raise AssertionError("no debe llegar a la API de GitHub")

    monkeypatch.setattr(github_service, "get_repo_overview", must_not_call)
    with pytest.raises(ValueError):
        await repo_overview_resource(owner, repo)


@pytest.mark.asyncio
async def test_mcp_convert_document_runs_off_the_event_loop(tmp_path, monkeypatch):
    # El subproceso MCP stdio lo comparten todas las peticiones de la API: una
    # conversion en el bucle de eventos las paraba a todas mientras durase.
    import asyncio
    import time

    from app.services.document_service import DocumentService

    def slow_convert(self, text, target_format="html", title="t"):
        time.sleep(0.5)
        return {"id": "x", "filename": "x.html", "format": "html", "path": str(tmp_path / "x.html"), "size_bytes": 1}

    monkeypatch.setenv("APP_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(DocumentService, "convert", slow_convert)
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    task = asyncio.create_task(ticker())
    try:
        res = await convert_document(text="# x", target_format="html", title="t")
    finally:
        task.cancel()
    assert res["filename"] == "x.html"
    assert ticks >= 10


@pytest.mark.asyncio
async def test_mcp_tool_unexpected_error_is_generic(tmp_path, monkeypatch):
    from app.services.document_service import DocumentService

    def broken_convert(self, text, target_format="html", title="t"):
        raise PermissionError("[Errno 13] Permission denied: '/app/data/outputs/secreto.pdf'")

    monkeypatch.setenv("APP_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(DocumentService, "convert", broken_convert)
    res = await convert_document(text="# x", target_format="pdf", title="t")
    assert res.isError is True
    data = json.loads(res.content[0].text)
    assert data["status_code"] == 500 and data["error_type"] == "InternalError"
    assert "/app/data" not in res.content[0].text


@pytest.mark.asyncio
async def test_typed_errors_reach_the_client_through_fastmcp(tmp_path, monkeypatch):
    # Los tests de arriba llaman a la funcion; el cliente pasa por FastMCP. Con esquema
    # de salida (el que FastMCP deduce de `-> dict[...]`), FastMCP validaba contra el
    # el CallToolResult de error, que no lleva structuredContent, y lo sustituia por
    # "1 validation error for DictModel": la API respondia 502 en vez del 400, 404,
    # 422, 429 o 503 de la excepcion.
    from app.mcp.server import mcp
    from app.services.document_service import DocumentService

    monkeypatch.setenv("APP_OUTPUT_DIR", str(tmp_path))

    res = await mcp.call_tool("convert_document", {"text": "x", "target_format": "exe"})
    assert res.isError is True
    data = json.loads(res.content[0].text)
    assert data["error_type"] == "DocumentProcessingException" and data["status_code"] == 400

    async def not_found(*_args, **_kwargs):
        raise GitHubResourceNotFoundException("Recurso no encontrado en GitHub: /users/ghost/repos")

    monkeypatch.setattr(github_service, "get_user_repos", not_found)  # tool que devuelve una lista
    res = await mcp.call_tool("github_user_repos", {"username": "ghost"})
    assert res.isError is True
    assert json.loads(res.content[0].text)["status_code"] == 404

    def broken_convert(self, text, target_format="html", title="t"):
        raise PermissionError("[Errno 13] Permission denied: '/app/data/outputs/secreto.pdf'")

    monkeypatch.setattr(DocumentService, "convert", broken_convert)
    res = await mcp.call_tool("convert_document", {"text": "# x", "target_format": "pdf"})
    assert res.isError is True
    data = json.loads(res.content[0].text)
    assert data["error_type"] == "InternalError" and data["status_code"] == 500
    assert "/app/data" not in res.content[0].text


@pytest.mark.asyncio
async def test_no_tool_declares_an_output_schema():
    # Guarda del test anterior para las tools que se anadan: sin structured_output=False
    # sus errores tipados no cruzan FastMCP.
    from app.mcp.server import mcp

    tools = await mcp.list_tools()
    assert tools and [tool.name for tool in tools if tool.outputSchema is not None] == []


@pytest.mark.asyncio
async def test_convert_document_tool_rejects_an_amplified_html_with_400(tmp_path, monkeypatch):
    # Por el camino real (FastMCP): unos KB de abreviaturas ya no llegan a ser MB de HTML en el servidor MCP.
    from app.mcp.server import mcp

    monkeypatch.setenv("APP_OUTPUT_DIR", str(tmp_path))
    text = "*[q]: " + "T" * 3_000 + "\n\n" + "q " * 1_000
    for target_format in ("html", "pdf"):
        res = await mcp.call_tool("convert_document", {"text": text, "target_format": target_format})
        assert res.isError is True
        data = json.loads(res.content[0].text)
        assert data["error_type"] == "DocumentProcessingException" and data["status_code"] == 400
        assert "HTML generado supera el maximo" in data["message"]
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_convert_document_tool_answers_422_when_the_docx_takes_too_long(tmp_path, monkeypatch):
    # Por el camino real (FastMCP): 47 KB de vinetas ocupaban 7 s el servidor MCP generando el DOCX.
    from app.config import settings
    from app.mcp.server import mcp

    monkeypatch.setenv("APP_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setitem(settings.__dict__, "DOCUMENT_TIMEOUT_SECONDS", 0.5)
    res = await mcp.call_tool("convert_document", {"text": "- a\n" * 12_000, "target_format": "docx"})
    assert res.isError is True
    data = json.loads(res.content[0].text)
    assert data["error_type"] == "DocumentProcessingException" and data["status_code"] == 422
    assert "supero el limite de 0.5 s" in data["message"]
    assert not list(tmp_path.iterdir())
