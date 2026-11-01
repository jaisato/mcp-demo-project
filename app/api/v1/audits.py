from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability import AUDITS_TOTAL, timed_operation
from app.db.database import get_db
from app.db.repository import AuditRepository, DocumentRepository
from app.domain.audit import AuditListItem, RepoComparisonResult
from app.mcp.client import call_tool
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/audits", tags=["Audits"])


class CreateAuditRequest(BaseModel):
    owner: str = Field(..., min_length=1)
    repo: str = Field(..., min_length=1)
    generate_document: bool = Field(True, description="Si es True, genera informe PDF/DOCX descargable")
    document_format: str = Field("pdf", pattern="^(markdown|md|html|pdf|docx|txt)$")


@router.post("", response_model=dict[str, Any])
async def create_audit(
    payload: CreateAuditRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        from app.core.exceptions import GitHubValidationException
        from app.services.github_service import GitHubService

        GitHubService.validate_owner(payload.owner)
        GitHubService.validate_repo(payload.repo)
    except ValueError as exc:
        raise GitHubValidationException(message=str(exc)) from exc

    try:
        with timed_operation("audit_create"):
            audit_res = await call_tool("repo_health_audit", {"owner": payload.owner, "repo": payload.repo})
        AUDITS_TOTAL.labels(status="success").inc()
    except Exception:
        AUDITS_TOTAL.labels(status="failure").inc()
        raise

    audit_repo = AuditRepository(db)
    audit_record = await audit_repo.create(
        owner=payload.owner,
        repo=payload.repo,
        full_name=audit_res.get("full_name", f"{payload.owner}/{payload.repo}"),
        health_score=audit_res.get("health_score", 0.0),
        grade=audit_res.get("grade", "N/A"),
        stars=audit_res.get("stars", 0),
        open_issues=audit_res.get("open_issues", 0),
        risks=audit_res.get("risks", []),
        breakdown=audit_res.get("breakdown", {}),
        tech_stack=audit_res.get("tech_stack", []),
        summary=audit_res.get("summary", ""),
    )

    download_url = None
    doc_res = None
    title: str | None = None
    if payload.generate_document:
        title = f"Auditoria - {payload.owner}_{payload.repo}"
        try:
            with timed_operation("audit_document_generate"):
                doc_res = await call_tool(
                    "convert_document",
                    {
                        "text": audit_res["summary"],
                        "target_format": payload.document_format,
                        "title": title,
                    },
                )
        except Exception:
            try:
                await db.rollback()
            except Exception:
                pass
            raise

    try:
        if payload.generate_document and doc_res:
            doc_repo = DocumentRepository(db)
            doc_record = await doc_repo.create(
                filename=doc_res["filename"],
                title=title or f"Auditoria - {payload.owner}_{payload.repo}",
                target_format=doc_res["format"],
                file_path=doc_res["path"],
                size_bytes=doc_res["size_bytes"],
                metadata_info={"audit_id": audit_record.id},
            )
            download_url = f"/api/v1/documents/{doc_record.id}/download"
        await db.commit()
    except Exception as exc:
        try:
            await db.rollback()
        except Exception:
            pass
        if doc_res and isinstance(doc_res, dict) and "path" in doc_res:
            file_path = Path(doc_res["path"])
            if file_path.is_file():
                try:
                    file_path.unlink()
                except Exception:
                    pass
        # El texto de la excepcion de SQLAlchemy/asyncpg lleva la sentencia SQL, sus
        # parametros y a veces el host de la BD: va al log, no a la respuesta.
        logger.exception("Error al persistir la auditoria de %s/%s", payload.owner, payload.repo)
        raise HTTPException(
            status_code=500,
            detail="Error al persistir auditoria o documento en base de datos",
        ) from exc

    return {
        "audit_id": audit_record.id,
        "owner": payload.owner,
        "repo": payload.repo,
        "health_score": audit_res.get("health_score"),
        "grade": audit_res.get("grade"),
        "breakdown": audit_res.get("breakdown"),
        "risks": audit_res.get("risks"),
        "tech_stack": audit_res.get("tech_stack"),
        "download_url": download_url,
    }


@router.get("", response_model=list[AuditListItem])
async def list_audits(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    """Lista las auditorias registradas en base de datos."""
    repo = AuditRepository(db)
    audits = await repo.list_recent(limit=limit, offset=offset)
    return [
        AuditListItem(
            id=a.id,
            owner=a.owner,
            repo=a.repo,
            full_name=a.full_name,
            health_score=a.health_score,
            grade=a.grade,
            stars=a.stars,
            open_issues=a.open_issues,
            created_at=a.created_at,
        )
        for a in audits
    ]


@router.get("/{audit_id}")
async def get_audit_detail(
    audit_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Recupera el detalle completo de una auditoria por su ID."""
    repo = AuditRepository(db)
    audit = await repo.get_by_id(audit_id)
    if not audit:
        raise HTTPException(status_code=404, detail="Auditoria no encontrada")
    return {
        "id": audit.id,
        "owner": audit.owner,
        "repo": audit.repo,
        "full_name": audit.full_name,
        "health_score": audit.health_score,
        "grade": audit.grade,
        "breakdown": audit.breakdown,
        "risks": audit.risks,
        "tech_stack": audit.tech_stack,
        "summary": audit.summary,
        "created_at": audit.created_at,
    }

class CompareReposRequest(BaseModel):
    repo_a: str = Field(..., description="Primer repositorio en formato 'owner/repo'")
    repo_b: str = Field(..., description="Segundo repositorio en formato 'owner/repo'")


@router.post("/compare", response_model=RepoComparisonResult)
async def compare_repos(payload: CompareReposRequest):
    """Compara dos repositorios en salud, actividad, comunidad y stack tecnologico."""
    with timed_operation("audit_compare"):
        result = await call_tool(
            "compare_repositories",
            {"repo_a": payload.repo_a, "repo_b": payload.repo_b},
        )
    return result


@router.get("/{audit_id}/badge.svg")
async def get_audit_badge(
    audit_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Genera una insignia SVG dinamica con la calificacion de la auditoria."""
    repo = AuditRepository(db)
    audit = await repo.get_by_id(audit_id)
    if not audit:
        raise HTTPException(status_code=404, detail="Auditoria no encontrada")
    svg = AuditService.generate_badge_svg(score=audit.health_score, grade=audit.grade)
    return Response(
        content=svg,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=3600"},
    )

