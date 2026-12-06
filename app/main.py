from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.router import api_v1_router
from app.config import settings
from app.core.exceptions import (
    DocumentProcessingException,
    GitHubApiException,
    McpDemoException,
    McpToolError,
)
from app.core.logging import setup_logging
from app.core.observability import (
    AGENT_RUNS,
    REQUESTS,
    setup_observability,
    timed_operation,
)
from app.db.database import get_optional_db, init_db
from app.domain.document import ConvertRequest
from app.mcp.client import call_tool, close_mcp_session, list_tools
from app.services.agent_engine import AgentEngine
from app.services.document_service import MAX_TEXT_CHARS

OUTPUT_DIR = Path(settings.output_dir)
# Tope del cuerpo de cualquier peticion. FastAPI no lo acota y lo lee entero antes de validarlo, tambien el de una
# peticion simple de otra web (un fetch() con un Blob sin tipo no lleva preflight CORS) que luego rechaza por
# Content-Type: unos GB dejaban la API sin memoria. Lo mas grande que se admite es un texto de MAX_TEXT_CHARS
# caracteres (conversion, o el del agente), y cada caracter ocupa como mucho 12 bytes en el JSON (un emoji
# escapado como par suplente); el margen cubre el resto de campos. Por encima, 413 sin leerlo.
MAX_BODY_BYTES = 12 * MAX_TEXT_CHARS + 64 * 1024


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    setup_observability(app)
    try:
        await init_db()
    except Exception as exc:
        logging.getLogger(__name__).warning(
            f"No se pudo conectar a la base de datos en inicio ({exc}). Se reintentara en la primera peticion."
        )
    yield
    await close_mcp_session()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="RepoLens MCP Suite: Herramientas MCP, auditoria tecnica de repositorios y generacion de informes ejecutivos.",
    lifespan=lifespan,
    max_body_size=MAX_BODY_BYTES,
)

def configure_cors(target: FastAPI, origins: list[str]) -> None:
    """CORS solo para los origenes configurados (CORS_ALLOWED_ORIGINS); sin ninguno, nada.

    Con allow_origins=["*"] cualquier web abierta en el navegador de quien ejecuta la API
    pasaba el preflight de un POST JSON y leia la respuesta. La API no tiene autenticacion
    y llama a GitHub con el GITHUB_TOKEN del servidor, de modo que esa web podia consultar
    y auditar repositorios privados, leer sus manifiestos o borrar documentos, aunque los
    puertos solo escuchen en 127.0.0.1: la peticion la hace el navegador, desde la maquina.

    Sin credenciales tambien con origenes concretos: la API no usa cookies, y con
    allow_credentials=True el navegador enviaria las del origen a cada peticion.
    """
    if not origins:
        return
    target.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )


configure_cors(app, settings.cors_allowed_origins)


# Exception Handlers
@app.exception_handler(McpToolError)
async def mcp_tool_error_handler(_: Request, exc: McpToolError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(GitHubApiException)
async def github_api_error_handler(_: Request, exc: GitHubApiException):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, "details": exc.details})


@app.exception_handler(DocumentProcessingException)
async def document_error_handler(_: Request, exc: DocumentProcessingException):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(McpDemoException)
async def mcp_demo_error_handler(_: Request, exc: McpDemoException):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


# Include V1 Router
app.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)


# --- Endpoints Principales y de Compatibilidad Retroactiva ---


@app.get("/health")
async def health():
    REQUESTS.labels("health").inc()
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
    }


@app.get("/mcp/tools")
async def tools():
    REQUESTS.labels("mcp_tools").inc()
    return {"tools": await list_tools()}


class ChatRequestLegacy(BaseModel):
    message: str = Field(..., examples=["Analiza modelcontextprotocol/python-sdk"])
    options: dict[str, Any] = Field(default_factory=dict)


@app.post("/chat")
async def legacy_chat(payload: ChatRequestLegacy, db: AsyncSession | None = Depends(get_optional_db)):
    REQUESTS.labels("chat").inc()
    with timed_operation("agent_run"):
        engine = AgentEngine(db=db)
        result = await engine.run(payload.message, payload.options)
    AGENT_RUNS.labels(result.intent).inc()

    res = result.model_dump()
    tool_result = res.get("data")
    if result.intent == "github_user_repos" and isinstance(tool_result, dict) and "repos" in tool_result:
        tool_result = tool_result["repos"]
    res["tool_result"] = tool_result
    if isinstance(tool_result, dict) and tool_result.get("filename"):
        res["download_url"] = f"/files/{tool_result['filename']}"
    return res


@app.post("/convert")
async def legacy_convert(payload: ConvertRequest):
    REQUESTS.labels("convert").inc()
    with timed_operation("mcp_convert_document"):
        result = await call_tool("convert_document", payload.model_dump())
    return {"result": result, "download_url": f"/files/{result['filename']}"}


class GitHubRepoLegacyRequest(BaseModel):
    owner: str
    repo: str


@app.post("/github/repo")
async def legacy_github_repo(payload: GitHubRepoLegacyRequest):
    REQUESTS.labels("github_repo").inc()
    from app.core.exceptions import GitHubValidationException
    from app.services.github_service import GitHubService

    try:
        GitHubService.validate_owner(payload.owner)
        GitHubService.validate_repo(payload.repo)
    except ValueError as exc:
        raise GitHubValidationException(message=str(exc)) from exc

    with timed_operation("mcp_github_repo_info"):
        result = await call_tool("github_repo_info", payload.model_dump())
    return {"result": result}



@app.get("/files/{filename}")
async def legacy_download(filename: str, db: AsyncSession | None = Depends(get_optional_db)):
    REQUESTS.labels("files").inc()
    safe_name = Path(filename).name
    path = OUTPUT_DIR / safe_name
    if not safe_name or not path.is_file():
        raise HTTPException(status_code=404, detail="Fichero no encontrado")

    if db is not None:
        try:
            from app.db.repository import DocumentRepository

            repo = DocumentRepository(db)
            doc = await repo.get_by_filename(safe_name)
            if doc:
                await repo.increment_download(doc)
        except Exception as exc:
            logging.getLogger(__name__).debug(f"No se pudo registrar descarga en BD para {safe_name}: {exc}")

    return FileResponse(path, filename=safe_name)
