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


def test_delete_document_fails_when_unlink_fails(tmp_path, monkeypatch):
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

    # Mock unlink to fail with PermissionError / OSError
    def failing_unlink(self):
        raise PermissionError("Access denied: file is locked or read-only")

    monkeypatch.setattr("pathlib.Path.unlink", failing_unlink)

    del_resp = client.delete(f"/api/v1/documents/{doc_id}")
    assert del_resp.status_code == 500
    assert "No se pudo eliminar el archivo físico" in del_resp.json()["detail"]

    # Verify document is still present in listing
    list_resp = client.get("/api/v1/documents")
    assert any(d["id"] == doc_id for d in list_resp.json())

