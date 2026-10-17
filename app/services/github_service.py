from __future__ import annotations

import logging
import re
import time
from typing import Any

import httpx

from app.config import settings
from app.core.exceptions import (
    GitHubApiException,
    GitHubRateLimitException,
    GitHubResourceNotFoundException,
)
from app.domain.github import RepoActivity, RepoOverview, TechStackItem, UserRepoItem

logger = logging.getLogger(__name__)

_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


class GitHubService:
    def __init__(self, token: str | None = None, base_url: str | None = None):
        self.token = token or settings.GITHUB_TOKEN
        self.base_url = (base_url or settings.GITHUB_API_BASE).rstrip("/")
        self._cache: dict[str, tuple[float, Any, str | None]] = {}  # key -> (timestamp, data, etag)

    @staticmethod
    def validate_owner(owner: str) -> str:
        if not isinstance(owner, str) or not _OWNER_RE.match(owner):
            raise ValueError(f"Usuario u organizacion de GitHub no valido: {owner!r}")
        return owner

    @staticmethod
    def validate_repo(repo: str) -> str:
        if not isinstance(repo, str) or not _REPO_RE.match(repo) or repo in {".", ".."}:
            raise ValueError(f"Repositorio de GitHub no valido: {repo!r}")
        return repo

    def _headers(self, etag: str | None = None) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "RepoLens-MCP-Suite/0.2.0",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if etag:
            headers["If-None-Match"] = etag
        return headers

    async def _request(self, endpoint: str, params: dict | None = None) -> Any:
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        cache_key = f"{url}?{params or ''}"
        now = time.time()

        cached_etag = None
        if cache_key in self._cache:
            ts, cached_data, etag = self._cache[cache_key]
            if now - ts < settings.GITHUB_CACHE_TTL:
                return cached_data
            cached_etag = etag

        headers = self._headers(etag=cached_etag)

        async with httpx.AsyncClient(timeout=15.0) as client:
            try:
                response = await client.get(url, params=params, headers=headers)
            except httpx.RequestError as exc:
                raise GitHubApiException(f"Error de conexion con GitHub API: {exc}")

            if response.status_code == 304 and cache_key in self._cache:
                # ETag hit - update timestamp
                _, cached_data, etag = self._cache[cache_key]
                self._cache[cache_key] = (now, cached_data, etag)
                return cached_data

            if response.status_code == 404:
                raise GitHubResourceNotFoundException(f"Recurso no encontrado en GitHub: {endpoint}")

            if response.status_code in {403, 429}:
                msg = response.json().get("message", "Rate limit")
                if "rate limit" in msg.lower():
                    raise GitHubRateLimitException("GitHub rate limit superado. Configura GITHUB_TOKEN en .env")
                raise GitHubApiException(f"Acceso denegado por GitHub: {msg}", status_code=response.status_code)

            if response.is_error:
                raise GitHubApiException(
                    f"GitHub API error {response.status_code}: {response.text}",
                    status_code=response.status_code,
                )

            data = response.json()
            new_etag = response.headers.get("ETag")
            self._cache[cache_key] = (now, data, new_etag)
            return data

    async def get_repo_overview(self, owner: str, repo: str) -> RepoOverview:
        owner, repo = self.validate_owner(owner), self.validate_repo(repo)
        data = await self._request(f"/repos/{owner}/{repo}")
        return RepoOverview(
            owner=data.get("owner", {}).get("login", owner),
            name=data.get("name", repo),
            full_name=data.get("full_name", f"{owner}/{repo}"),
            description=data.get("description"),
            language=data.get("language"),
            stars=data.get("stargazers_count", 0),
            forks=data.get("forks_count", 0),
            open_issues=data.get("open_issues_count", 0),
            license=(data.get("license") or {}).get("spdx_id"),
            default_branch=data.get("default_branch", "main"),
            url=data.get("html_url", f"https://github.com/{owner}/{repo}"),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
            has_issues=data.get("has_issues", True),
            has_wiki=data.get("has_wiki", False),
            size_kb=data.get("size", 0),
        )

    async def get_user_repos(self, username: str, limit: int = 5) -> list[UserRepoItem]:
        username = self.validate_owner(username)
        limit = max(1, min(limit, 30))
        data = await self._request(
            f"/users/{username}/repos",
            params={"sort": "updated", "per_page": limit},
        )
        return [
            UserRepoItem(
                name=item.get("name"),
                description=item.get("description"),
                language=item.get("language"),
                stars=item.get("stargazers_count", 0),
                updated_at=item.get("updated_at"),
                url=item.get("html_url", ""),
            )
            for item in data[:limit]
        ]

    async def get_repo_activity(self, owner: str, repo: str) -> RepoActivity:
        owner, repo = self.validate_owner(owner), self.validate_repo(repo)
        activity = RepoActivity()

        # Commits
        try:
            commits = await self._request(f"/repos/{owner}/{repo}/commits", params={"per_page": 10})
            if isinstance(commits, list) and commits:
                activity.recent_commits_count = len(commits)
                activity.last_commit_date = commits[0].get("commit", {}).get("committer", {}).get("date")
        except Exception as e:
            logger.debug(f"No se pudieron leer commits: {e}")

        # PRs
        try:
            prs = await self._request(f"/repos/{owner}/{repo}/pulls", params={"state": "open", "per_page": 1})
            if isinstance(prs, list):
                activity.open_pull_requests_count = len(prs)
        except Exception as e:
            logger.debug(f"No se pudieron leer PRs: {e}")

        # Latest Release
        try:
            release = await self._request(f"/repos/{owner}/{repo}/releases/latest")
            if isinstance(release, dict):
                activity.latest_release_tag = release.get("tag_name")
                activity.latest_release_date = release.get("published_at")
        except Exception:
            pass

        return activity

    async def get_tech_stack(self, owner: str, repo: str) -> list[TechStackItem]:
        owner, repo = self.validate_owner(owner), self.validate_repo(repo)
        items: list[TechStackItem] = []

        try:
            tree_data = await self._request(f"/repos/{owner}/{repo}/git/trees/HEAD")
            tree = [entry.get("path", "") for entry in tree_data.get("tree", []) if isinstance(entry, dict)]
        except Exception:
            return items

        files_map = {
            "Dockerfile": ("container", "Docker"),
            "docker-compose.yml": ("container", "Docker Compose"),
            "package.json": ("package_manager", "Node.js / npm"),
            "pyproject.toml": ("package_manager", "Python (pyproject)"),
            "requirements.txt": ("package_manager", "Python (pip)"),
            "Cargo.toml": ("package_manager", "Rust (Cargo)"),
            "go.mod": ("package_manager", "Go Modules"),
            ".github": ("ci_cd", "GitHub Actions"),
            "Makefile": ("build_tool", "Make"),
        }

        for fname, (cat, name) in files_map.items():
            if fname in tree or any(f.startswith(fname) for f in tree):
                items.append(TechStackItem(category=cat, name=name, file_evidence=fname))

        return items
