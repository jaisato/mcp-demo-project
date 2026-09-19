from __future__ import annotations

import re
from typing import Any

from app.mcp_client import call_tool

REPO_RE = re.compile(r"github\.com/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)")
OWNER_REPO_RE = re.compile(r"(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)")


class DemoAgent:
    """Agente determinista mínimo que decide qué tool MCP usar según intención REST/chat."""

    async def run(self, message: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        options = options or {}
        lower = message.lower()

        if any(token in lower for token in ["convierte", "convert", "pdf", "html", "docx", "markdown"]):
            target = options.get("target_format") or self._guess_format(lower)
            title = options.get("title") or "Documento generado por MCP"
            text = options.get("text") or self._extract_document_text(message)
            tool_result = await call_tool("convert_document", {"text": text, "target_format": target, "title": title})
            return {
                "intent": "convert_document",
                "answer": f"Documento convertido a {tool_result['format']}: {tool_result['filename']}",
                "tool_result": tool_result,
            }

        repo_match = REPO_RE.search(message) or OWNER_REPO_RE.search(message)
        if repo_match:
            tool_result = await call_tool("github_repo_info", repo_match.groupdict())
            return {
                "intent": "github_repo_info",
                "answer": self._repo_answer(tool_result),
                "tool_result": tool_result,
            }

        username = options.get("github_user")
        if username or "repos" in lower or "repositorios" in lower:
            username = username or message.split()[-1].strip(" @")
            tool_result = await call_tool("github_user_repos", {"username": username, "limit": options.get("limit", 5)})
            return {
                "intent": "github_user_repos",
                "answer": f"He recuperado {len(tool_result)} repositorios públicos de {username}.",
                "tool_result": tool_result,
            }

        return {
            "intent": "help",
            "answer": "Puedo consultar repositorios GitHub públicos o convertir texto a markdown/html/pdf/docx/txt mediante tools MCP.",
            "tool_result": None,
        }

    @staticmethod
    def _guess_format(lower: str) -> str:
        for fmt in ["pdf", "docx", "html", "markdown", "txt"]:
            if fmt in lower:
                return fmt
        return "html"

    @staticmethod
    def _extract_document_text(message: str) -> str:
        marker = "texto:"
        idx = message.lower().find(marker)
        if idx >= 0:
            return message[idx + len(marker):].strip()
        return message.strip()

    @staticmethod
    def _repo_answer(data: dict[str, Any]) -> str:
        return (
            f"{data.get('full_name')} usa principalmente {data.get('language')}. "
            f"Tiene {data.get('stars')} stars, {data.get('forks')} forks, "
            f"{data.get('open_issues')} issues abiertos y licencia {data.get('license')}."
        )
