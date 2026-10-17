from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability import AGENT_RUNS, timed_operation
from app.db.database import get_db
from app.db.repository import ChatRepository
from app.domain.agent import AgentChatRequest, AgentChatResponse
from app.services.agent_engine import AgentEngine

router = APIRouter(prefix="/agent", tags=["Agent"])


@router.post("/chat", response_model=AgentChatResponse)
async def chat_with_agent(
    payload: AgentChatRequest,
    db: AsyncSession = Depends(get_db),
):
    """Interactua con el agente inteligente MCP (auditorias, consultas y documentos multi-paso)."""
    with timed_operation("agent_run"):
        engine = AgentEngine(db=db)
        response = await engine.run(
            message=payload.message,
            options=payload.options,
            session_id=payload.session_id,
        )
    AGENT_RUNS.labels(response.intent).inc()
    return response


@router.get("/sessions/{session_id}/messages")
async def get_session_history(
    session_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Recupera el historial de mensajes de una sesion de conversacion."""
    repo = ChatRepository(db)
    messages = await repo.get_messages(session_id=session_id)
    return [
        {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "intent": m.intent,
            "tool_trace": m.tool_trace,
            "created_at": m.created_at,
        }
        for m in messages
    ]
