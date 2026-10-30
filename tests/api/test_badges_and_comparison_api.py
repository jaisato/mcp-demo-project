from fastapi.testclient import TestClient

from app.main import app


def test_dependency_audit_api_endpoint(monkeypatch):
    async def mock_call_tool(name, args):
        if name == "github_dependency_audit":
            return {
                "owner": args["owner"],
                "repo": args["repo"],
                "total_dependencies": 10,
                "pinned_count": 8,
                "unpinned_count": 2,
                "pinning_ratio": 0.8,
                "manifests_found": ["requirements.txt"],
                "dependencies": [],
                "risks": [],
                "score": 90.0,
            }
        raise ValueError(f"Tool inesperada: {name}")

    monkeypatch.setattr("app.api.v1.github.call_tool", mock_call_tool)

    client = TestClient(app)
    resp = client.get("/api/v1/github/repo/myorg/myrepo/dependencies")

    assert resp.status_code == 200
    data = resp.json()
    assert data["owner"] == "myorg"
    assert data["total_dependencies"] == 10
    assert data["score"] == 90.0


def test_compare_repos_api_endpoint(monkeypatch):
    async def mock_call_tool(name, args):
        if name == "compare_repositories":
            return {
                "repo_a": args["repo_a"],
                "repo_b": args["repo_b"],
                "overview_a": {
                    "owner": "a", "name": "repo1", "full_name": "a/repo1", "url": "https://github.com/a/repo1"
                },
                "overview_b": {
                    "owner": "b", "name": "repo2", "full_name": "b/repo2", "url": "https://github.com/b/repo2"
                },
                "activity_a": {},
                "activity_b": {},
                "score_a": 85.0,
                "grade_a": "A",
                "score_b": 60.0,
                "grade_b": "C",
                "winner": "repo_a",
                "verdict": "Repo A es superior",
                "summary": "# Comparativa\n\nRepo A gana.",
            }
        raise ValueError(f"Tool inesperada: {name}")

    monkeypatch.setattr("app.api.v1.audits.call_tool", mock_call_tool)

    client = TestClient(app)
    resp = client.post("/api/v1/audits/compare", json={"repo_a": "a/repo1", "repo_b": "b/repo2"})

    assert resp.status_code == 200
    data = resp.json()
    assert data["winner"] == "repo_a"
    assert data["score_a"] == 85.0


def test_repo_badge_endpoint(monkeypatch):
    async def mock_call_tool(name, args):
        if name == "repo_health_audit":
            return {
                "health_score": 91.5,
                "grade": "A+",
            }
        raise ValueError(f"Tool inesperada: {name}")

    monkeypatch.setattr("app.api.v1.badges.call_tool", mock_call_tool)

    client = TestClient(app)
    resp = client.get("/api/v1/badges/owner/demo-repo.svg")

    assert resp.status_code == 200
    assert "image/svg+xml" in resp.headers["content-type"]
    assert "<svg" in resp.text
    assert "92% A+" in resp.text
    assert resp.headers["cache-control"] == "public, max-age=3600"


def test_repo_badge_missing_repo_returns_404_without_caching(monkeypatch):
    from app.core.exceptions import GitHubResourceNotFoundException

    async def mock_call_tool(name, args):
        raise GitHubResourceNotFoundException("Recurso no encontrado en GitHub: /repos/owner/missing")

    monkeypatch.setattr("app.api.v1.badges.call_tool", mock_call_tool)

    resp = TestClient(app).get("/api/v1/badges/owner/missing.svg")

    assert resp.status_code == 404
    assert resp.headers["cache-control"] == "no-store"
    assert "image/svg+xml" in resp.headers["content-type"]
    assert "not found" in resp.text


def test_repo_badge_tool_failure_returns_503_without_caching(monkeypatch):
    from app.core.exceptions import McpToolError

    async def mock_call_tool(name, args):
        raise McpToolError("Fallo simulado en tool MCP")

    monkeypatch.setattr("app.api.v1.badges.call_tool", mock_call_tool)

    resp = TestClient(app).get("/api/v1/badges/owner/demo-repo.svg")

    assert resp.status_code == 503
    assert resp.headers["cache-control"] == "no-store"
    assert "unavailable" in resp.text


def test_dependency_audit_api_returns_404_for_missing_repo(monkeypatch):
    from app.core.exceptions import GitHubResourceNotFoundException

    async def mock_call_tool(name, args):
        raise GitHubResourceNotFoundException("Recurso no encontrado en GitHub: /repos/ghost/missing")

    monkeypatch.setattr("app.api.v1.github.call_tool", mock_call_tool)

    resp = TestClient(app).get("/api/v1/github/repo/ghost/missing/dependencies")

    assert resp.status_code == 404


def test_agent_chat_compare_and_dependencies(monkeypatch):
    async def mock_call_tool(name, args):
        if name == "compare_repositories":
            return {
                "winner": "repo_a",
                "verdict": "Repo A es mas activo",
                "summary": "# Comparativa Detallada\nRepo A lidera.",
            }
        elif name == "github_dependency_audit":
            return {
                "score": 85.0,
                "total_dependencies": 5,
                "pinned_count": 4,
                "unpinned_count": 1,
                "pinning_ratio": 0.8,
                "manifests_found": ["requirements.txt"],
                "risks": [],
            }
        raise ValueError(f"Tool inesperada: {name}")

    monkeypatch.setattr("app.services.agent_engine.call_tool", mock_call_tool)

    client = TestClient(app)

    # 1. Comparativa en chat
    resp_comp = client.post(
        "/api/v1/agent/chat",
        json={"message": "compara pallets/flask con tiangolo/fastapi"}
    )
    assert resp_comp.status_code == 200
    data_comp = resp_comp.json()
    assert data_comp["intent"] == "compare_repositories"
    assert "Comparativa Detallada" in data_comp["answer"]

    # 2. Dependencias en chat
    resp_deps = client.post(
        "/api/v1/agent/chat",
        json={"message": "revisa las dependencias de tiangolo/fastapi"}
    )
    assert resp_deps.status_code == 200
    data_deps = resp_deps.json()
    assert data_deps["intent"] == "github_dependency_audit"
    assert "85.0/100" in data_deps["answer"]
