from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.core.exceptions import GitHubValidationException
from app.core.observability import timed_operation
from app.domain.audit import DependencyAuditResult
from app.domain.github import RepoActivity, TechStackItem, UserRepoItem
from app.mcp.client import call_tool
from app.services.github_service import GitHubService

router = APIRouter(prefix="/github", tags=["GitHub"])
github_service = GitHubService()


def _validate_github_identifiers(
    owner: str | None = None,
    repo: str | None = None,
    username: str | None = None,
) -> None:
    try:
        if owner is not None:
            GitHubService.validate_owner(owner)
        if repo is not None:
            GitHubService.validate_repo(repo)
        if username is not None:
            GitHubService.validate_owner(username)
    except ValueError as exc:
        raise GitHubValidationException(message=str(exc)) from exc


class GitHubRepoRequest(BaseModel):
    owner: str = Field(..., min_length=1, max_length=50)
    repo: str = Field(..., min_length=1, max_length=100)


@router.post("/repo", response_model=dict[str, Any])
async def get_repo_info(payload: GitHubRepoRequest):
    """Consulta metadatos de un repositorio publico de GitHub a traves de MCP."""
    _validate_github_identifiers(owner=payload.owner, repo=payload.repo)
    with timed_operation("mcp_github_repo_info"):
        result = await call_tool("github_repo_info", payload.model_dump())
    return {"result": result}


@router.get("/user/{username}/repos", response_model=list[UserRepoItem])
async def get_user_repos(
    username: str,
    limit: int = Query(5, ge=1, le=30),
):
    """Lista repositorios de un usuario u organizacion."""
    _validate_github_identifiers(username=username)
    with timed_operation("mcp_github_user_repos"):
        result = await call_tool("github_user_repos", {"username": username, "limit": limit})
    return result


@router.get("/repo/{owner}/{repo}/activity", response_model=RepoActivity)
async def get_repo_activity(owner: str, repo: str):
    """Consulta actividad reciente de commits, PRs y releases."""
    _validate_github_identifiers(owner=owner, repo=repo)
    with timed_operation("mcp_github_repo_activity"):
        result = await call_tool("github_repo_activity", {"owner": owner, "repo": repo})
    return result


@router.get("/repo/{owner}/{repo}/tech-stack", response_model=list[TechStackItem])
async def get_repo_tech_stack(owner: str, repo: str):
    """Detecta el stack tecnologico y DevOps de un repositorio."""
    _validate_github_identifiers(owner=owner, repo=repo)
    with timed_operation("mcp_github_tech_stack"):
        result = await call_tool("github_tech_stack", {"owner": owner, "repo": repo})
    return result

@router.get("/repo/{owner}/{repo}/dependencies", response_model=DependencyAuditResult)
async def get_repo_dependencies(owner: str, repo: str):
    """Audita los manifiestos de dependencias y riesgos de versionado de un repositorio."""
    _validate_github_identifiers(owner=owner, repo=repo)
    with timed_operation("mcp_github_dependency_audit"):
        result = await call_tool("github_dependency_audit", {"owner": owner, "repo": repo})
    return result
