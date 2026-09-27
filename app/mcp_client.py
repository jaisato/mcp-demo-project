from __future__ import annotations

import json
import os
import shlex
from contextlib import asynccontextmanager
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class McpToolError(RuntimeError):
    """La tool MCP termino con isError=true (entrada invalida, GitHub caido...)."""


def _server_params() -> StdioServerParameters:
    cmd = os.getenv("MCP_SERVER_CMD", "python -m app.mcp_server")
    parts = shlex.split(cmd)
    return StdioServerParameters(command=parts[0], args=parts[1:], env=os.environ.copy())


@asynccontextmanager
async def mcp_session():
    async with stdio_client(_server_params()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


async def call_tool(name: str, arguments: dict[str, Any]) -> Any:
    async with mcp_session() as session:
        result = await session.call_tool(name, arguments)
    # Fuera de la sesion: una excepcion lanzada dentro del task group de
    # stdio_client sale envuelta en un ExceptionGroup y no la ve el handler.
    if result.isError:
        # Antes se devolvia el texto del error como si fuera el resultado y
        # quien lo usaba (result['filename'], tool_result['format']...)
        # fallaba con un TypeError: 500 sin explicacion.
        messages = [c.text for c in result.content if getattr(c, "text", None)]
        raise McpToolError("; ".join(messages) or f"La tool {name} ha fallado")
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
