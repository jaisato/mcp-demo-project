from __future__ import annotations

import os
import re
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

from app.converters import convert_text

mcp = FastMCP("mcp-agent-demo-server")

# Usuario/organizacion de GitHub: 1-39 alfanumericos o guiones, sin guion en
# los extremos. Repositorio: alfanumericos, '.', '_' y '-', hasta 100.
_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def _check_owner(owner: str) -> str:
    """Valida un owner/username ANTES de interpolarlo en la ruta de la API.

    Las peticiones van autenticadas con GITHUB_TOKEN y httpx normaliza los
    segmentos '..': con un username '../user' la URL /users/../user/repos
    se convertia en /user/repos y devolvia los repositorios PRIVADOS del
    dueno del token; con owner '..' y repo 'user', /repos/../user era su
    perfil. Ambos valores llegan del prompt del agente (/chat) o del cuerpo
    de /github/repo.
    """
    if not isinstance(owner, str) or not _OWNER_RE.match(owner):
        raise ValueError(f"Usuario u organizacion de GitHub no valido: {owner!r}")
    return owner


def _check_repo(repo: str) -> str:
    if not isinstance(repo, str) or not _REPO_RE.match(repo) or repo in {".", ".."}:
        raise ValueError(f"Repositorio de GitHub no valido: {repo!r}")
    return repo


@mcp.tool()
async def github_repo_info(owner: str, repo: str) -> dict[str, Any]:
    """Devuelve metadatos públicos de un repositorio GitHub."""
    owner, repo = _check_owner(owner), _check_repo(repo)
    headers = {"Accept": "application/vnd.github+json"}
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(f"https://api.github.com/repos/{owner}/{repo}", headers=headers)
        response.raise_for_status()
        data = response.json()
    return {
        "full_name": data.get("full_name"),
        "description": data.get("description"),
        "language": data.get("language"),
        "stars": data.get("stargazers_count"),
        "forks": data.get("forks_count"),
        "open_issues": data.get("open_issues_count"),
        "license": (data.get("license") or {}).get("spdx_id"),
        "url": data.get("html_url"),
    }


@mcp.tool()
async def github_user_repos(username: str, limit: int = 5) -> list[dict[str, Any]]:
    """Lista repositorios públicos recientes/populares de un usuario u organización de GitHub."""
    username = _check_owner(username)
    limit = max(1, min(limit, 20))
    headers = {"Accept": "application/vnd.github+json"}
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(
            f"https://api.github.com/users/{username}/repos",
            params={"sort": "updated", "per_page": limit},
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()
    return [
        {
            "name": item.get("name"),
            "description": item.get("description"),
            "language": item.get("language"),
            "stars": item.get("stargazers_count"),
            "updated_at": item.get("updated_at"),
            "url": item.get("html_url"),
        }
        for item in data[:limit]
    ]


@mcp.tool()
async def convert_document(text: str, target_format: str = "html", title: str = "Documento generado") -> dict[str, Any]:
    """Convierte texto plano/Markdown a markdown, html, pdf, docx o txt y guarda el fichero generado."""
    return convert_text(text=text, target_format=target_format, title=title, output_dir=os.getenv("APP_OUTPUT_DIR", "/data/outputs"))


if __name__ == "__main__":
    mcp.run()
