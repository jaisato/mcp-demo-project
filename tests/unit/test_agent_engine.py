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


@pytest.mark.asyncio
async def test_agent_convert_document_falls_back_to_static_url_on_chat_rollback(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    async def mock_call_tool(name, args):
        if name == "convert_document":
            return {
                "id": "doc-conv-1",
                "filename": "doc-conv-1.html",
                "format": "html",
                "path": "/tmp/doc-conv-1.html",
                "size_bytes": 128,
            }
        raise ValueError(name)

    monkeypatch.setattr("app.services.agent_engine.call_tool", mock_call_tool)

    mock_db = AsyncMock()
    engine = AgentEngine(db=mock_db)

    mock_sess = MagicMock()
    mock_sess.id = "session-test-conv"
    engine.chat_repo.get_or_create_session = AsyncMock(return_value=mock_sess)

    # Document created successfully
    mock_doc = AsyncMock()
    mock_doc.id = "doc-uuid-1234"
    engine.doc_repo.create = AsyncMock(return_value=mock_doc)

    # But recording the assistant message raises an exception that triggers rollback and db loss
    engine.chat_repo.add_message = AsyncMock(side_effect=RuntimeError("Chat DB connection dropped"))

    res = await engine.run("convierte a html texto: Contenido de prueba")
    assert res.intent == "convert_document"
    # Should fall back to static file URL since DB was rolled back
    assert res.download_url == "/files/doc-conv-1.html"


@pytest.mark.asyncio
async def test_agent_audit_flow_falls_back_to_static_url_on_chat_rollback(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    from app.core.observability import AUDITS_TOTAL

    async def mock_call_tool(name, args):
        if name == "repo_health_audit":
            return {
                "full_name": "octocat/Hello-World",
                "stars": 100,
                "open_issues": 1,
                "health_score": 90.0,
                "grade": "A",
                "risks": [],
                "breakdown": {},
                "tech_stack": [],
                "summary": "Resumen audit",
            }
        elif name == "convert_document":
            return {
                "id": "doc-audit-1",
                "filename": "doc-audit-1.pdf",
                "format": "pdf",
                "path": "/tmp/doc-audit-1.pdf",
                "size_bytes": 256,
            }
        raise ValueError(name)

    monkeypatch.setattr("app.services.agent_engine.call_tool", mock_call_tool)

    val_before = AUDITS_TOTAL.labels(status="success")._value.get()
    mock_db = AsyncMock()
    engine = AgentEngine(db=mock_db)

    mock_sess = MagicMock()
    mock_sess.id = "session-test-audit"
    engine.chat_repo.get_or_create_session = AsyncMock(return_value=mock_sess)

    engine.audit_repo.create = AsyncMock()
    mock_doc = AsyncMock()
    mock_doc.id = "doc-uuid-5678"
    engine.doc_repo.create = AsyncMock(return_value=mock_doc)

    # Chat message failure triggers db rollback
    engine.chat_repo.add_message = AsyncMock(side_effect=RuntimeError("Chat DB write failure"))

    res = await engine.run("audita octocat/Hello-World")
    assert res.intent == "audit_and_report"
    # Verifies download_url was switched to static file URL
    assert res.download_url == "/files/doc-audit-1.pdf"
    # And the answer markdown link was also updated to the static URL
    assert "](/files/doc-audit-1.pdf)" in res.answer
    assert "doc-uuid-5678" not in res.answer

    val_after = AUDITS_TOTAL.labels(status="success")._value.get()
    assert val_after == val_before + 1


@pytest.mark.asyncio
async def test_agent_audit_flow_counts_only_single_status_when_convert_fails(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    from app.core.observability import AUDITS_TOTAL

    async def mock_call_tool(name, args):
        if name == "repo_health_audit":
            return {
                "full_name": "octocat/Hello-World",
                "stars": 100,
                "open_issues": 1,
                "health_score": 90.0,
                "grade": "A",
                "risks": [],
                "breakdown": {},
                "tech_stack": [],
                "summary": "Resumen audit",
            }
        elif name == "convert_document":
            raise RuntimeError("PDF rendering crashed")
        raise ValueError(name)

    monkeypatch.setattr("app.services.agent_engine.call_tool", mock_call_tool)

    success_before = AUDITS_TOTAL.labels(status="success")._value.get()
    failure_before = AUDITS_TOTAL.labels(status="failure")._value.get()

    mock_db = AsyncMock()
    engine = AgentEngine(db=mock_db)
    mock_sess = MagicMock()
    mock_sess.id = "session-audit-fail-convert"
    engine.chat_repo.get_or_create_session = AsyncMock(return_value=mock_sess)
    engine.chat_repo.add_message = AsyncMock()
    engine.audit_repo.create = AsyncMock()

    res = await engine.run("audita octocat/Hello-World")
    assert res.intent == "error"
    assert "error al generar el informe" in res.answer

    success_after = AUDITS_TOTAL.labels(status="success")._value.get()
    failure_after = AUDITS_TOTAL.labels(status="failure")._value.get()

    # Crucial: success incremented once, failure was NOT incremented (no double-counting)
    assert success_after == success_before + 1
    assert failure_after == failure_before

