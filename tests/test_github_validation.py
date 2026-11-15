"""owner/repo/username se interpolan en la ruta de una peticion autenticada."""

import asyncio

import pytest

from app import mcp_server


@pytest.mark.parametrize(
    ("owner", "repo"),
    [
        ("..", "user"),
        ("octocat", ".."),
        ("octocat", "a/b"),
        ("octocat", "x?per_page=100"),
        ("-bad", "x"),
        ("", "x"),
        # `$` con re.match admite un salto de linea final
        ("octocat\n", "x"),
        ("octocat", "x\n"),
    ],
)
def test_repo_info_rechaza_rutas(owner, repo, monkeypatch):
    monkeypatch.setattr(mcp_server.httpx, "AsyncClient", None, raising=False)
    monkeypatch.setattr(mcp_server.github_service, "_request", None, raising=False)  # no debe llegar a la red
    with pytest.raises(ValueError):
        asyncio.run(mcp_server.github_repo_info(owner, repo))


@pytest.mark.parametrize("username", ["../user", "..", "a/b", "user?x=1", "", "octocat\n"])
def test_user_repos_rechaza_rutas(username, monkeypatch):
    monkeypatch.setattr(mcp_server.httpx, "AsyncClient", None, raising=False)
    monkeypatch.setattr(mcp_server.github_service, "_request", None, raising=False)
    with pytest.raises(ValueError):
        asyncio.run(mcp_server.github_user_repos(username))


@pytest.mark.parametrize(("owner", "repo"), [("octocat", "Hello-World"), ("my-org", "repo.name_1")])
def test_acepta_identificadores_validos(owner, repo):
    assert mcp_server._check_owner(owner) == owner
    assert mcp_server._check_repo(repo) == repo


def test_salto_de_linea_final_es_400_y_no_500(monkeypatch):
    # Antes "octocat\n" pasaba la validacion de la API y de la tool, y httpx.InvalidURL
    # terminaba como error interno (500). Ahora se rechaza con 400 antes de llamar a la tool.
    from fastapi.testclient import TestClient

    from app.main import app

    async def no_debe_llamarse(*_args, **_kwargs):
        raise AssertionError("la tool no debe invocarse")

    monkeypatch.setattr("app.api.v1.github.call_tool", no_debe_llamarse)
    client = TestClient(app)
    assert client.get("/api/v1/github/repo/octocat%0A/hello/activity").status_code == 400
    assert client.get("/api/v1/github/user/octocat%0A/repos").status_code == 400
