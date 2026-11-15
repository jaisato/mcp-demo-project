import asyncio
import functools
import json
import logging
import os
from typing import Any

import httpx  # noqa: F401
import mcp.types as types
from mcp.server.fastmcp import FastMCP

from app.config import settings
from app.core.exceptions import McpDemoException
from app.services.audit_service import AuditService
from app.services.document_service import DocumentService
from app.services.github_service import GitHubService

logger = logging.getLogger(__name__)
mcp = FastMCP("repo-lens-mcp-server")
github_service = GitHubService()
audit_service = AuditService()

_check_owner = GitHubService.validate_owner
_check_repo = GitHubService.validate_repo


def _error_result(error_type: str, status_code: int, message: str, details: dict | None = None) -> types.CallToolResult:
    payload = json.dumps({
        "__mcp_error__": True,
        "error_type": error_type,
        "status_code": status_code,
        "message": message,
        "details": details or {},
    })
    return types.CallToolResult(
        isError=True,
        content=[types.TextContent(type="text", text=payload)],
    )


def _json_list(items: list[dict[str, Any]]) -> str:
    """La lista entera como un unico texto JSON, que el cliente convierte de vuelta en lista.

    FastMCP 1.x convierte una lista devuelta por una tool en un bloque de texto por
    elemento, y ``call_tool`` (app/mcp/client.py) solo interpreta el primer bloque: la
    API recibia el primer repositorio o la primera tecnologia como un dict (500 en los
    endpoints con ``response_model=list[...]``, y el agente contaba sus claves como si
    fueran repositorios). Una lista de un solo elemento ni siquiera se distinguiria de un dict.
    """
    return json.dumps(items, ensure_ascii=False, indent=2, default=str)


def handle_mcp_errors(fn):
    """Preserves typed McpDemoException instances across the MCP boundary as structured CallToolResult.

    A ValueError still propagates as before: it is how the identifier checks reject
    input, and FastMCP's text for it is what the client maps to a 400. Any other
    exception becomes a generic 500: FastMCP would otherwise send str(exc) to the
    client, and an OSError or a database error carries server paths or SQL that the
    API then relayed in its 502 detail.

    Every tool is registered with ``structured_output=False``: with the output schema
    FastMCP derives from ``-> dict[...]`` it validates the error CallToolResult (which
    has no structuredContent) against it and replaces it with "1 validation error for
    DictModel", so the API answered 502 instead of the exception's own status code.
    """
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            result = await fn(*args, **kwargs)
            if isinstance(result, types.CallToolResult) and result.isError:
                return result
            return result
        except McpDemoException as exc:
            return _error_result(exc.__class__.__name__, exc.status_code, exc.message, exc.details)
        except ValueError:
            raise
        except Exception:
            logger.exception("La tool MCP %s ha fallado", fn.__name__)
            return _error_result("InternalError", 500, "Error interno ejecutando la tool")
    return wrapper


@mcp.tool(structured_output=False)
@handle_mcp_errors
async def github_repo_info(owner: str, repo: str) -> dict[str, Any]:
    """Devuelve metadatos completos y metricas publicas de un repositorio GitHub."""
    owner = _check_owner(owner)
    repo = _check_repo(repo)
    overview = await github_service.get_repo_overview(owner, repo)
    return overview.model_dump()


@mcp.tool(structured_output=False)
@handle_mcp_errors
async def github_user_repos(username: str, limit: int = 5) -> str:
    """Lista repositorios publicos de un usuario u organizacion de GitHub."""
    username = _check_owner(username)
    repos = await github_service.get_user_repos(username, limit=limit)
    return _json_list([r.model_dump() for r in repos])


@mcp.tool(structured_output=False)
@handle_mcp_errors
async def github_repo_activity(owner: str, repo: str) -> dict[str, Any]:
    """Consulta la actividad reciente de commits, PRs y releases de un repositorio."""
    owner = _check_owner(owner)
    repo = _check_repo(repo)
    activity = await github_service.get_repo_activity(owner, repo)
    return activity.model_dump()


