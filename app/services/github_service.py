from __future__ import annotations

import asyncio
import base64
import logging
import re
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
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
        # key -> (ts, data, etag, headers), del menos al mas reciente. Acotada: cada
        # repositorio consultado dejaba aqui sus respuestas (overview, commits, PRs,
        # contenidos...) y nada las sacaba, ni siquiera al caducar; en un proceso de
        # larga vida, auditar repositorios distintos hacia crecer la memoria sin fin.
        self._cache: OrderedDict[str, tuple[float, Any, str | None, dict[str, str]]] = OrderedDict()
        self._cache_max_entries = max(1, settings.GITHUB_CACHE_MAX_ENTRIES)

    def _cache_put(self, key: str, entry: tuple[float, Any, str | None, dict[str, str]]) -> None:
        self._cache[key] = entry
        self._cache.move_to_end(key)
        while len(self._cache) > self._cache_max_entries:
            self._cache.popitem(last=False)

    @staticmethod
    def validate_owner(owner: str) -> str:
        # fullmatch: con match, el `$` admite un "\n" final ("octocat\n" pasaba la validacion
        # y httpx.InvalidURL acababa en un 500 en vez de un 400).
        if not isinstance(owner, str) or not _OWNER_RE.fullmatch(owner):
            raise ValueError(f"Usuario u organizacion de GitHub no valido: {owner!r}")
        return owner

    @staticmethod
    def validate_repo(repo: str) -> str:
        if not isinstance(repo, str) or not _REPO_RE.fullmatch(repo) or repo in {".", ".."}:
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

    async def _request(
        self,
        endpoint: str,
        params: dict | None = None,
        return_headers: bool = False,
    ) -> Any:
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        cache_key = f"{url}?{params or ''}"
        now = time.time()

        cached_etag = None
        # Copia de la entrada caducada que se revalida: mientras se espera a GitHub,
        # otra peticion puede desalojarla de la LRU, y un 304 no trae cuerpo.
        stale: tuple[float, Any, str | None, dict[str, str]] | None = None
        if cache_key in self._cache:
            stale = self._cache[cache_key]
            ts, cached_data, etag, cached_headers = stale
            if now - ts < settings.GITHUB_CACHE_TTL:
                self._cache.move_to_end(cache_key)
                return (cached_data, cached_headers) if return_headers else cached_data
            cached_etag = etag

        headers = self._headers(etag=cached_etag)

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            try:
                response = await client.get(url, params=params, headers=headers)
            except httpx.RequestError as exc:
                raise GitHubApiException(f"Error de conexion con GitHub API: {exc}")

            revalidated = self._cache.get(cache_key) or stale
            if response.status_code == 304 and revalidated is not None:
                _, cached_data, etag, cached_headers = revalidated
                self._cache_put(cache_key, (now, cached_data, etag, cached_headers))
                return (cached_data, cached_headers) if return_headers else cached_data

            if response.status_code == 404:
                raise GitHubResourceNotFoundException(f"Recurso no encontrado en GitHub: {endpoint}")

            if response.status_code in {403, 429}:
                msg = self._error_message(response, "Acceso denegado")
                if (response.status_code == 429 or response.headers.get("x-ratelimit-remaining") == "0"
                        or "rate limit" in msg.lower()):
                    raise GitHubRateLimitException("GitHub rate limit superado. Configura GITHUB_TOKEN en .env")
                raise GitHubApiException(f"Acceso denegado por GitHub: {msg}", status_code=response.status_code)

            if response.status_code == 409:
                msg = self._error_message(response, "Conflicto en repositorio")
                raise GitHubApiException(f"Conflicto en repositorio GitHub: {msg}", status_code=409)

            if response.is_error:
                raise GitHubApiException(
                    f"GitHub API error {response.status_code}: {response.text}",
                    status_code=response.status_code,
                )

            try:
                data = response.json()
            except ValueError as exc:
                raise GitHubApiException("GitHub devolvio una respuesta JSON no valida") from exc
            new_etag = response.headers.get("ETag")
            resp_headers = dict(response.headers)
            self._cache_put(cache_key, (now, data, new_etag, resp_headers))
            return (data, resp_headers) if return_headers else data

    @staticmethod
    def _error_message(response: httpx.Response, fallback: str) -> str:
        try:
            data = response.json()
        except ValueError:
            return fallback
        message = data.get("message") if isinstance(data, dict) else None
        return message if isinstance(message, str) and message else fallback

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

        # Commits bounded to recent 90-day activity window using Link header pagination.
        # La ventana empieza a medianoche UTC: con la hora exacta (microsegundos incluidos)
        # cada llamada tenia una clave de cache distinta, asi que los commits nunca salian de
        # la cache ni se revalidaban con ETag (una peticion mas del rate limit de GitHub en
        # cada auditoria) y llenaban la LRU con entradas que nadie reutilizaba.
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        since_dt = (today - timedelta(days=90)).isoformat()
        try:
            commits, headers = await self._request(
                f"/repos/{owner}/{repo}/commits",
                params={"since": since_dt, "per_page": 1},
                return_headers=True,
            )
            count = 0
            if isinstance(commits, list) and commits:
                link_header = headers.get("link", "")
                match = re.search(r'[?&]page=(\d+)[^>]*>;\s*rel="last"', link_header)
                if match:
                    count = int(match.group(1))
                else:
                    count = len(commits)
                activity.recent_commits_count = count
                activity.last_commit_date = commits[0].get("commit", {}).get("committer", {}).get("date")
        except GitHubResourceNotFoundException:
            # Nonexistent repository must propagate 404 rather than returning false zeroes
            raise
        except GitHubApiException as exc:
            # GitHub returns 409 Conflict when a repository exists but is completely empty (no commits yet)
            if exc.status_code == 409 or "empty" in str(exc).lower():
                pass
            else:
                raise

        # PRs: count all open PRs using Link header pagination
        try:
            prs, headers = await self._request(
                f"/repos/{owner}/{repo}/pulls",
                params={"state": "open", "per_page": 1},
                return_headers=True,
            )
            count = 0
            if isinstance(prs, list) and prs:
                link_header = headers.get("link", "")
                match = re.search(r'[?&]page=(\d+)[^>]*>;\s*rel="last"', link_header)
                if match:
                    count = int(match.group(1))
                else:
                    count = len(prs)
            activity.open_pull_requests_count = count
        except GitHubResourceNotFoundException:
            raise
        except GitHubApiException as exc:
            if exc.status_code == 409 or "empty" in str(exc).lower():
                pass
            else:
                raise

        # Latest Release: 404 is an expected absence case
        try:
            release = await self._request(f"/repos/{owner}/{repo}/releases/latest")
            if isinstance(release, dict):
                activity.latest_release_tag = release.get("tag_name")
                activity.latest_release_date = release.get("published_at")
        except GitHubResourceNotFoundException:
            pass
        except (GitHubRateLimitException, GitHubApiException):
            raise

        return activity

    async def get_tech_stack(self, owner: str, repo: str) -> list[TechStackItem]:
        owner, repo = self.validate_owner(owner), self.validate_repo(repo)
        items: list[TechStackItem] = []

        try:
            tree_data = await self._request(
                f"/repos/{owner}/{repo}/git/trees/HEAD",
                params={"recursive": "1"},
            )
            tree = [entry.get("path", "") for entry in tree_data.get("tree", []) if isinstance(entry, dict)]
        except GitHubResourceNotFoundException:
            # Propagate 404 so nonexistent repositories return not found rather than false empty list
            raise
        except GitHubApiException as exc:
            # 409 Conflict: empty repository with no commits/branches
            if exc.status_code == 409 or "empty" in str(exc).lower():
                return items
            raise

        files_map = {
            "Dockerfile": ("container", "Docker"),
            "docker-compose.yml": ("container", "Docker Compose"),
            "package.json": ("package_manager", "Node.js / npm"),
            "pyproject.toml": ("package_manager", "Python (pyproject)"),
            "requirements.txt": ("package_manager", "Python (pip)"),
            "Cargo.toml": ("package_manager", "Rust (Cargo)"),
            "go.mod": ("package_manager", "Go Modules"),
            "Makefile": ("build_tool", "Make"),
        }

        for fname, (cat, name) in files_map.items():
            if fname in tree or any(f.endswith("/" + fname) for f in tree):
                items.append(TechStackItem(category=cat, name=name, file_evidence=fname))

        # Require an actual workflow file in .github/workflows before crediting GitHub Actions
        gh_workflow = next(
            (
                f
                for f in tree
                if f.startswith(".github/workflows/") and (f.endswith(".yml") or f.endswith(".yaml"))
            ),
            None,
        )

        # Handle truncated Git trees for very large repositories
        if tree_data.get("truncated"):
            # Ensure root configuration files weren't omitted
            try:
                root_contents = await self._request(f"/repos/{owner}/{repo}/contents")
                if isinstance(root_contents, list):
                    root_names = {e.get("name") for e in root_contents if isinstance(e, dict)}
                    for fname, (cat, name) in files_map.items():
                        if fname in root_names and not any(it.name == name for it in items):
                            items.append(TechStackItem(category=cat, name=name, file_evidence=fname))
            except GitHubResourceNotFoundException:
                pass
            except (GitHubRateLimitException, GitHubApiException):
                raise

            # If no workflow file was in the partial tree, check .github/workflows explicitly
            if not gh_workflow:
                try:
                    wf_contents = await self._request(f"/repos/{owner}/{repo}/contents/.github/workflows")
                    if isinstance(wf_contents, list):
                        wf_entry = next(
                            (
                                e.get("name", "")
                                for e in wf_contents
                                if isinstance(e, dict)
                                and (e.get("name", "").endswith(".yml") or e.get("name", "").endswith(".yaml"))
                            ),
                            None,
                        )
                        if wf_entry:
                            gh_workflow = f".github/workflows/{wf_entry}"
                except GitHubResourceNotFoundException:
                    pass
                except (GitHubRateLimitException, GitHubApiException):
                    raise

        if gh_workflow:
            items.append(
                TechStackItem(
                    category="ci_cd",
                    name="GitHub Actions",
                    file_evidence=gh_workflow,
                )
            )

        return items

    async def get_file_content(self, owner: str, repo: str, path: str) -> str | None:
        owner, repo = self.validate_owner(owner), self.validate_repo(repo)
        clean_path = path.lstrip("/")
        if not clean_path or ".." in clean_path:
            raise ValueError(f"Ruta de archivo no valida: {path!r}")

        try:
            data = await self._request(f"/repos/{owner}/{repo}/contents/{clean_path}")
            if isinstance(data, dict) and data.get("encoding") == "base64" and "content" in data:
                raw_b64 = data.get("content", "")
                return base64.b64decode(raw_b64).decode("utf-8", errors="replace")
            return None
        except GitHubResourceNotFoundException:
            return None
        except GitHubApiException as exc:
            if exc.status_code == 409 or "empty" in str(exc).lower():
                return None
            raise

    async def get_dependency_manifests(self, owner: str, repo: str) -> dict[str, str]:
        owner, repo = self.validate_owner(owner), self.validate_repo(repo)
        # get_file_content convierte el 404 de cada manifiesto en "no existe", asi que un
        # repositorio inexistente o privado parecia un repo sin manifiestos (200 con
        # NO_MANIFEST_FOUND). El overview propaga GitHubResourceNotFoundException (404) y
        # ademas va a cache, por lo que no cuesta una peticion extra en la auditoria completa.
        await self.get_repo_overview(owner, repo)
        candidates = [
            "requirements.txt",
            "pyproject.toml",
            "package.json",
            "Cargo.toml",
            "go.mod",
        ]

        async def fetch(path: str) -> tuple[str, str | None]:
            content = await self.get_file_content(owner, repo, path)
            return path, content

        results = await asyncio.gather(*(fetch(c) for c in candidates))
        return {path: content for path, content in results if content is not None}
