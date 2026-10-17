from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ToolExecutionTrace(BaseModel):
    tool: str
    arguments: dict[str, Any]
    success: bool
    result_summary: str | None = None
    error: str | None = None


class AgentChatRequest(BaseModel):
    message: str = Field(
        ..., min_length=1, examples=["Audita el repositorio octocat/Hello-World y genera informe en pdf"]
    )
    session_id: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)


class AgentChatResponse(BaseModel):
    session_id: str
    intent: str
    answer: str
    tool_trace: list[ToolExecutionTrace] = Field(default_factory=list)
    download_url: str | None = None
    data: dict[str, Any] | None = None
