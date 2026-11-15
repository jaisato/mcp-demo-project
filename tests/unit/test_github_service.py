import httpx
import pytest
import respx

from app.core.exceptions import (
    GitHubRateLimitException,
    GitHubResourceNotFoundException,
)
from app.services.github_service import GitHubService


def test_validate_identifiers():
    svc = GitHubService()
    assert svc.validate_owner("octocat") == "octocat"
    assert svc.validate_repo("Hello-World") == "Hello-World"

    with pytest.raises(ValueError):
        svc.validate_owner("../hack")

    with pytest.raises(ValueError):
        svc.validate_owner("-invalid")

    with pytest.raises(ValueError):
        svc.validate_repo("..")

    with pytest.raises(ValueError):
        svc.validate_repo("a/b")


@pytest.mark.asyncio
@respx.mock
async def test_get_repo_overview_success():
    svc = GitHubService(base_url="https://api.github.com")
    respx.get("https://api.github.com/repos/octocat/Hello-World").mock(
        return_value=httpx.Response(
            200,
            json={
                "owner": {"login": "octocat"},
                "name": "Hello-World",
                "full_name": "octocat/Hello-World",
                "description": "My first repo",
                "language": "Python",
                "stargazers_count": 1500,
                "forks_count": 800,
                "open_issues_count": 12,
                "license": {"spdx_id": "MIT"},
                "default_branch": "main",
                "html_url": "https://github.com/octocat/Hello-World",
            },
        )
    )

    overview = await svc.get_repo_overview("octocat", "Hello-World")
    assert overview.full_name == "octocat/Hello-World"
    assert overview.stars == 1500
    assert overview.license == "MIT"


@pytest.mark.asyncio
@respx.mock
async def test_get_repo_not_found():
    svc = GitHubService(base_url="https://api.github.com")
    respx.get("https://api.github.com/repos/octocat/no-exist").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    with pytest.raises(GitHubResourceNotFoundException):
        await svc.get_repo_overview("octocat", "no-exist")


@pytest.mark.asyncio
@respx.mock
async def test_get_repo_rate_limit():
    svc = GitHubService(base_url="https://api.github.com")
    respx.get("https://api.github.com/repos/octocat/limit").mock(
        return_value=httpx.Response(403, json={"message": "API rate limit exceeded"})
    )
    with pytest.raises(GitHubRateLimitException):
        await svc.get_repo_overview("octocat", "limit")


@pytest.mark.asyncio
@respx.mock
async def test_get_repo_activity_pagination_and_window():
    svc = GitHubService(base_url="https://api.github.com")
    # Commits
    respx.get(url__regex=r"https://api\.github\.com/repos/octocat/repo/commits\?.*").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"commit": {"committer": {"date": "2026-10-01T12:00:00Z"}}},
                {"commit": {"committer": {"date": "2026-09-15T10:00:00Z"}}},
            ],
        )
    )
    # PRs with Link header indicating 42 open PRs
    respx.get("https://api.github.com/repos/octocat/repo/pulls?state=open&per_page=1").mock(
        return_value=httpx.Response(
            200,
            headers={
                "Link": '<https://api.github.com/repos/octocat/repo/pulls?state=open&per_page=1&page=2>; rel="next", <https://api.github.com/repos/octocat/repo/pulls?state=open&per_page=1&page=42>; rel="last"'
            },
            json=[{"id": 1, "number": 1}],
        )
    )
    # Release 404 (expected absence)
    respx.get("https://api.github.com/repos/octocat/repo/releases/latest").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    activity = await svc.get_repo_activity("octocat", "repo")
    assert activity.recent_commits_count == 2
    assert activity.last_commit_date == "2026-10-01T12:00:00Z"
    assert activity.open_pull_requests_count == 42
    assert activity.latest_release_tag is None


