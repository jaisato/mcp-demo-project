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
    assert "winner" in res


@pytest.mark.asyncio
@pytest.mark.parametrize("owner,repo", [("..", ".."), ("octocat", ".."), ("bad owner", "x")])
async def test_repo_overview_resource_validates_identifiers(monkeypatch, owner, repo):
    from app.mcp.server import repo_overview_resource

    async def must_not_call(*_args, **_kwargs):
        raise AssertionError("no debe llegar a la API de GitHub")

    monkeypatch.setattr(github_service, "get_repo_overview", must_not_call)
    with pytest.raises(ValueError):
        await repo_overview_resource(owner, repo)
