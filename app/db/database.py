import asyncio
import logging
from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    pool_size=settings.DATABASE_POOL_SIZE if "sqlite" not in settings.DATABASE_URL else 5,
    max_overflow=settings.DATABASE_MAX_OVERFLOW if "sqlite" not in settings.DATABASE_URL else 0,
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

_db_initialized: bool = False
_init_lock = asyncio.Lock()


async def init_db() -> None:
    """Crea las tablas en la base de datos si no existen."""
    global _db_initialized
    async with _init_lock:
        if _db_initialized:
            return
        async with engine.begin() as conn:
            from app.db import models  # noqa: F401

            await conn.run_sync(Base.metadata.create_all)
        _db_initialized = True
        logger.info("Base de datos inicializada correctamente.")


async def ensure_db_initialized() -> None:
    """Garantiza que el esquema este inicializado antes de ejecutar consultas."""
    if not _db_initialized:
        await init_db()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependency para inyectar la sesion de BD en FastAPI."""
    if not _db_initialized:
        try:
            await ensure_db_initialized()
        except Exception as exc:
            logger.error(f"Error al reintentar inicializacion de esquema de BD: {exc}")
            raise

    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_optional_db() -> AsyncGenerator[AsyncSession | None, None]:
    """Dependency para inyectar una sesion de BD si esta disponible, o None en caso de fallo."""
    if not _db_initialized:
        try:
            await ensure_db_initialized()
        except Exception as exc:
            logger.warning(f"Base de datos no disponible para operacion opcional (init): {exc}")
            yield None
            return

    yielded = False
    try:
        async with async_session_factory() as session:
            await session.execute(text("SELECT 1"))
            yielded = True
            try:
                yield session
                try:
                    await session.commit()
                except Exception as commit_exc:
                    logger.warning(f"Error al hacer commit en sesion opcional: {commit_exc}")
                    await session.rollback()
            except Exception:
                await session.rollback()
                raise
    except Exception as exc:
        if not yielded:
            logger.warning(f"Base de datos no disponible para operacion opcional (session probe): {exc}")
            yield None
        else:
            raise



