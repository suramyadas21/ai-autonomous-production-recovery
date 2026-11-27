"""Abstract base repository pattern.

Each service implements repositories for its owned tables only.
Services must not access another service's tables directly.

See design.md §5.1, architecture-design.md §5.1.
"""

from __future__ import annotations

import uuid
from typing import Any, Generic, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """Generic async CRUD repository base.

    Subclasses specify the model type and add custom query methods.
    All methods operate within the provided session — the caller manages
    commit/rollback lifecycle.
    """

    def __init__(self, session: AsyncSession, model: type[ModelT]):
        self._session = session
        self._model = model

    async def get_by_id(self, entity_id: uuid.UUID) -> ModelT | None:
        """Get a single entity by primary key."""
        return await self._session.get(self._model, entity_id)

    async def create(self, **kwargs: Any) -> ModelT:
        """Create a new entity."""
        entity = self._model(**kwargs)
        self._session.add(entity)
        await self._session.flush()
        return entity

    async def update(self, entity: ModelT, **kwargs: Any) -> ModelT:
        """Update an existing entity's attributes."""
        for key, value in kwargs.items():
            setattr(entity, key, value)
        await self._session.flush()
        return entity

    async def delete(self, entity: ModelT) -> None:
        """Delete an entity."""
        await self._session.delete(entity)
        await self._session.flush()

    async def list_all(self, limit: int = 100, offset: int = 0) -> list[ModelT]:
        """List entities with pagination."""
        result = await self._session.execute(
            select(self._model).limit(limit).offset(offset)
        )
        return list(result.scalars().all())
