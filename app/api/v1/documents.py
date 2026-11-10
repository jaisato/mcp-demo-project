from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.observability import timed_operation
from app.db.database import get_db
from app.db.repository import DocumentRepository
from app.domain.document import ConvertRequest, DocumentListItem
from app.mcp.client import call_tool

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["Documents"])


@router.post("/convert", response_model=dict[str, Any])
async def convert_document_endpoint(
    payload: ConvertRequest,
    db: AsyncSession = Depends(get_db),
):
    """Convierte texto a PDF, DOCX, HTML, Markdown o TXT via MCP y guarda en BD."""
    with timed_operation("mcp_convert_document"):
        result = await call_tool("convert_document", payload.model_dump())

    repo = DocumentRepository(db)
    try:
        doc = await repo.create(
            filename=result["filename"],
            title=payload.title,
            target_format=result["format"],
            file_path=result["path"],
            size_bytes=result["size_bytes"],
        )
        await db.commit()
    except Exception as exc:
        try:
            await db.rollback()
        except Exception:
            pass
        file_path = Path(result.get("path", ""))
        if file_path.is_file():
            try:
                file_path.unlink()
            except Exception:
                pass
        # Igual que en auditorias: el texto de la excepcion de SQLAlchemy/asyncpg
        # lleva la sentencia SQL, sus parametros y a veces el host de la BD.
        logger.exception("Error al registrar el documento %s", result.get("filename"))
        raise HTTPException(
            status_code=500,
            detail="Error al registrar documento en base de datos",
        ) from exc

    return {
        "document_id": doc.id,
        "result": result,
        "download_url": f"/api/v1/documents/{doc.id}/download",
    }


@router.get("", response_model=list[DocumentListItem])
async def list_documents(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    """Lista todos los documentos generados registrados en la base de datos."""
    repo = DocumentRepository(db)
    docs = await repo.list_recent(limit=limit, offset=offset)
    return [
        DocumentListItem(
            id=d.id,
            filename=d.filename,
            title=d.title,
            format=d.target_format,
            size_bytes=d.size_bytes,
            download_count=d.download_count,
            created_at=d.created_at,
        )
        for d in docs
    ]


@router.get("/{document_id}/download")
async def download_by_id(
    document_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Descarga segura de un documento por su ID."""
    repo = DocumentRepository(db)
    doc = await repo.get_by_id(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Documento no encontrado")

    path = Path(doc.file_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="El archivo no existe en almacenamiento")

    await repo.increment_download(doc)
    return FileResponse(path, filename=doc.filename)


@router.get("/by-filename/{filename}/download")
async def download_by_filename(
    filename: str,
    db: AsyncSession = Depends(get_db),
):
    """Descarga de un documento especificando su nombre de fichero."""
    safe_name = Path(filename).name
    path = settings.output_dir / safe_name
    if not safe_name or not path.is_file():
        raise HTTPException(status_code=404, detail="Fichero no encontrado")

    repo = DocumentRepository(db)
    doc = await repo.get_by_filename(safe_name)
    if doc:
        await repo.increment_download(doc)

    return FileResponse(path, filename=safe_name)


@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Elimina un documento de la base de datos y del sistema de archivos."""
    repo = DocumentRepository(db)
    doc = await repo.get_by_id(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Documento no encontrado")

    path = Path(doc.file_path)
    staged_path: Path | None = None
    if path.is_file():
        staged_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.deleting")
        try:
            path.rename(staged_path)
        except OSError as exc:
            # El texto de un OSError lleva rutas absolutas del almacenamiento.
            logger.exception("No se pudo preparar la eliminacion de %s", path.name)
            raise HTTPException(
                status_code=500,
                detail="No se pudo preparar la eliminacion del archivo fisico del almacenamiento",
            ) from exc

    try:
        await repo.delete(doc)
        await db.commit()
    except Exception as exc:
        try:
            await db.rollback()
        except Exception:
            pass

        if staged_path and staged_path.is_file():
            try:
                staged_path.rename(path)
            except Exception as restore_exc:
                logger.error(
                    "Fallo al restaurar archivo preparado tras fallo en BD: staged=%s original=%s err=%s",
                    staged_path,
                    path,
                    restore_exc,
                )
                # El nombre del fichero preparado se conserva: hace falta para
                # recuperarlo a mano. Los textos de las excepciones van al log.
                logger.exception("Error al eliminar el documento %s en base de datos", document_id, exc_info=exc)
                raise HTTPException(
                    status_code=500,
                    detail=(
                        "Error al eliminar documento en base de datos. "
                        f"Ademas, fallo la restauracion del archivo desde '{staged_path.name}'"
                    ),
                ) from restore_exc
        logger.exception("Error al eliminar el documento %s en base de datos", document_id, exc_info=exc)
        raise HTTPException(
            status_code=500,
            detail="Error al eliminar documento en base de datos",
        ) from exc

    if staged_path and staged_path.is_file():
        try:
            staged_path.unlink()
        except OSError as exc:
            logger.exception("No se pudo borrar el fichero preparado %s", staged_path.name)
            raise HTTPException(
                status_code=500,
                detail=f"El registro de base de datos fue eliminado pero fallo la eliminacion del archivo fisico ({staged_path.name})",
            ) from exc

    return {"status": "deleted", "document_id": document_id}
