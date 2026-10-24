from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import GitHubValidationException
from app.db.database import get_optional_db
from app.db.repository import AuditRepository
from app.mcp.client import call_tool
from app.services.audit_service import AuditService
from app.services.github_service import GitHubService

router = APIRouter(prefix="/badges", tags=["Badges"])


@router.get("/{owner}/{repo}.svg")
async def get_repo_badge(
    owner: str,
    repo: str,
    db: AsyncSession | None = Depends(get_optional_db),
):
    """Genera la insignia SVG de RepoLens para un repositorio.

    Si existe una auditoria previa en BD la utiliza; de lo contrario ejecuta una evaluacion al vuelo.
    """
    try:
        GitHubService.validate_owner(owner)
        GitHubService.validate_repo(repo)
    except ValueError as exc:
        raise GitHubValidationException(message=str(exc)) from exc

    score = 0.0
    grade = "N/A"

    if db is not None:
        try:
            audit_repo = AuditRepository(db)
            latest = await audit_repo.get_latest_for_repo(owner, repo)
            if latest:
                score = latest.health_score
                grade = latest.grade
        except Exception:
            pass

    if grade == "N/A":
        try:
            audit_data = await call_tool("repo_health_audit", {"owner": owner, "repo": repo})
            score = audit_data.get("health_score", 0.0)
            grade = audit_data.get("grade", "F")
        except Exception:
            score = 0.0
            grade = "unrated"

    svg = AuditService.generate_badge_svg(score=score, grade=grade, label="RepoLens")
    return Response(
        content=svg,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=3600"},
    )
