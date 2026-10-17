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
