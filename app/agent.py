from typing import Any

from app.services.agent_engine import AgentEngine


class DemoAgent:
    """Clase de compatibilidad retroactiva con la interfaz del agente anterior."""

    def __init__(self):
        self.engine = AgentEngine(db=None)

    async def run(self, message: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = await self.engine.run(message=message, options=options)
        return {
            "intent": resp.intent,
            "answer": resp.answer,
            "tool_result": resp.data,
            "tool_trace": [t.model_dump() for t in resp.tool_trace],
            "download_url": resp.download_url,
        }