@pytest.mark.asyncio
@respx.mock
async def test_get_repo_activity_reuses_the_cached_commits():
    # El parametro `since` llevaba la hora exacta: cada auditoria era una clave de cache
    # nueva y volvia a pedir los commits a GitHub aunque la respuesta siguiera vigente.
    svc = GitHubService(base_url="https://api.github.com")
    commits = respx.get(url__regex=r"https://api\.github\.com/repos/octocat/repo/commits\?.*").mock(
        return_value=httpx.Response(200, json=[{"commit": {"committer": {"date": "2026-10-01T12:00:00Z"}}}])
    )
    respx.get(url__regex=r"https://api\.github\.com/repos/octocat/repo/pulls\?.*").mock(
        return_value=httpx.Response(200, json=[])
    )
    respx.get("https://api.github.com/repos/octocat/repo/releases/latest").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    first = await svc.get_repo_activity("octocat", "repo")
    second = await svc.get_repo_activity("octocat", "repo")

    assert first == second
    assert commits.call_count == 1
    since = commits.calls[0].request.url.params["since"]
    assert since.endswith("T00:00:00+00:00")


@pytest.mark.asyncio
@respx.mock
async def test_get_repo_activity_propagates_rate_limit():
    svc = GitHubService(base_url="https://api.github.com")
    respx.get(url__regex=r"https://api\.github\.com/repos/octocat/repo/commits\?.*").mock(
        return_value=httpx.Response(403, json={"message": "API rate limit exceeded"})
    )
    with pytest.raises(GitHubRateLimitException):
        await svc.get_repo_activity("octocat", "repo")


@pytest.mark.asyncio
@respx.mock
async def test_get_tech_stack_requires_workflow_file():
    svc = GitHubService(base_url="https://api.github.com")

    # Tree with bare .github directory only (no workflows)
    respx.get("https://api.github.com/repos/octocat/repo1/git/trees/HEAD?recursive=1").mock(
        return_value=httpx.Response(
            200,
            json={"tree": [{"path": ".github"}, {"path": ".github/ISSUE_TEMPLATE.md"}, {"path": "Dockerfile"}]},
        )
    )
    stack1 = await svc.get_tech_stack("octocat", "repo1")
    assert not any(t.name == "GitHub Actions" for t in stack1)
    assert any(t.name == "Docker" for t in stack1)

    # Tree with .github/workflows/ci.yml
    respx.get("https://api.github.com/repos/octocat/repo2/git/trees/HEAD?recursive=1").mock(
        return_value=httpx.Response(
            200,
            json={"tree": [{"path": ".github/workflows/ci.yml"}, {"path": "pyproject.toml"}]},
        )
    )
    stack2 = await svc.get_tech_stack("octocat", "repo2")
    assert any(t.name == "GitHub Actions" for t in stack2)
    assert any(t.name == "Python (pyproject)" for t in stack2)


@pytest.mark.asyncio
@respx.mock
async def test_get_tech_stack_handles_truncated_tree():
    svc = GitHubService(base_url="https://api.github.com")

    # Tree is truncated and omitted root files and workflows
    respx.get("https://api.github.com/repos/octocat/huge/git/trees/HEAD?recursive=1").mock(
        return_value=httpx.Response(
            200,
            json={"truncated": True, "tree": [{"path": "src/index.js"}]},
        )
    )
    # Query for root contents resolves root files
    respx.get("https://api.github.com/repos/octocat/huge/contents").mock(
        return_value=httpx.Response(
            200,
            json=[{"name": "Dockerfile"}, {"name": "package.json"}],
        )
    )
    # Query for .github/workflows resolves actions
    respx.get("https://api.github.com/repos/octocat/huge/contents/.github/workflows").mock(
        return_value=httpx.Response(
            200,
            json=[{"name": "build.yml"}],
        )
    )

    stack = await svc.get_tech_stack("octocat", "huge")
    assert any(t.name == "Docker" for t in stack)
    assert any(t.name == "Node.js / npm" for t in stack)
    assert any(t.name == "GitHub Actions" for t in stack)


@pytest.mark.asyncio
@respx.mock
async def test_get_repo_overview_follows_redirect():
    svc = GitHubService(base_url="https://api.github.com")

    # Transferred/renamed repository returns 301
    respx.get("https://api.github.com/repos/old-org/migrated-repo").mock(
        return_value=httpx.Response(
            301,
            headers={"Location": "https://api.github.com/repos/new-org/migrated-repo"},
        )
    )
    # Redirect target returns canonical repository overview
    respx.get("https://api.github.com/repos/new-org/migrated-repo").mock(
        return_value=httpx.Response(
            200,
            json={
                "name": "migrated-repo",
                "owner": {"login": "new-org"},
                "full_name": "new-org/migrated-repo",
                "stargazers_count": 88,
                "open_issues_count": 2,
            },
        )
    )

    overview = await svc.get_repo_overview("old-org", "migrated-repo")
    assert overview.owner == "new-org"
    assert overview.name == "migrated-repo"
    assert overview.stars == 88


