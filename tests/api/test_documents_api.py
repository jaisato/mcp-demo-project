from pathlib import Path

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
    assert "Access denied" not in del_resp.text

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
    # El texto de la excepcion de la BD va al log, no a la respuesta.
    assert "DB delete failed" not in del_resp.text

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
    assert resp.json()["detail"] == "Error al registrar documento en base de datos"
    assert "DB write failure" not in resp.text
    assert not test_file.exists()


def test_delete_document_restores_file_when_db_rollback_itself_fails(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    from app.db.repository import DocumentRepository

    test_file = tmp_path / "rollback-fail-file.html"
    test_file.write_text("<h1>Survive Rollback Failure</h1>", encoding="utf-8")

    async def mock_call_tool(name, args):
        return {
            "id": "doc-rollback-fail",
            "filename": "rollback-fail-file.html",
            "format": "html",
            "path": str(test_file),
            "size_bytes": test_file.stat().st_size,
        }

    monkeypatch.setattr("app.api.v1.documents.call_tool", mock_call_tool)
    monkeypatch.setattr("app.config.settings.APP_OUTPUT_DIR", tmp_path)

    client = TestClient(app)
    conv_resp = client.post(
        "/api/v1/documents/convert",
        json={"text": "# Survive Rollback", "target_format": "html", "title": "Survive Rollback"},
    )
    assert conv_resp.status_code == 200
    doc_id = conv_resp.json()["document_id"]

    # Delete fails AND rollback raises ConnectionResetError inside route handler
    monkeypatch.setattr(DocumentRepository, "delete", AsyncMock(side_effect=RuntimeError("DB disconnected")))
    from sqlalchemy.ext.asyncio import AsyncSession

    rollback_called = False
    orig_rollback = AsyncSession.rollback

    async def one_time_failing_rollback(self):
        nonlocal rollback_called
        if not rollback_called:
            rollback_called = True
            raise ConnectionResetError("Socket broken")
        return await orig_rollback(self)

    monkeypatch.setattr(AsyncSession, "rollback", one_time_failing_rollback)

    del_resp = client.delete(f"/api/v1/documents/{doc_id}")
    assert del_resp.status_code == 500
    assert "Error al eliminar documento en base de datos" in del_resp.json()["detail"]

    # The file MUST still be restored to test_file despite rollback raising
    assert test_file.exists()
    assert test_file.read_text(encoding="utf-8") == "<h1>Survive Rollback Failure</h1>"


def test_delete_document_surfaces_unlink_failure(tmp_path, monkeypatch):
    test_file = tmp_path / "unlink-fail-file.html"
    test_file.write_text("<h1>Unlink Fail</h1>", encoding="utf-8")

    async def mock_call_tool(name, args):
        return {
            "id": "doc-unlink-fail",
            "filename": "unlink-fail-file.html",
            "format": "html",
            "path": str(test_file),
            "size_bytes": test_file.stat().st_size,
        }

    monkeypatch.setattr("app.api.v1.documents.call_tool", mock_call_tool)
    monkeypatch.setattr("app.config.settings.APP_OUTPUT_DIR", tmp_path)

    client = TestClient(app)
    conv_resp = client.post(
        "/api/v1/documents/convert",
        json={"text": "# Unlink Fail", "target_format": "html", "title": "Unlink Fail"},
    )
    assert conv_resp.status_code == 200
    doc_id = conv_resp.json()["document_id"]

    orig_unlink = Path.unlink

    def failing_unlink_on_deleting(self, *args, **kwargs):
        if ".deleting" in self.name:
            raise OSError("Antivirus lock prevents deletion")
        return orig_unlink(self, *args, **kwargs)

    monkeypatch.setattr("pathlib.Path.unlink", failing_unlink_on_deleting)

    del_resp = client.delete(f"/api/v1/documents/{doc_id}")
    assert del_resp.status_code == 500
    assert "fallo la eliminacion del archivo fisico" in del_resp.json()["detail"]


def test_delete_document_surfaces_restore_failure(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    from app.db.repository import DocumentRepository

    test_file = tmp_path / "restore-fail-file.html"
    test_file.write_text("<h1>Restore Fail</h1>", encoding="utf-8")

    async def mock_call_tool(name, args):
        return {
            "id": "doc-restore-fail",
            "filename": "restore-fail-file.html",
            "format": "html",
            "path": str(test_file),
            "size_bytes": test_file.stat().st_size,
        }

    monkeypatch.setattr("app.api.v1.documents.call_tool", mock_call_tool)
    monkeypatch.setattr("app.config.settings.APP_OUTPUT_DIR", tmp_path)

    client = TestClient(app)
    conv_resp = client.post(
        "/api/v1/documents/convert",
        json={"text": "# Restore Fail", "target_format": "html", "title": "Restore Fail"},
    )
    assert conv_resp.status_code == 200
    doc_id = conv_resp.json()["document_id"]

    # Mock repo.delete to fail
    monkeypatch.setattr(DocumentRepository, "delete", AsyncMock(side_effect=RuntimeError("DB delete failed")))

    orig_rename = Path.rename

    def failing_rename_back(self, target, *args, **kwargs):
        if ".deleting" in self.name:
            raise OSError("Original destination is locked or collision occurs")
        return orig_rename(self, target, *args, **kwargs)

    monkeypatch.setattr("pathlib.Path.rename", failing_rename_back)

    del_resp = client.delete(f"/api/v1/documents/{doc_id}")
    assert del_resp.status_code == 500
    detail = del_resp.json()["detail"]
    assert "Error al eliminar documento en base de datos" in detail
    assert "fallo la restauracion del archivo" in detail
    assert ".deleting" in detail


