from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import GitHubResourceNotFoundException, GitHubValidationException
from app.db.database import get_optional_db
from app.db.repository import AuditRepository
from app.mcp.client import call_tool
from app.services.audit_service import AuditService
from app.services.github_service import GitHubService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/badges", tags=["Badges"])

_CACHE_OK = {"Cache-Control": "public, max-age=3600"}
# Un error (404, rate limit, BD) devuelto como 200 "unrated" con max-age=3600 se quedaba una
# hora cacheado en navegadores y en camo (GitHub); los errores se sirven con su codigo y sin cache.
_NO_STORE = {"Cache-Control": "no-store"}


def _badge_response(
    score: float,
    grade: str,
    *,
    status_code: int = 200,
    headers: dict[str, str] = _CACHE_OK,
    value_text: str | None = None,
) -> Response:
    svg = AuditService.generate_badge_svg(score=score, grade=grade, label="RepoLens", value_text=value_text)
    return Response(content=svg, media_type="image/svg+xml", status_code=status_code, headers=headers)


@router.get("/{owner}/{repo}.svg")
async def get_repo_badge(
    owner: str,
    repo: str,
    db: AsyncSession | None = Depends(get_optional_db),
):
    """Genera la insignia SVG de RepoLens para un repositorio.

    Si existe una auditoria previa en BD la utiliza; de lo contrario ejecuta una evaluacion al vuelo.
    Un repositorio inexistente responde 404 y un fallo al evaluarlo 503, ambos sin cache.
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
        except Exception as exc:
            logger.warning(
                "No se pudo leer la ultima auditoria de %s/%s en BD (%s: %s); se evalua al vuelo",
                owner, repo, type(exc).__name__, exc,
            )

    if grade == "N/A":
        try:
            audit_data = await call_tool("repo_health_audit", {"owner": owner, "repo": repo})
            score = audit_data.get("health_score", 0.0)
            grade = audit_data.get("grade", "F")
        except GitHubResourceNotFoundException as exc:
            logger.info("Insignia de %s/%s: repositorio no encontrado (%s)", owner, repo, exc.message)
            return _badge_response(0.0, "unrated", status_code=404, headers=_NO_STORE, value_text="not found")
        except Exception as exc:
            logger.warning(
                "Insignia de %s/%s: no se pudo evaluar el repositorio (%s: %s)", owner, repo, type(exc).__name__, exc
            )
            return _badge_response(0.0, "unrated", status_code=503, headers=_NO_STORE, value_text="unavailable")

    return _badge_response(score, grade)
