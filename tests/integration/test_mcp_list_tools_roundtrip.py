"""Las tools que devuelven una lista llegan enteras a la API por el camino real.

FastMCP 1.x convierte una lista devuelta por una tool en un bloque de texto por
elemento y ``call_tool`` solo interpreta el primero: la API recibia el primer
repositorio como un dict. Aqui no se simula ``call_tool``: el servidor FastMCP real y
el cliente se conectan en memoria y solo se sustituye la consulta a GitHub.
"""

from contextlib import asynccontextmanager

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from app.domain.github import TechStackItem, UserRepoItem
from app.main import app
from app.mcp import client as mcp_client
from app.mcp import server as mcp_server
from app.services.agent_engine import AgentEngine

REPOS = [
    UserRepoItem(name="repo-1", url="https://github.com/octocat/repo-1", stars=3),
    UserRepoItem(name="repo-2", url="https://github.com/octocat/repo-2", stars=7),
]
STACK = [
    TechStackItem(category="container", name="Docker", file_evidence="Dockerfile"),
    TechStackItem(category="build_tool", name="Make", file_evidence="Makefile"),
]


@asynccontextmanager
async def _real_mcp(monkeypatch, repos, stack):
    async def get_user_repos(username, limit=5):
        return repos[:limit]

    async def get_tech_stack(owner, repo):
        return stack

    monkeypatch.setattr(mcp_server.github_service, "get_user_repos", get_user_repos)
    monkeypatch.setattr(mcp_server.github_service, "get_tech_stack", get_tech_stack)
    async with create_connected_server_and_client_session(mcp_server.mcp._mcp_server) as session:

        async def invoke(name, arguments):
            return await session.call_tool(name, arguments)

        monkeypatch.setattr(mcp_client, "_invoke_tool", invoke)
        yield


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, 1, 2])
async def test_call_tool_returns_the_whole_list(monkeypatch, count):
    async with _real_mcp(monkeypatch, REPOS[:count], STACK[:count]):
        repos = await mcp_client.call_tool("github_user_repos", {"username": "octocat"})
        stack = await mcp_client.call_tool("github_tech_stack", {"owner": "octocat", "repo": "x"})
    assert repos == [r.model_dump() for r in REPOS[:count]]
    assert stack == [s.model_dump() for s in STACK[:count]]


@pytest.mark.asyncio
async def test_list_endpoints_answer_200_with_every_item(monkeypatch):
    async with _real_mcp(monkeypatch, REPOS, STACK):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            repos = await client.get("/api/v1/github/user/octocat/repos")
            stack = await client.get("/api/v1/github/repo/octocat/x/tech-stack")
    assert repos.status_code == 200
    assert [r["name"] for r in repos.json()] == ["repo-1", "repo-2"]
    assert stack.status_code == 200
    assert [s["name"] for s in stack.json()] == ["Docker", "Make"]


@pytest.mark.asyncio
async def test_agent_counts_repositories_not_fields(monkeypatch):
    async with _real_mcp(monkeypatch, REPOS, STACK):
        res = await AgentEngine().run("repositorios de octocat")
    assert res.intent == "github_user_repos"
    assert res.data == {"repos": [r.model_dump() for r in REPOS]}
    assert "He recuperado 2 repositorios" in res.answer
