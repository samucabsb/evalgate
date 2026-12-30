"""Shared fixtures for real PostgreSQL integration tests."""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from evalgate.infrastructure.db.models import Base
from evalgate.infrastructure.db.session import create_async_db_engine, create_session_factory

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


@pytest.fixture
def database_url() -> str:
    url = os.getenv("EVALGATE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("EVALGATE_TEST_DATABASE_URL not set; skipping PostgreSQL integration test")
    return url


@pytest.fixture
async def db_engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_db_engine(database_url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    factory = create_session_factory(db_engine)
    async with factory() as session:
        async with session.begin():
            for table in reversed(Base.metadata.sorted_tables):
                await session.execute(table.delete())
        yield session
        await session.rollback()
