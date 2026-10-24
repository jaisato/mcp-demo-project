from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability import AUDITS_TOTAL
from app.db.repository import AuditRepository, ChatRepository, DocumentRepository
from app.domain.agent import AgentChatResponse, ToolExecutionTrace
from app.mcp.client import call_tool
from app.services.audit_service import AuditService
from app.services.document_service import DocumentService
from app.services.github_service import GitHubService

logger = logging.getLogger(__name__)

REPO_RE = re.compile(r"github\.com/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)")
OWNER_REPO_RE = re.compile(r"(?:^|\s)(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)")


class AgentEngine:
    def __init__(self, db: AsyncSession | None = None):
        self.db = db
        self.audit_repo = AuditRepository(db) if db else None
        self.doc_repo = DocumentRepository(db) if db else None
        self.chat_repo = ChatRepository(db) if db else None
        self.github_service = GitHubService()
        self.audit_service = AuditService()
        self.document_service = DocumentService()

    async def _handle_db_error(self, operation: str, exc: Exception) -> None:
        logger.warning(f"Fallo al acceder a la base de datos para {operation} ({exc}). Continuando sin persistencia.")
        if self.db:
            try:
                await self.db.rollback()
            except Exception:
                pass
        self.chat_repo = None
        self.audit_repo = None
        self.doc_repo = None
        self.db = None

    async def run(
        self,
        message: str,
        options: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> AgentChatResponse:
        options = options or {}
        lower = message.lower()
        trace: list[ToolExecutionTrace] = []

        # 1. Recuperar o iniciar sesion de chat
        active_session_id = session_id or "default-session"
        if self.chat_repo:
            try:
                sess = await self.chat_repo.get_or_create_session(session_id=session_id)
                if sess and getattr(sess, "id", None) and isinstance(sess.id, str):
                    active_session_id = sess.id
                elif sess and getattr(sess, "id", None):
                    active_session_id = str(sess.id)
                await self.chat_repo.add_message(
                    session_id=active_session_id,
                    role="user",
                    content=message,
                )
            except Exception as exc:
                await self._handle_db_error("sesion de chat", exc)
                active_session_id = session_id or "default-session"

        # 1.1 Flujo Comparativa de Repositorios
        compare_match = re.search(
            r"(?:compara|compare|comparativa\s+entre|vs)\s+([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\s+(?:con|vs|y|and)\s+([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)",
            message,
            re.IGNORECASE,
        )
        if compare_match:
            repo_a = compare_match.group(1)
            repo_b = compare_match.group(2)
            try:
                tool_res = await call_tool("compare_repositories", {"repo_a": repo_a, "repo_b": repo_b})
                trace.append(
                    ToolExecutionTrace(
                        tool="compare_repositories",
                        arguments={"repo_a": repo_a, "repo_b": repo_b},
                        success=True,
                        result_summary=f"Comparativa completada. Ganador: {tool_res.get('winner')}",
                    )
                )
                ans = tool_res.get("summary", tool_res.get("verdict", "Comparativa finalizada."))
                await self._record_assistant(active_session_id, ans, "compare_repositories", trace)
                return AgentChatResponse(
                    session_id=active_session_id,
                    intent="compare_repositories",
                    answer=ans,
                    tool_trace=trace,
                    data=tool_res,
                )
            except Exception as e:
                trace.append(
                    ToolExecutionTrace(
                        tool="compare_repositories",
                        arguments={"repo_a": repo_a, "repo_b": repo_b},
                        success=False,
                        error=str(e),
                    )
                )
                ans = f"Error al comparar repositorios: {e}"
                await self._record_assistant(active_session_id, ans, "error", trace)
                return AgentChatResponse(session_id=active_session_id, intent="error", answer=ans, tool_trace=trace)

        # 2. Deteccion de repositorio
        repo_match = REPO_RE.search(message) or OWNER_REPO_RE.search(message)
        owner = options.get("owner") or (repo_match.group("owner") if repo_match else None)
        repo = options.get("repo") or (repo_match.group("repo") if repo_match else None)

        # 2.1 Flujo Auditoria de Dependencias
        is_deps = any(k in lower for k in ["dependencia", "dependencies", "dependencias", "libreria", "librerias", "packages", "paquetes"])
        if is_deps and owner and repo:
            try:
                tool_res = await call_tool("github_dependency_audit", {"owner": owner, "repo": repo})
                trace.append(
                    ToolExecutionTrace(
                        tool="github_dependency_audit",
                        arguments={"owner": owner, "repo": repo},
                        success=True,
                        result_summary=f"Auditadas {tool_res.get('total_dependencies')} dependencias (score: {tool_res.get('score')})",
                    )
                )
                manifests_str = ', '.join(tool_res.get('manifests_found', [])) or 'Ninguno'
                pinning_pct = round(tool_res.get('pinning_ratio', 0) * 100, 1)
                ans = (
                    f"Auditoria de dependencias para **{owner}/{repo}**:\n"
                    f"- **Score de Dependencias:** {tool_res.get('score')}/100\n"
                    f"- **Total Dependencias:** {tool_res.get('total_dependencies')} "
                    f"({tool_res.get('pinned_count')} fijadas, {tool_res.get('unpinned_count')} sin fijar)\n"
                    f"- **Ratio de Pinning:** {pinning_pct}%\n"
                    f"- **Manifiestos detectados:** {manifests_str}\n"
                )
                if tool_res.get('risks'):
                    ans += '\n**Riesgos detectados:**\n'
                    for r in tool_res['risks']:
                        ans += f"- [{r.get('level')}] {r.get('title')}: {r.get('recommendation')}\n"
                await self._record_assistant(active_session_id, ans, "github_dependency_audit", trace)
                return AgentChatResponse(
                    session_id=active_session_id,
                    intent="github_dependency_audit",
                    answer=ans,
                    tool_trace=trace,
                    data=tool_res,
                )
            except Exception as e:
                trace.append(
                    ToolExecutionTrace(
                        tool="github_dependency_audit",
                        arguments={"owner": owner, "repo": repo},
                        success=False,
                        error=str(e),
                    )
                )
                ans = f"Error al auditar dependencias de {owner}/{repo}: {e}"
                await self._record_assistant(active_session_id, ans, "error", trace)
                return AgentChatResponse(session_id=active_session_id, intent="error", answer=ans, tool_trace=trace)

        # 3. Flujo 1: Auditoria + Generacion de Informe (Multi-paso)
        is_audit = any(k in lower for k in ["audita", "audit", "auditar", "informe", "reporte", "health", "salud"])
        is_convert = any(k in lower for k in ["convierte", "convert", "pdf", "docx", "html", "markdown", "txt"])

        if is_audit and owner and repo:
            target_format = options.get("target_format") or self._guess_format(lower) or "pdf"
            response = await self._handle_audit_flow(
                owner=owner,
                repo=repo,
                target_format=target_format,
                trace=trace,
                active_session_id=active_session_id,
            )
            return response

        # 4. Flujo 2: Conversion documental pura
        if is_convert and not (is_audit and owner and repo):
            target = options.get("target_format") or self._guess_format(lower) or "html"
            title = options.get("title") or "Documento generado por MCP"
            text = options.get("text") or self._extract_document_text(message)

            try:
                tool_res = await call_tool("convert_document", {"text": text, "target_format": target, "title": title})
                trace.append(
                    ToolExecutionTrace(
                        tool="convert_document",
                        arguments={"target_format": target, "title": title},
                        success=True,
                        result_summary=f"Fichero {tool_res.get('filename')} ({tool_res.get('size_bytes')} bytes)",
                    )
                )

                download_url = f"/files/{tool_res['filename']}"
                if self.doc_repo:
                    try:
                        doc = await self.doc_repo.create(
                            filename=tool_res["filename"],
                            title=title,
                            target_format=tool_res["format"],
                            file_path=tool_res["path"],
                            size_bytes=tool_res["size_bytes"],
                        )
                        download_url = f"/api/v1/documents/{doc.id}/download"
                    except Exception as exc:
                        await self._handle_db_error("registro de documento", exc)

                ans = f"Documento convertido exitosamente a {tool_res['format'].upper()}: {tool_res['filename']}."
                await self._record_assistant(active_session_id, ans, "convert_document", trace)
                if self.db is None:
                    download_url = f"/files/{tool_res['filename']}"
                return AgentChatResponse(
                    session_id=active_session_id,
                    intent="convert_document",
                    answer=ans,
                    tool_trace=trace,
                    download_url=download_url,
                    data=tool_res,
                )
            except Exception as e:
                trace.append(
                    ToolExecutionTrace(
                        tool="convert_document",
                        arguments={"target_format": target, "title": title},
                        success=False,
                        error=str(e),
                    )
                )
                ans = f"Error al convertir el documento: {e}"
                await self._record_assistant(active_session_id, ans, "error", trace)
                return AgentChatResponse(
                    session_id=active_session_id,
                    intent="error",
                    answer=ans,
                    tool_trace=trace,
                )

        # 5. Flujo 3: Informacion simple de repositorio
        if owner and repo:
            try:
                tool_res = await call_tool("github_repo_info", {"owner": owner, "repo": repo})
                trace.append(
                    ToolExecutionTrace(
                        tool="github_repo_info",
                        arguments={"owner": owner, "repo": repo},
                        success=True,
                        result_summary=f"Repo {tool_res.get('full_name')} con {tool_res.get('stars')} stars",
                    )
                )
                ans = (
                    f"El repositorio {tool_res.get('full_name')} utiliza principalmente {tool_res.get('language') or 'lenguaje no especificado'}. "
                    f"Cuenta con {tool_res.get('stars', 0):,} stars, {tool_res.get('forks', 0):,} forks, "
                    f"{tool_res.get('open_issues', 0)} issues abiertos y licencia {tool_res.get('license') or 'no declarada'}."
                )
                await self._record_assistant(active_session_id, ans, "github_repo_info", trace)
                return AgentChatResponse(
                    session_id=active_session_id,
                    intent="github_repo_info",
                    answer=ans,
                    tool_trace=trace,
                    data=tool_res,
                )
            except Exception as e:
                trace.append(
                    ToolExecutionTrace(
                        tool="github_repo_info", arguments={"owner": owner, "repo": repo}, success=False, error=str(e)
                    )
                )
                ans = f"No pude consultar el repositorio {owner}/{repo}: {e}"
                await self._record_assistant(active_session_id, ans, "error", trace)
                return AgentChatResponse(session_id=active_session_id, intent="error", answer=ans, tool_trace=trace)

        # 6. Flujo 4: Listar repositorios de usuario
        username = options.get("github_user")
        if username or any(k in lower for k in ["repos", "repositorios", "usuario"]):
            username = username or message.split()[-1].strip(" @")
            try:
                limit = int(options.get("limit", 5))
                tool_res = await call_tool("github_user_repos", {"username": username, "limit": limit})
                trace.append(
                    ToolExecutionTrace(
                        tool="github_user_repos",
                        arguments={"username": username, "limit": limit},
                        success=True,
                        result_summary=f"Recuperados {len(tool_res)} repos",
                    )
                )
                ans = f"He recuperado {len(tool_res)} repositorios publicos de '{username}'."
                await self._record_assistant(active_session_id, ans, "github_user_repos", trace)
                return AgentChatResponse(
                    session_id=active_session_id,
                    intent="github_user_repos",
                    answer=ans,
                    tool_trace=trace,
                    data={"repos": tool_res},
                )
            except Exception as e:
                trace.append(
                    ToolExecutionTrace(
                        tool="github_user_repos", arguments={"username": username}, success=False, error=str(e)
                    )
                )
                ans = f"No pude recuperar los repositorios de '{username}': {e}"
                await self._record_assistant(active_session_id, ans, "error", trace)
                return AgentChatResponse(session_id=active_session_id, intent="error", answer=ans, tool_trace=trace)

        # Fallback de ayuda
        help_text = (
            "Puedo ayudarte a:\n"
            "1. **Auditar repositorios**: *'Audita octocat/Hello-World y genera informe en pdf'*\n"
            "2. **Consultar repositorios**: *'Analiza modelcontextprotocol/python-sdk'*\n"
            "3. **Listar repositorios de un usuario**: *'Repositorios de octocat'*\n"
            "4. **Convertir documentos**: *'Convierte a docx este texto: # Mi titulo\\nContenido...'* mediante tools MCP."
        )
        await self._record_assistant(active_session_id, help_text, "help", trace)
        return AgentChatResponse(
            session_id=active_session_id,
            intent="help",
            answer=help_text,
            tool_trace=trace,
        )

    async def _handle_audit_flow(
        self,
        owner: str,
        repo: str,
        target_format: str,
        trace: list[ToolExecutionTrace],
        active_session_id: str,
    ) -> AgentChatResponse:
        # Multi-step composite execution
        try:
            audit_res = await call_tool("repo_health_audit", {"owner": owner, "repo": repo})
            AUDITS_TOTAL.labels(status="success").inc()
        except Exception as exc:
            AUDITS_TOTAL.labels(status="failure").inc()
            trace.append(
                ToolExecutionTrace(
                    tool="repo_health_audit",
                    arguments={"owner": owner, "repo": repo},
                    success=False,
                    error=str(exc),
                )
            )
            ans = f"Error durante la auditoria de {owner}/{repo}: {exc}"
            await self._record_assistant(active_session_id, ans, "error", trace)
            return AgentChatResponse(session_id=active_session_id, intent="error", answer=ans, tool_trace=trace)

        trace.append(
            ToolExecutionTrace(
                tool="repo_health_audit",
                arguments={"owner": owner, "repo": repo},
                success=True,
                result_summary=f"Score {audit_res.get('health_score')}/100, Grado {audit_res.get('grade')}",
            )
        )

        # Persist audit record in DB
        if self.audit_repo:
            try:
                await self.audit_repo.create(
                    owner=owner,
                    repo=repo,
                    full_name=audit_res.get("full_name", f"{owner}/{repo}"),
                    health_score=audit_res.get("health_score", 0.0),
                    grade=audit_res.get("grade", "N/A"),
                    stars=audit_res.get("stars", 0),
                    open_issues=audit_res.get("open_issues", 0),
                    risks=audit_res.get("risks", []),
                    breakdown=audit_res.get("breakdown", {}),
                    tech_stack=audit_res.get("tech_stack", []),
                    summary=audit_res.get("summary", ""),
                )
            except Exception as exc:
                await self._handle_db_error("persistencia de auditoria", exc)

        title = f"Informe de Auditoria - {owner}/{repo}"
        try:
            doc_res = await call_tool(
                "convert_document",
                {"text": audit_res["summary"], "target_format": target_format, "title": title},
            )
            trace.append(
                ToolExecutionTrace(
                    tool="convert_document",
                    arguments={"target_format": target_format, "title": title},
                    success=True,
                    result_summary=f"Generado {doc_res.get('filename')}",
                )
            )

            download_url = f"/files/{doc_res['filename']}"
            if self.doc_repo:
                try:
                    doc = await self.doc_repo.create(
                        filename=doc_res["filename"],
                        title=title,
                        target_format=doc_res["format"],
                        file_path=doc_res["path"],
                        size_bytes=doc_res["size_bytes"],
                        metadata_info={"audit_owner": owner, "audit_repo": repo},
                    )
                    download_url = f"/api/v1/documents/{doc.id}/download"
                except Exception as exc:
                    await self._handle_db_error("documento de auditoria", exc)
            ans = (
                f"Auditoria completada para **{owner}/{repo}**:\n"
                f"- **Calificacion:** {audit_res.get('grade')} ({audit_res.get('health_score')}/100)\n"
                f"- **Riesgos detectados:** {len(audit_res.get('risks', []))}\n"
                f"- **Informe descargable:** [{doc_res.get('filename')}]({download_url})"
            )
            await self._record_assistant(active_session_id, ans, "audit_and_report", trace)
            if self.db is None and download_url != f"/files/{doc_res['filename']}":
                fallback_url = f"/files/{doc_res['filename']}"
                ans = ans.replace(download_url, fallback_url)
                download_url = fallback_url

            return AgentChatResponse(
                session_id=active_session_id,
                intent="audit_and_report",
                answer=ans,
                tool_trace=trace,
                download_url=download_url,
                data=audit_res,
            )
        except Exception as e:
            trace.append(
                ToolExecutionTrace(
                    tool="convert_document",
                    arguments={"target_format": target_format, "title": title},
                    success=False,
                    error=str(e),
                )
            )
            ans = f"Auditoria completada pero ocurrio un error al generar el informe: {e}"
            await self._record_assistant(active_session_id, ans, "error", trace)
            return AgentChatResponse(
                session_id=active_session_id,
                intent="error",
                answer=ans,
                tool_trace=trace,
                data=audit_res,
            )

    async def _record_assistant(
        self,
        session_id: str,
        content: str,
        intent: str,
        trace: list[ToolExecutionTrace],
    ) -> None:
        if self.chat_repo:
            try:
                if self.db:
                    async with self.db.begin_nested():
                        await self.chat_repo.add_message(
                            session_id=session_id,
                            role="assistant",
                            content=content,
                            intent=intent,
                            tool_trace=[t.model_dump() for t in trace],
                        )
                else:
                    await self.chat_repo.add_message(
                        session_id=session_id,
                        role="assistant",
                        content=content,
                        intent=intent,
                        tool_trace=[t.model_dump() for t in trace],
                    )
            except Exception as exc:
                await self._handle_db_error("mensaje de asistente", exc)

    @staticmethod
    def _guess_format(lower: str) -> str | None:
        for fmt in ["pdf", "docx", "html", "markdown", "txt"]:
            if fmt in lower:
                return fmt
        return None

    @staticmethod
    def _extract_document_text(message: str) -> str:
        marker = "texto:"
        idx = message.lower().find(marker)
        if idx >= 0:
            return message[idx + len(marker) :].strip()
        return message.strip()