@mcp.tool(structured_output=False)
@handle_mcp_errors
async def github_tech_stack(owner: str, repo: str) -> str:
    """Detecta tecnologias, gestores de paquetes, contenedores y CI/CD en el repositorio."""
    owner = _check_owner(owner)
    repo = _check_repo(repo)
    stack = await github_service.get_tech_stack(owner, repo)
    return _json_list([s.model_dump() for s in stack])


async def _execute_repo_health_audit(owner: str, repo: str) -> dict[str, Any]:
    """Undecorated audit logic that raises typed exceptions so callers can catch or serialize them."""
    owner = _check_owner(owner)
    repo = _check_repo(repo)
    overview = await github_service.get_repo_overview(owner, repo)
    activity = await github_service.get_repo_activity(owner, repo)
    tech_stack = await github_service.get_tech_stack(owner, repo)

    # calculate_health ya descuenta los PR abiertos de open_issues (GitHub los incluye en
    # open_issues_count); restarlos tambien aqui hacia que repo_health_audit y
    # compare_repositories dieran health_score distinto para el mismo repositorio.
    score, grade, breakdown, risks = audit_service.calculate_health(overview, activity, tech_stack)
    # La salida y el resumen siguen mostrando los issues sin contar PRs.
    actual_open_issues = max(0, overview.open_issues - activity.open_pull_requests_count)
    summary = audit_service.generate_executive_summary(
        overview=overview.model_copy(update={"open_issues": actual_open_issues}),
        activity=activity,
        score=score,
        grade=grade,
        breakdown=breakdown,
        risks=risks,
        tech_stack=tech_stack,
    )

    return {
        "full_name": overview.full_name,
        "owner": overview.owner,
        "repo": overview.name,
        "stars": overview.stars,
        "open_issues": actual_open_issues,
        "health_score": score,
        "grade": grade,
        "breakdown": breakdown.model_dump(),
        "risks": [r.model_dump() for r in risks],
        "tech_stack": [t.model_dump() for t in tech_stack],
        "summary": summary,
    }


@mcp.tool(structured_output=False)
@handle_mcp_errors
async def repo_health_audit(owner: str, repo: str) -> dict[str, Any]:
    """Calcula el Health Score (0-100), calificacion y matriz de riesgos de un repositorio."""
    return await _execute_repo_health_audit(owner, repo)


@mcp.tool(structured_output=False)
@handle_mcp_errors
async def convert_document(
    text: str,
    target_format: str = "html",
    title: str = "Documento generado por MCP",
) -> dict[str, Any]:
    """Convierte texto/Markdown a markdown, html, pdf, docx o txt y guarda el archivo resultante."""
    out_dir = os.getenv("APP_OUTPUT_DIR") or settings.output_dir
    doc_service = DocumentService(output_dir=out_dir)
    # Generar un PDF o DOCX es CPU y disco: en el bucle de eventos paraba este
    # subproceso stdio, que comparten todas las peticiones de la API.
    result = await asyncio.to_thread(doc_service.convert, text=text, target_format=target_format, title=title)
    return {
        "file_id": result["id"],
        "filename": result["filename"],
        "format": result["format"],
        "path": result["path"],
        "size_bytes": result["size_bytes"],
    }


@mcp.tool(structured_output=False)
@handle_mcp_errors
async def generate_audit_report(
    owner: str,
    repo: str,
    target_format: str = "pdf",
) -> dict[str, Any]:
    """Herramienta compuesta: audita un repositorio y genera directamente el informe ejecutivo descargable."""
    audit_data = await _execute_repo_health_audit(owner, repo)
    title = f"Informe de Auditoria - {owner}/{repo}"
    out_dir = os.getenv("APP_OUTPUT_DIR") or settings.output_dir
    doc_service = DocumentService(output_dir=out_dir)
    doc_result = await asyncio.to_thread(
        doc_service.convert,
        text=audit_data["summary"],
        target_format=target_format,
        title=title,
    )
    return {
        "owner": owner,
        "repo": repo,
        "health_score": audit_data["health_score"],
        "grade": audit_data["grade"],
        "document": doc_result,
        "download_url": f"/files/{doc_result['filename']}",
    }


