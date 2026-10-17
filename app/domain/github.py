from __future__ import annotations

from pydantic import BaseModel


class RepoOverview(BaseModel):
    owner: str
    name: str
    full_name: str
    description: str | None = None
    language: str | None = None
    stars: int = 0
    forks: int = 0
    open_issues: int = 0
    license: str | None = None
    default_branch: str = "main"
    url: str
    created_at: str | None = None
    updated_at: str | None = None
    has_issues: bool = True
    has_wiki: bool = False
    size_kb: int = 0


class RepoActivity(BaseModel):
    recent_commits_count: int = 0
    last_commit_date: str | None = None
    open_pull_requests_count: int = 0
    latest_release_tag: str | None = None
    latest_release_date: str | None = None


class UserRepoItem(BaseModel):
    name: str
    description: str | None = None
    language: str | None = None
    stars: int = 0
    updated_at: str | None = None
    url: str


class TechStackItem(BaseModel):
    category: str  # runtime, package_manager, container, ci_cd
    name: str
    file_evidence: str
