import pytest

from app.services.agent_engine import AgentEngine


def test_agent_guess_format():
    assert AgentEngine._guess_format("por favor genera un pdf con el resumen") == "pdf"
    assert AgentEngine._guess_format("exportar a formato docx") == "docx"
    assert AgentEngine._guess_format("crear html") == "html"
    assert AgentEngine._guess_format("sin formato explicitado") is None


def test_agent_extract_text():
    assert AgentEngine._extract_document_text("convierte a pdf texto: Este es el contenido") == "Este es el contenido"
    assert AgentEngine._extract_document_text("Texto sin marcador") == "Texto sin marcador"


@pytest.mark.asyncio
async def test_agent_help_intent():
    engine = AgentEngine()
    res = await engine.run("hola, que puedes hacer?")
    assert res.intent == "help"
    assert "Auditar repositorios" in res.answer


@pytest.mark.asyncio
async def test_demo_agent_compat_unwraps_user_repos(monkeypatch):
    from app.agent import DemoAgent

    async def mock_call_tool(name, args):
        if name == "github_user_repos":
            return [
                {"name": "repo-1", "stars": 5},
                {"name": "repo-2", "stars": 10},
            ]
        raise ValueError(f"Unexpected tool: {name}")

    monkeypatch.setattr("app.services.agent_engine.call_tool", mock_call_tool)
    agent = DemoAgent()
    res = await agent.run("muestra los repositorios de octocat")
    assert res["intent"] == "github_user_repos"
    assert isinstance(res["tool_result"], list)
    assert len(res["tool_result"]) == 2
    assert res["tool_result"][0]["name"] == "repo-1"

