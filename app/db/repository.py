from __future__ import annotations

from typing import Any

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditModel, ChatMessageModel, ChatSessionModel, DocumentModel


class AuditRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, **kwargs: Any) -> AuditModel:
        audit = AuditModel(**kwargs)
        self.session.add(audit)
        await self.session.flush()
        return audit

    async def get_by_id(self, audit_id: str) -> AuditModel | None:
        result = await self.session.execute(select(AuditModel).where(AuditModel.id == audit_id))
        return result.scalar_one_or_none()

    async def list_recent(self, limit: int = 20, offset: int = 0) -> list[AuditModel]:
        query = select(AuditModel).order_by(desc(AuditModel.created_at)).limit(limit).offset(offset)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_latest_for_repo(self, owner: str, repo: str) -> AuditModel | None:
        query = (
            select(AuditModel)
            .where(AuditModel.owner == owner, AuditModel.repo == repo)
            .order_by(desc(AuditModel.created_at))
            .limit(1)
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()


class DocumentRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, **kwargs: Any) -> DocumentModel:
        doc = DocumentModel(**kwargs)
        self.session.add(doc)
        await self.session.flush()
        return doc

    async def get_by_id(self, doc_id: str) -> DocumentModel | None:
        result = await self.session.execute(select(DocumentModel).where(DocumentModel.id == doc_id))
        return result.scalar_one_or_none()

    async def get_by_filename(self, filename: str) -> DocumentModel | None:
        result = await self.session.execute(select(DocumentModel).where(DocumentModel.filename == filename))
        return result.scalar_one_or_none()

    async def list_recent(self, limit: int = 50, offset: int = 0) -> list[DocumentModel]:
        query = select(DocumentModel).order_by(desc(DocumentModel.created_at)).limit(limit).offset(offset)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def increment_download(self, doc: DocumentModel) -> None:
        stmt = (
            update(DocumentModel)
            .where(DocumentModel.id == doc.id)
            .values(download_count=DocumentModel.download_count + 1)
            .returning(DocumentModel.download_count)
        )
        result = await self.session.execute(stmt)
        new_count = result.scalar_one_or_none()
        if new_count is not None:
            doc.download_count = new_count
        else:
            doc.download_count += 1
        await self.session.flush()

    async def delete(self, doc: DocumentModel) -> None:
        await self.session.delete(doc)
        await self.session.flush()


class ChatRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_or_create_session(
        self, session_id: str | None = None, title: str = "Conversacion"
    ) -> ChatSessionModel:
        if session_id:
            result = await self.session.execute(select(ChatSessionModel).where(ChatSessionModel.id == session_id))
            session = result.scalar_one_or_none()
            if session:
                return session
        session = ChatSessionModel(title=title)
        self.session.add(session)
        await self.session.flush()
        return session

    async def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        intent: str | None = None,
        tool_trace: list | None = None,
    ) -> ChatMessageModel:
        msg = ChatMessageModel(
            session_id=session_id,
            role=role,
            content=content,
            intent=intent,
            tool_trace=tool_trace or [],
        )
        self.session.add(msg)
        await self.session.flush()
        return msg

    async def get_messages(self, session_id: str, limit: int = 20) -> list[ChatMessageModel]:
        """Los ultimos ``limit`` mensajes de la sesion, del mas antiguo al mas reciente.

        Se eligen por orden descendente y se devuelven al reves: con orden ascendente y LIMIT
        salian los primeros, y una vez pasado el limite el historial no mostraba ningun
        mensaje nuevo.
        """
        query = (
            select(ChatMessageModel)
            .where(ChatMessageModel.session_id == session_id)
            .order_by(ChatMessageModel.created_at.desc())
            .limit(limit)
        )
        result = await self.session.execute(query)
        return list(reversed(result.scalars().all()))
