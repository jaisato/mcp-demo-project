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
