from fastapi.testclient import TestClient

from app.main import app


def test_audits_api_flow(monkeypatch, tmp_path):
    async def mock_call_tool(name, args):
        if name == "repo_health_audit":
            owner = args["owner"]
            repo = args["repo"]
            return {
                "full_name": f"{owner}/{repo}",
                "stars": 120,
                "open_issues": 3,
                "health_score": 85.5,
                "grade": "A",
                "breakdown": {
                    "community_score": 20.0,
                    "activity_score": 22.0,
                    "maintenance_score": 23.5,
                    "code_hygiene_score": 20.0,
                },
                "risks": [],
                "tech_stack": [{"category": "container", "name": "Docker", "file_evidence": "Dockerfile"}],
                "summary": "# Resumen Auditoria\n\nTodo excelente.",
            }
        elif name == "convert_document":
            return {
                "id": "audit-doc-123",
                "filename": "audit-doc-123.pdf",
                "format": "pdf",
                "path": str(tmp_path / "audit-doc-123.pdf"),
                "size_bytes": 1024,
            }
        raise ValueError(f"Tool no esperada: {name}")

    monkeypatch.setattr("app.api.v1.audits.call_tool", mock_call_tool)

    client = TestClient(app)
    resp = client.post(
        "/api/v1/audits",
        json={
            "owner": "octocat",
            "repo": "Hello-World",
            "generate_document": True,
            "document_format": "pdf",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["owner"] == "octocat"
    assert data["health_score"] == 85.5
    assert data["grade"] == "A"
    assert data["download_url"].startswith("/api/v1/documents/")
    assert data["download_url"].endswith("/download")
    audit_id = data["audit_id"]

    # List audits
    list_resp = client.get("/api/v1/audits")
    assert list_resp.status_code == 200
    matching = [a for a in list_resp.json() if a["id"] == audit_id]
    assert len(matching) == 1
    assert matching[0]["stars"] == 120
    assert matching[0]["open_issues"] == 3

    # Get audit detail
    detail_resp = client.get(f"/api/v1/audits/{audit_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["full_name"] == "octocat/Hello-World"


def test_create_audit_cleans_up_file_on_db_error(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock

    from app.db.repository import DocumentRepository

    report_file = tmp_path / "audit-fail-report.pdf"
    report_file.write_bytes(b"%PDF-1.4 report data")

    async def mock_call_tool(name, args):
        if name == "repo_health_audit":
            return {
                "full_name": "octocat/Hello-World",
                "stars": 120,
                "open_issues": 3,
                "health_score": 85.5,
                "grade": "A",
                "summary": "Resumen",
            }
        elif name == "convert_document":
            return {
                "id": "audit-doc-fail",
                "filename": "audit-fail-report.pdf",
                "format": "pdf",
                "path": str(report_file),
                "size_bytes": len(b"%PDF-1.4 report data"),
            }
        raise ValueError(f"Tool no esperada: {name}")

    monkeypatch.setattr("app.api.v1.audits.call_tool", mock_call_tool)
    monkeypatch.setattr(DocumentRepository, "create", AsyncMock(side_effect=RuntimeError("Doc DB failure")))

    client = TestClient(app)
    resp = client.post(
        "/api/v1/audits",
        json={"owner": "octocat", "repo": "Hello-World", "generate_document": True},
    )
    assert resp.status_code == 500
    assert not report_file.exists()
    # El texto de la excepcion de BD (SQL, parametros, host) no llega al cliente.
    assert "Doc DB failure" not in resp.text


def test_create_audit_records_failure_metric(monkeypatch):
    from app.core.exceptions import McpToolError
    from app.core.observability import AUDITS_TOTAL

    async def mock_call_tool_failing(name, args):
        raise McpToolError("GitHub API completely down")

    monkeypatch.setattr("app.api.v1.audits.call_tool", mock_call_tool_failing)

    val_before = AUDITS_TOTAL.labels(status="failure")._value.get()
    client = TestClient(app)
    resp = client.post(
        "/api/v1/audits",
        json={"owner": "octocat", "repo": "Hello-World", "generate_document": False},
    )
    assert resp.status_code == 502
    val_after = AUDITS_TOTAL.labels(status="failure")._value.get()
    assert val_after == val_before + 1


def test_create_audit_cleans_up_file_when_db_rollback_itself_fails(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db.repository import DocumentRepository

    report_file = tmp_path / "audit-rollback-fail.pdf"
    report_file.write_bytes(b"%PDF-1.4 report data")

    async def mock_call_tool(name, args):
        if name == "repo_health_audit":
            return {
                "full_name": "octocat/Hello-World",
                "stars": 120,
                "open_issues": 3,
                "health_score": 85.5,
                "grade": "A",
                "summary": "Resumen",
            }
        elif name == "convert_document":
            return {
                "id": "audit-doc-fail-rb",
                "filename": "audit-rollback-fail.pdf",
                "format": "pdf",
                "path": str(report_file),
                "size_bytes": len(b"%PDF-1.4 report data"),
            }
        raise ValueError(f"Tool no esperada: {name}")

    monkeypatch.setattr("app.api.v1.audits.call_tool", mock_call_tool)
    monkeypatch.setattr(DocumentRepository, "create", AsyncMock(side_effect=RuntimeError("Doc DB failure")))

    rollback_called = False
    orig_rollback = AsyncSession.rollback

    async def one_time_failing_rollback(self):
        nonlocal rollback_called
        if not rollback_called:
            rollback_called = True
            raise ConnectionResetError("Broken database socket during rollback")
        return await orig_rollback(self)

    monkeypatch.setattr(AsyncSession, "rollback", one_time_failing_rollback)

    client = TestClient(app)
    resp = client.post(
        "/api/v1/audits",
        json={"owner": "octocat", "repo": "Hello-World", "generate_document": True},
    )
    assert resp.status_code == 500
    # Crucial assertion: the file was unlinked despite rollback raising
    assert not report_file.exists()


def test_create_audit_preserves_convert_document_mcp_error(monkeypatch):
    from app.core.exceptions import McpToolError

    async def mock_call_tool(name, args):
        if name == "repo_health_audit":
            return {
                "full_name": "octocat/Hello-World",
                "stars": 120,
                "open_issues": 3,
                "health_score": 85.5,
                "grade": "A",
                "summary": "Resumen",
            }
        elif name == "convert_document":
            raise McpToolError("MCP converter service unavailable")
        raise ValueError(f"Tool no esperada: {name}")

    monkeypatch.setattr("app.api.v1.audits.call_tool", mock_call_tool)

    client = TestClient(app)
    resp = client.post(
        "/api/v1/audits",
        json={"owner": "octocat", "repo": "Hello-World", "generate_document": True},
    )
    # Typed MCP error should surface as 502 via exception handler, not 500 database error
    assert resp.status_code == 502
    assert "MCP converter service unavailable" in resp.json()["detail"]


