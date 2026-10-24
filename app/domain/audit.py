from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.domain.github import RepoActivity, RepoOverview, TechStackItem


class RiskAlert(BaseModel):
    level: str = Field(..., description="CRITICAL, WARNING, INFO")
    code: str
    title: str
    description: str
    recommendation: str


class HealthBreakdown(BaseModel):
    community_score: float = Field(..., ge=0, le=25)
    maintenance_score: float = Field(..., ge=0, le=25)
    code_hygiene_score: float = Field(..., ge=0, le=25)
    activity_score: float = Field(..., ge=0, le=25)


class AuditReportResponse(BaseModel):
    id: str
    owner: str
    repo: str
    full_name: str
    health_score: float = Field(..., ge=0, le=100)
    grade: str  # A+, A, B, C, D, F
    overview: RepoOverview
    activity: RepoActivity
    tech_stack: list[TechStackItem] = Field(default_factory=list)
    risks: list[RiskAlert] = Field(default_factory=list)
    breakdown: HealthBreakdown
    summary: str
    created_at: datetime
    document_download_url: str | None = None


class AuditListItem(BaseModel):
    id: str
    owner: str
    repo: str
    full_name: str
    health_score: float
    grade: str
    stars: int
    open_issues: int
    created_at: datetime


class DependencyItem(BaseModel):
    name: str
    specifier: str | None = None
    is_pinned: bool = False
    manifest_file: str
    category: str = "runtime"  # runtime, dev, build


class DependencyAuditResult(BaseModel):
    owner: str
    repo: str
    total_dependencies: int = 0
    pinned_count: int = 0
    unpinned_count: int = 0
    pinning_ratio: float = 0.0
    manifests_found: list[str] = Field(default_factory=list)
    dependencies: list[DependencyItem] = Field(default_factory=list)
    risks: list[RiskAlert] = Field(default_factory=list)
    score: float = Field(0.0, ge=0, le=100)


class RepoComparisonResult(BaseModel):
    repo_a: str
    repo_b: str
    overview_a: RepoOverview
    overview_b: RepoOverview
    activity_a: RepoActivity
    activity_b: RepoActivity
    score_a: float
    grade_a: str
    score_b: float
    grade_b: str
    winner: str  # "repo_a", "repo_b", or "tie"
    verdict: str
    summary: str
