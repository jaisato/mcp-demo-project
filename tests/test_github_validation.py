"""owner/repo/username se interpolan en la ruta de una peticion autenticada."""

import asyncio

import pytest

from app import mcp_server


@pytest.mark.parametrize(
    ("owner", "repo"),
    [("..", "user"), ("octocat", ".."), ("octocat", "a/b"), ("octocat", "x?per_page=100"), ("-bad", "x"), ("", "x")],
)
def test_repo_info_rechaza_rutas(owner, repo, monkeypatch):
    monkeypatch.setattr(mcp_server.httpx, "AsyncClient", None, raising=False)
    monkeypatch.setattr(mcp_server.github_service, "_request", None, raising=False)  # no debe llegar a la red
    with pytest.raises(ValueError):
        asyncio.run(mcp_server.github_repo_info(owner, repo))


@pytest.mark.parametrize("username", ["../user", "..", "a/b", "user?x=1", ""])
def test_user_repos_rechaza_rutas(username, monkeypatch):
    monkeypatch.setattr(mcp_server.httpx, "AsyncClient", None, raising=False)
    monkeypatch.setattr(mcp_server.github_service, "_request", None, raising=False)
    with pytest.raises(ValueError):
        asyncio.run(mcp_server.github_user_repos(username))


@pytest.mark.parametrize(("owner", "repo"), [("octocat", "Hello-World"), ("my-org", "repo.name_1")])
def test_acepta_identificadores_validos(owner, repo):
    assert mcp_server._check_owner(owner) == owner
    assert mcp_server._check_repo(repo) == repo