@pytest.mark.asyncio
@respx.mock
async def test_get_repo_activity_counts_all_commits_with_link_pagination():
    svc = GitHubService(base_url="https://api.github.com")

    # Commits with 150 commits indicated by Link header
    respx.get(url__regex=r"https://api\.github\.com/repos/octocat/busy/commits\?.*").mock(
        return_value=httpx.Response(
            200,
            headers={
                "Link": '<https://api.github.com/repos/octocat/busy/commits?page=2>; rel="next", <https://api.github.com/repos/octocat/busy/commits?page=150>; rel="last"'
            },
            json=[{"commit": {"committer": {"date": "2026-10-10T10:00:00Z"}}}],
        )
    )
    respx.get(url__regex=r"https://api\.github\.com/repos/octocat/busy/pulls\?.*").mock(
        return_value=httpx.Response(200, json=[])
    )
    respx.get("https://api.github.com/repos/octocat/busy/releases/latest").mock(
        return_value=httpx.Response(404, json={})
    )

    activity = await svc.get_repo_activity("octocat", "busy")
    assert activity.recent_commits_count == 150
    assert activity.last_commit_date == "2026-10-10T10:00:00Z"


@pytest.mark.asyncio
@respx.mock
async def test_get_repo_activity_propagates_not_found_on_missing_repo():
    svc = GitHubService(base_url="https://api.github.com")

    # Missing repo produces 404 on commits
    respx.get(url__regex=r"https://api\.github\.com/repos/octocat/missing/commits\?.*").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    with pytest.raises(GitHubResourceNotFoundException):
        await svc.get_repo_activity("octocat", "missing")


@pytest.mark.asyncio
@respx.mock
async def test_get_repo_activity_handles_empty_repo_conflict():
    svc = GitHubService(base_url="https://api.github.com")

    # Empty Git repo produces 409 Conflict ("Git Repository is empty")
    respx.get(url__regex=r"https://api\.github\.com/repos/octocat/empty/commits\?.*").mock(
        return_value=httpx.Response(409, json={"message": "Git Repository is empty"})
    )
    respx.get(url__regex=r"https://api\.github\.com/repos/octocat/empty/pulls\?.*").mock(
        return_value=httpx.Response(200, json=[])
    )
    respx.get("https://api.github.com/repos/octocat/empty/releases/latest").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    activity = await svc.get_repo_activity("octocat", "empty")
    assert activity.recent_commits_count == 0
    assert activity.last_commit_date is None
    assert activity.open_pull_requests_count == 0


@pytest.mark.asyncio
@respx.mock
async def test_get_tech_stack_raises_not_found_on_missing_repo():
    svc = GitHubService(base_url="https://api.github.com")

    # Missing repo produces 404 on git trees
    respx.get("https://api.github.com/repos/octocat/missing/git/trees/HEAD?recursive=1").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    with pytest.raises(GitHubResourceNotFoundException):
        await svc.get_tech_stack("octocat", "missing")


@pytest.mark.asyncio
@respx.mock
async def test_get_tech_stack_handles_empty_repo_conflict():
    svc = GitHubService(base_url="https://api.github.com")

    # Empty Git repo produces 409 Conflict ("Git Repository is empty")
    respx.get("https://api.github.com/repos/octocat/empty/git/trees/HEAD?recursive=1").mock(
        return_value=httpx.Response(409, json={"message": "Git Repository is empty"})
    )

    stack = await svc.get_tech_stack("octocat", "empty")
    assert stack == []




@pytest.mark.asyncio
@respx.mock
async def test_get_dependency_manifests_raises_not_found_for_missing_repo():
    svc = GitHubService(base_url="https://api.github.com")
    respx.get("https://api.github.com/repos/ghost/missing").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    contents = respx.get(url__regex=r"https://api\.github\.com/repos/ghost/missing/contents/.*").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    with pytest.raises(GitHubResourceNotFoundException):
        await svc.get_dependency_manifests("ghost", "missing")

    assert not contents.called, "si el repo no existe no se consultan los manifiestos"


