from __future__ import annotations

import asyncio
import json
import logging
import os
import shlex
import sys
from contextlib import asynccontextmanager, suppress
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.config import settings
from app.core.exceptions import (
    DocumentProcessingException,
    GitHubApiException,
    GitHubRateLimitException,
    GitHubResourceNotFoundException,
    GitHubValidationException,
    McpDemoException,
    McpToolError,
)

logger = logging.getLogger(__name__)


def _server_params() -> StdioServerParameters:
    cmd = settings.MCP_SERVER_CMD
    parts = shlex.split(cmd)
    if parts and parts[0] == "python":
        parts[0] = sys.executable
    env = os.environ.copy()
    return StdioServerParameters(command=parts[0], args=parts[1:], env=env)


class _PersistentSessionManager:
    """Keeps a single stdio MCP subprocess alive inside one owner task so anyio
    cancel scopes enter and exit in the same task while callers reuse the session."""

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._ready: asyncio.Future[ClientSession] | None = None
        self._stop: asyncio.Event | None = None
        self._session: ClientSession | None = None
        self._lock = asyncio.Lock()

    async def _runner(
        self,
        ready: asyncio.Future[ClientSession],
        stop_event: asyncio.Event,
    ) -> None:
        try:
            async with (
                stdio_client(_server_params()) as (read, write),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                self._session = session
                if not ready.done():
                    ready.set_result(session)
                await stop_event.wait()
        except BaseException as exc:
            if not ready.done():
                ready.set_exception(exc)
        finally:
            self._session = None

    async def acquire(self) -> ClientSession:
        async with self._lock:
            if self._session is not None and self._task is not None and not self._task.done():
                return self._session
            if (
                self._task is None
                or self._task.done()
                or self._ready is None
                or (self._ready.done() and self._ready.exception() is not None)
            ):
                loop = asyncio.get_running_loop()
                self._ready = loop.create_future()
                self._stop = asyncio.Event()
                self._task = loop.create_task(self._runner(self._ready, self._stop))
            return await asyncio.shield(self._ready)

    async def close(self) -> None:
        async with self._lock:
            if self._stop is not None:
                self._stop.set()
            if self._task is not None:
                with suppress(BaseException):
                    await self._task
            self._task = None
            self._ready = None
            self._stop = None
            self._session = None


_manager = _PersistentSessionManager()


@asynccontextmanager
async def mcp_session():
    try:
        session = await _manager.acquire()
        yield session
    except Exception:
        await _manager.close()
        raise


async def close_mcp_session() -> None:
    await _manager.close()


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


async def call_tool(name: str, arguments: dict[str, Any]) -> Any:
    try:
        async with mcp_session() as session:
            result = await session.call_tool(name, arguments)
    except Exception as exc:
        logger.error(f"Error invocando tool MCP '{name}': {exc}")
        raise McpToolError(f"Fallo de ejecucion en tool '{name}': {exc}")

    if result.isError:
        messages = [c.text for c in result.content if getattr(c, "text", None)]
        raw_msg = "; ".join(messages) or f"La tool {name} ha fallado"

        # Check for structured JSON error first
        for msg in messages:
            target = msg
            if "{" in msg and "}" in msg:
                target = msg[msg.find("{"):msg.rfind("}") + 1]
            try:
                err_data = json.loads(target)
                if isinstance(err_data, dict) and ("status_code" in err_data or "error_type" in err_data):
                    status_code = err_data.get("status_code", 500)
                    error_type = err_data.get("error_type", "")
                    message = err_data.get("message", raw_msg)
                    details = err_data.get("details", {})

                    if error_type == "GitHubValidationException" or (error_type.startswith("GitHub") and status_code == 400):
                        raise GitHubValidationException(message=message, details=details)
                    if error_type == "GitHubResourceNotFoundException" or status_code == 404:
                        raise GitHubResourceNotFoundException(message=message, details=details)
                    if error_type == "GitHubRateLimitException" or status_code == 429:
                        raise GitHubRateLimitException(message=message, details=details)
                    if error_type == "GitHubApiException" or "GitHub" in error_type:
                        raise GitHubApiException(message=message, status_code=status_code, details=details)
                    if error_type == "DocumentProcessingException":
                        raise DocumentProcessingException(message=message, status_code=status_code, details=details)
                    if status_code != 502:
                        raise McpDemoException(message=message, status_code=status_code, details=details)
            except (json.JSONDecodeError, TypeError):
                pass

        # Also support standard text messages from GitHubService/FastMCP
        lower_msg = raw_msg.lower()
        if "no valido" in lower_msg or "no válido" in lower_msg or "invalid" in lower_msg:
            raise GitHubValidationException(message=raw_msg)
        if "recurso no encontrado en github" in lower_msg or "not found" in lower_msg:
            raise GitHubResourceNotFoundException(message=raw_msg)
        if "rate limit superado" in lower_msg or "rate limit" in lower_msg:
            raise GitHubRateLimitException(message=raw_msg)
        if "error de conexion con github api" in lower_msg or "acceso denegado por github" in lower_msg:
            raise GitHubApiException(message=raw_msg, status_code=502)

        raise McpToolError(raw_msg)


    payload = _jsonable(result.content)
    if isinstance(payload, list) and payload and payload[0].get("type") == "text":
        text = payload[0].get("text", "")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return payload


async def list_tools() -> list[dict[str, Any]]:
    async with mcp_session() as session:
        result = await session.list_tools()
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.inputSchema,
            }
            for tool in result.tools
        ]
