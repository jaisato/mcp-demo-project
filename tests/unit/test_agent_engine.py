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
