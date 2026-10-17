from typing import Any

from app.services.agent_engine import AgentEngine


class DemoAgent:
    """Clase de compatibilidad retroactiva con la interfaz del agente anterior."""

    def __init__(self):
        self.engine = AgentEngine(db=None)

    async def run(self, message: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = await self.engine.run(message=message, options=options)
        tool_result = resp.data
        if resp.intent == "github_user_repos" and isinstance(tool_result, dict) and "repos" in tool_result:
            tool_result = tool_result["repos"]
        download_url = resp.download_url
        if isinstance(tool_result, dict) and tool_result.get("filename"):
            download_url = f"/files/{tool_result['filename']}"
        return {
            "intent": resp.intent,
            "answer": resp.answer,
            "tool_result": tool_result,
            "tool_trace": [t.model_dump() for t in resp.tool_trace],
            "download_url": download_url,
        }

