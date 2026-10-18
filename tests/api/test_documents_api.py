from fastapi.testclient import TestClient

from app.main import app


def test_documents_api_crud(tmp_path, monkeypatch):
    test_file = tmp_path / "test-file.html"
    test_file.write_text("<h1>Test Document</h1>", encoding="utf-8")

    async def mock_call_tool(name, args):
        return {
            "id": "doc-xyz",
            "filename": "test-file.html",
            "format": "html",
            "path": str(test_file),
            "size_bytes": test_file.stat().st_size,
        }

    monkeypatch.setattr("app.api.v1.documents.call_tool", mock_call_tool)
    monkeypatch.setattr("app.config.settings.APP_OUTPUT_DIR", tmp_path)

    client = TestClient(app)
    conv_resp = client.post(
        "/api/v1/documents/convert",
        json={"text": "# Demo Document", "target_format": "html", "title": "Demo Document"},
    )
    assert conv_resp.status_code == 200
    data = conv_resp.json()
    doc_id = data["document_id"]

    # List
    list_resp = client.get("/api/v1/documents")
    assert list_resp.status_code == 200
    assert any(d["id"] == doc_id for d in list_resp.json())

    # Download by ID
    down_resp = client.get(f"/api/v1/documents/{doc_id}/download")
    assert down_resp.status_code == 200
    assert "Test Document" in down_resp.text

    # Download by filename
    down_name_resp = client.get("/api/v1/documents/by-filename/test-file.html/download")
    assert down_name_resp.status_code == 200

    # Delete
    del_resp = client.delete(f"/api/v1/documents/{doc_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["status"] == "deleted"


def test_delete_document_fails_when_stage_fails(tmp_path, monkeypatch):
    test_file = tmp_path / "locked-file.html"
    test_file.write_text("<h1>Locked</h1>", encoding="utf-8")

    async def mock_call_tool(name, args):
        return {
            "id": "doc-locked",
            "filename": "locked-file.html",
            "format": "html",
            "path": str(test_file),
            "size_bytes": test_file.stat().st_size,
        }

    monkeypatch.setattr("app.api.v1.documents.call_tool", mock_call_tool)
    monkeypatch.setattr("app.config.settings.APP_OUTPUT_DIR", tmp_path)

    client = TestClient(app)
    conv_resp = client.post(
        "/api/v1/documents/convert",
        json={"text": "# Locked Document", "target_format": "html", "title": "Locked Document"},
    )
    assert conv_resp.status_code == 200
    doc_id = conv_resp.json()["document_id"]

    # Mock rename to fail on initial staging
    def failing_rename(self, target):
        raise PermissionError("Access denied: file is locked or read-only")

    monkeypatch.setattr("pathlib.Path.rename", failing_rename)

    del_resp = client.delete(f"/api/v1/documents/{doc_id}")
    assert del_resp.status_code == 500
    assert "No se pudo preparar la eliminacion del archivo fisico" in del_resp.json()["detail"]

    # Verify document is still present in listing and file still exists
    list_resp = client.get("/api/v1/documents")
    assert any(d["id"] == doc_id for d in list_resp.json())
    assert test_file.exists()


def test_delete_document_restores_file_when_db_fails(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    from app.db.repository import DocumentRepository

    test_file = tmp_path / "restore-file.html"
    test_file.write_text("<h1>Restore Me</h1>", encoding="utf-8")

    async def mock_call_tool(name, args):
        return {
            "id": "doc-restore",
            "filename": "restore-file.html",
            "format": "html",
            "path": str(test_file),
            "size_bytes": test_file.stat().st_size,
        }

    monkeypatch.setattr("app.api.v1.documents.call_tool", mock_call_tool)
    monkeypatch.setattr("app.config.settings.APP_OUTPUT_DIR", tmp_path)

    client = TestClient(app)
    conv_resp = client.post(
        "/api/v1/documents/convert",
        json={"text": "# Restore Document", "target_format": "html", "title": "Restore Document"},
    )
    assert conv_resp.status_code == 200
    doc_id = conv_resp.json()["document_id"]

    # Mock repo.delete to fail
    monkeypatch.setattr(DocumentRepository, "delete", AsyncMock(side_effect=RuntimeError("DB delete failed")))

    del_resp = client.delete(f"/api/v1/documents/{doc_id}")
    assert del_resp.status_code == 500
    assert "Error al eliminar documento en base de datos" in del_resp.json()["detail"]

    # Crucial assertion: the file was restored and exists at test_file
    assert test_file.exists()
    assert test_file.read_text(encoding="utf-8") == "<h1>Restore Me</h1>"
    # Document still in listing
    list_resp = client.get("/api/v1/documents")
    assert any(d["id"] == doc_id for d in list_resp.json())


def test_convert_document_removes_file_when_db_fails(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    from app.db.repository import DocumentRepository

    test_file = tmp_path / "temp-to-delete.pdf"
    test_file.write_bytes(b"%PDF-1.4 test content")

    async def mock_call_tool(name, args):
        return {
            "id": "doc-cleanup",
            "filename": "temp-to-delete.pdf",
            "format": "pdf",
            "path": str(test_file),
            "size_bytes": len(b"%PDF-1.4 test content"),
        }

    monkeypatch.setattr("app.api.v1.documents.call_tool", mock_call_tool)
    monkeypatch.setattr(DocumentRepository, "create", AsyncMock(side_effect=RuntimeError("DB write failure")))

    client = TestClient(app)
    resp = client.post(
        "/api/v1/documents/convert",
        json={"text": "Fail test", "target_format": "pdf", "title": "Fail Test"},
    )
    assert resp.status_code == 500
    assert not test_file.exists()
