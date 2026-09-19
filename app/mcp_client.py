from __future__ import annotations

import json
import os
import shlex
from contextlib import asynccontextmanager
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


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
