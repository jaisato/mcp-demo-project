from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core.observability import timed_operation
from app.mcp.client import call_tool, list_tools

router = APIRouter(prefix="/mcp", tags=["MCP Protocol"])


class McpCallRequest(BaseModel):
    tool: str = Field(..., description="Nombre de la tool MCP")
    arguments: dict[str, Any] = Field(default_factory=dict, description="Argumentos de la tool")


@router.get("/tools")
async def get_mcp_tools():
    """Lista todas las tools registradas en el servidor FastMCP."""
    with timed_operation("mcp_list_tools"):
        tools = await list_tools()
    return {"tools": tools}


@router.post("/call")
async def call_mcp_tool_direct(payload: McpCallRequest):
    """Proxy directo para invocar una tool MCP por su nombre."""
    with timed_operation(f"mcp_call_{payload.tool}"):
        result = await call_tool(payload.tool, payload.arguments)
    return {"tool": payload.tool, "result": result}
