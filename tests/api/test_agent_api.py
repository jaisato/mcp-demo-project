from fastapi.testclient import TestClient

from app.main import app


def test_agent_api_chat(monkeypatch, tmp_path):
    async def mock_call_tool(name, args):
        if name == "repo_health_audit":
            owner = args["owner"]
            repo = args["repo"]
            return {
                "full_name": f"{owner}/{repo}",
                "health_score": 90.0,
                "grade": "A+",
                "breakdown": {},
                "risks": [],
                "tech_stack": [],
                "summary": "# Informe Audit\n\nTodo perfecto.",
            }
        elif name == "convert_document":
            return {
                "id": "agent-doc-abc",
                "filename": "agent-doc-abc.pdf",
                "format": "pdf",
                "path": str(tmp_path / "agent-doc-abc.pdf"),
                "size_bytes": 2048,
            }
        raise ValueError(f"Tool inesperada: {name}")

    monkeypatch.setattr("app.services.agent_engine.call_tool", mock_call_tool)

    client = TestClient(app)
    resp = client.post(
        "/api/v1/agent/chat",
        json={"message": "Audita octocat/Hello-World y genera informe en pdf"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["intent"] == "audit_and_report"
    assert "octocat/Hello-World" in data["answer"]
    assert data["download_url"].startswith("/api/v1/documents/")
    assert data["download_url"].endswith("/download")
    assert len(data["tool_trace"]) >= 2

    # Verify session history
    sess_id = data["session_id"]
    history_resp = client.get(f"/api/v1/agent/sessions/{sess_id}/messages")
    assert history_resp.status_code == 200
    msgs = history_resp.json()
    assert len(msgs) >= 2
    assert msgs[0]["role"] == "user"
    assert msgs[1]["role"] == "assistant"

    from app.core.observability import AGENT_RUNS
    sample_val = AGENT_RUNS.labels("audit_and_report")._value.get()
    assert sample_val >= 1

