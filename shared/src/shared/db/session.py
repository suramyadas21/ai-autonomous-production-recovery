"""Async database session management.

Each service creates its own session factory using these utilities.
Connection pooling and transaction management are handled here.

See design.md §5.1, architecture-design.md §5.5, §7.5.
"""

from __future__ import annotations

from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool, StaticPool

from shared.config import DatabaseSettings


def create_engine(db_settings: DatabaseSettings, **kwargs) -> AsyncEngine:
    """Create an async engine with PostgreSQL pool settings from config.

    Use this for PostgreSQL connections (the production default).
    """
    return create_async_engine(
        db_settings.async_url,
        pool_size=db_settings.pool_size,
        max_overflow=db_settings.max_overflow,
        echo=db_settings.echo,
        **kwargs,
    )


def create_engine_from_url(url: str, echo: bool = False) -> AsyncEngine:
    """Create an async engine from an explicit URL.

    Handles both PostgreSQL and SQLite correctly:
    - SQLite (aiosqlite): uses StaticPool (single connection, in-process)
      and check_same_thread=False, which are required for async SQLite.
      pool_size and max_overflow are not passed — SQLite does not support them.
    - PostgreSQL (asyncpg): uses the default NullPool for one-off connections.

    Use this when DATABASE_URL is set (e.g. for local SQLite demo).
    """
    if url.startswith("sqlite"):
        return create_async_engine(
            url,
            echo=echo,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    # For any other URL (e.g. postgresql+asyncpg from DATABASE_URL override)
    return create_async_engine(url, echo=echo, poolclass=NullPool)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create a session factory bound to the given engine."""
    return async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


async def get_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession, None]:
    """Dependency for FastAPI: yield a database session.

    Usage in a service::

        engine = create_engine(settings.db)
        SessionFactory = create_session_factory(engine)

        @app.get("/")
        async def endpoint(session: AsyncSession = Depends(lambda: get_session(SessionFactory))):
            ...
    """
    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