def _parse_repo_identifier(spec: str) -> tuple[str, str]:
    if "/" not in spec:
        raise ValueError(f"Identificador de repositorio invalido (se espera 'owner/repo'): {spec!r}")
    parts = spec.strip().split("/", 1)
    owner = _check_owner(parts[0])
    repo = _check_repo(parts[1])
    return owner, repo


@mcp.tool(structured_output=False)
@handle_mcp_errors
async def github_dependency_audit(owner: str, repo: str) -> dict[str, Any]:
    """Audita los archivos de dependencias de un repositorio (requirements.txt, package.json, etc.) y detecta riesgos de supply chain y pinning."""
    _check_owner(owner)
    _check_repo(repo)
    manifests = await github_service.get_dependency_manifests(owner, repo)
    result = audit_service.audit_dependencies(owner, repo, manifests)
    return result.model_dump()


@mcp.tool(structured_output=False)
@handle_mcp_errors
async def compare_repositories(repo_a: str, repo_b: str) -> dict[str, Any]:
    """Compara exhaustivamente dos repositorios de GitHub (formato 'owner/repo') en salud, actividad, comunidad y stack tecnologico."""
    owner_a, name_a = _parse_repo_identifier(repo_a)
    owner_b, name_b = _parse_repo_identifier(repo_b)

    async def fetch_repo_data(owner: str, name: str):
        ov = await github_service.get_repo_overview(owner, name)
        act = await github_service.get_repo_activity(owner, name)
        st = await github_service.get_tech_stack(owner, name)
        score, grade, breakdown, risks = audit_service.calculate_health(ov, act, st)
        return ov, act, st, score, grade

    (ov_a, act_a, st_a, sc_a, gr_a), (ov_b, act_b, st_b, sc_b, gr_b) = await asyncio.gather(
        fetch_repo_data(owner_a, name_a),
        fetch_repo_data(owner_b, name_b),
    )

    comparison = audit_service.compare_repositories(
        overview_a=ov_a,
        overview_b=ov_b,
        activity_a=act_a,
        activity_b=act_b,
        score_a=sc_a,
        grade_a=gr_a,
        score_b=sc_b,
        grade_b=gr_b,
        tech_stack_a=st_a,
        tech_stack_b=st_b,
    )
    return comparison.model_dump()


@mcp.resource("repo://{owner}/{repo}/overview")
async def repo_overview_resource(owner: str, repo: str) -> str:
    """Recurso MCP que expone el overview en formato Markdown estructurado."""
    # Igual que las tools: sin validar, owner/repo se interpolaban en la ruta de la
    # API de GitHub (p. ej. ".." reescribia la URL a otro endpoint con el token).
    owner = _check_owner(owner)
    repo = _check_repo(repo)
    overview = await github_service.get_repo_overview(owner, repo)
    return f"# {overview.full_name}\n\n{overview.description or 'Sin descripcion'}\n- Stars: {overview.stars}\n- Language: {overview.language}\n- License: {overview.license}"


@mcp.prompt("audit_repository")
def audit_repository_prompt(owner: str, repo: str, focus_area: str = "general") -> str:
    """Prompt guiado para solicitar a un LLM una auditoria detallada del repositorio."""
    return f"""Por favor, realiza una auditoria exhaustiva del repositorio '{owner}/{repo}'.
Enfocate especialmente en: {focus_area}.
Analiza:
1. Arquitectura y calidad de codigo.
2. Salud de dependencias y riesgos de seguridad.
3. Ritmo de desarrollo y mantenimiento de issues.
4. Genera conclusiones claras y un plan de mejora accionable."""


if __name__ == "__main__":
    mcp.run()
