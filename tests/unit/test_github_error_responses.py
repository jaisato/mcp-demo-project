import httpx
import pytest
import respx

from app.core.exceptions import GitHubApiException, GitHubRateLimitException
from app.services.github_service import GitHubService


@pytest.mark.parametrize('status,body,expected', [
    (429, 'Too many requests', GitHubRateLimitException),
    (429, '{"message":"Slow down"}', GitHubRateLimitException),
    (403, '<html>Forbidden</html>', GitHubApiException),
    (403, '{"message":42}', GitHubApiException),
    (403, '[]', GitHubApiException),
    (409, '<html>Conflict</html>', GitHubApiException),
    (409, 'null', GitHubApiException),
    (200, '<html>upstream maintenance</html>', GitHubApiException),
])
@pytest.mark.asyncio
@respx.mock
async def test_unexpected_error_bodies_are_domain_errors(status, body, expected):
    service = GitHubService(base_url='https://api.github.com')
    respx.get('https://api.github.com/repos/octocat/repo').mock(
        return_value=httpx.Response(status, text=body)
    )
    with pytest.raises(expected) as caught:
        await service.get_repo_overview('octocat', 'repo')
    assert caught.value.status_code == (502 if status == 200 else status)


@pytest.mark.asyncio
@respx.mock
async def test_rate_limit_header_identifies_403_without_json_message():
    service = GitHubService(base_url='https://api.github.com')
    respx.get('https://api.github.com/repos/octocat/repo').mock(
        return_value=httpx.Response(403, text='Forbidden', headers={'x-ratelimit-remaining': '0'})
    )
    with pytest.raises(GitHubRateLimitException):
        await service.get_repo_overview('octocat', 'repo')
