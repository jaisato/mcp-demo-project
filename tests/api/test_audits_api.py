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
