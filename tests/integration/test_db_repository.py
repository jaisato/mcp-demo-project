import pytest

from app.db.repository import AuditRepository, ChatRepository, DocumentRepository


@pytest.mark.asyncio
async def test_audit_repository_crud(async_db):
    repo = AuditRepository(async_db)
    created = await repo.create(
        owner="test-owner",
        repo="test-repo",
        full_name="test-owner/test-repo",
        health_score=88.0,
        grade="A",
    )
    assert created.id is not None
    assert created.full_name == "test-owner/test-repo"

    fetched = await repo.get_by_id(created.id)
    assert fetched is not None
    assert fetched.health_score == 88.0

    recent = await repo.list_recent(limit=5)
    assert len(recent) >= 1
    assert any(a.id == created.id for a in recent)

    latest = await repo.get_latest_for_repo("test-owner", "test-repo")
    assert latest is not None
    assert latest.id == created.id


@pytest.mark.asyncio
async def test_document_repository_crud(async_db):
    repo = DocumentRepository(async_db)
    doc = await repo.create(
        filename="report-123.pdf",
        title="Report Test",
        target_format="pdf",
        file_path="/tmp/report-123.pdf",
        size_bytes=4096,
    )
    assert doc.id is not None
    assert doc.download_count == 0

    await repo.increment_download(doc)
    assert doc.download_count == 1

    await repo.increment_download(doc)
    assert doc.download_count == 2

    by_file = await repo.get_by_filename("report-123.pdf")
    assert by_file is not None
    assert by_file.id == doc.id
    assert by_file.download_count == 2

    await repo.delete(doc)
    deleted = await repo.get_by_id(doc.id)
    assert deleted is None


@pytest.mark.asyncio
async def test_chat_repository_crud(async_db):
    repo = ChatRepository(async_db)
    session = await repo.get_or_create_session(title="Nueva Sesion")
    assert session.id is not None

    msg = await repo.add_message(
        session_id=session.id,
        role="user",
        content="Hola",
        intent="help",
    )
    assert msg.id is not None

    messages = await repo.get_messages(session_id=session.id)
    assert len(messages) == 1
    assert messages[0].content == "Hola"
