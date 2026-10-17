from __future__ import annotations

import json
import logging
import os
import shlex
from contextlib import asynccontextmanager
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.config import settings
from app.core.exceptions import McpToolError

logger = logging.getLogger(__name__)


def _server_params() -> StdioServerParameters:
    cmd = settings.MCP_SERVER_CMD
    parts = shlex.split(cmd)
    env = os.environ.copy()
    return StdioServerParameters(command=parts[0], args=parts[1:], env=env)


@asynccontextmanager
async def mcp_session():
    async with (
        stdio_client(_server_params()) as (read, write),
        ClientSession(read, write) as session,
    ):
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
    try:
        async with mcp_session() as session:
            result = await session.call_tool(name, arguments)
    except Exception as exc:
        logger.error(f"Error invocando tool MCP '{name}': {exc}")
        raise McpToolError(f"Fallo de ejecucion en tool '{name}': {exc}")

    if result.isError:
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
