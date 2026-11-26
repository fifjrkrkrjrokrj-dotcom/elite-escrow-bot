import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.engine import create_db_engine, create_session_factory, init_db


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    engine = create_db_engine("sqlite+aiosqlite:///:memory:")
    await init_db(engine)
    factory = create_session_factory(engine)
    async with factory() as db_session:
        yield db_session
    await engine.dispose()