@pytest.mark.asyncio
@respx.mock
async def test_get_dependency_manifests_treats_missing_files_as_absent_when_repo_exists():
    import base64

    svc = GitHubService(base_url="https://api.github.com")
    respx.get("https://api.github.com/repos/octocat/Hello-World").mock(
        return_value=httpx.Response(
            200,
            json={
                "owner": {"login": "octocat"},
                "name": "Hello-World",
                "full_name": "octocat/Hello-World",
                "html_url": "https://github.com/octocat/Hello-World",
            },
        )
    )
    respx.get("https://api.github.com/repos/octocat/Hello-World/contents/requirements.txt").mock(
        return_value=httpx.Response(
            200,
            json={"encoding": "base64", "content": base64.b64encode(b"fastapi==0.115.0\n").decode()},
        )
    )
    respx.get(url__regex=r"https://api\.github\.com/repos/octocat/Hello-World/contents/.*").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    manifests = await svc.get_dependency_manifests("octocat", "Hello-World")

    assert manifests == {"requirements.txt": "fastapi==0.115.0\n"}


@pytest.mark.asyncio
@respx.mock
async def test_response_cache_is_bounded_and_evicts_the_least_recent(monkeypatch):
    # Sin tope, cada repositorio consultado dejaba sus respuestas en memoria para siempre.
    from app.config import settings

    monkeypatch.setattr(settings, "GITHUB_CACHE_MAX_ENTRIES", 2)
    svc = GitHubService(base_url="https://api.github.com")
    routes = {
        name: respx.get(f"https://api.github.com/repos/octocat/{name}").mock(
            return_value=httpx.Response(200, json={"name": name})
        )
        for name in ("a", "b", "c")
    }

    await svc._request("/repos/octocat/a")
    await svc._request("/repos/octocat/b")
    await svc._request("/repos/octocat/a")  # acierto: "a" pasa a ser la mas reciente
    await svc._request("/repos/octocat/c")  # desaloja "b", la menos reciente

    assert len(svc._cache) == 2
    assert routes["a"].call_count == 1
    await svc._request("/repos/octocat/a")
    assert routes["a"].call_count == 1  # sigue en cache
    await svc._request("/repos/octocat/b")
    assert routes["b"].call_count == 2  # se desalojo y se vuelve a pedir


@pytest.mark.asyncio
@respx.mock
async def test_revalidation_survives_the_eviction_of_its_entry_while_in_flight(monkeypatch):
    # Con la cache llena, una entrada caducada es la menos reciente. Si mientras se
    # revalida (If-None-Match) otra peticion guarda una clave nueva, la LRU la
    # desaloja; el 304 no trae cuerpo y antes acababa en "respuesta JSON no valida"
    # (502). compare_repositories y get_dependency_manifests piden en paralelo.
    import asyncio

    from app.config import settings

    monkeypatch.setattr(settings, "GITHUB_CACHE_MAX_ENTRIES", 1)
    svc = GitHubService(base_url="https://api.github.com")
    respx.get("https://api.github.com/repos/octocat/a").mock(
        return_value=httpx.Response(200, json={"name": "a"}, headers={"ETag": '"v1"'})
    )
    assert await svc._request("/repos/octocat/a") == {"name": "a"}

    monkeypatch.setattr(settings, "GITHUB_CACHE_TTL", 0)  # la entrada de "a" ya esta caducada
    b_stored = asyncio.Event()

    async def not_modified(request: httpx.Request) -> httpx.Response:
        assert request.headers["If-None-Match"] == '"v1"'
        await b_stored.wait()  # la respuesta de "b" llega y se guarda antes que este 304
        return httpx.Response(304)

    respx.get("https://api.github.com/repos/octocat/a").mock(side_effect=not_modified)
    respx.get("https://api.github.com/repos/octocat/b").mock(return_value=httpx.Response(200, json={"name": "b"}))

    async def fetch_b():
        await svc._request("/repos/octocat/b")
        b_stored.set()

    data, _ = await asyncio.gather(svc._request("/repos/octocat/a"), fetch_b())

    assert data == {"name": "a"}
    assert len(svc._cache) == 1
