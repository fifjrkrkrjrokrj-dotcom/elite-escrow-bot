from sqlalchemy.ext.asyncio import (
    AsyncAttrs,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(AsyncAttrs, DeclarativeBase):
    """Base declarative class for all SQLAlchemy models."""


def create_db_engine(database_url: str, echo: bool = False) -> AsyncEngine:
    """Create an async SQLAlchemy engine."""
    connect_args = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    return create_async_engine(
        database_url,
        echo=echo,
        pool_pre_ping=True,
        connect_args=connect_args,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session maker bound to the given engine."""
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def init_db(engine: AsyncEngine) -> None:
    """Create all tables and ensure new Deal room columns exist on existing SQLite/Postgres DBs."""
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        new_cols = [
            ("escrow_room_chat_id", "BIGINT"),
            ("escrow_invite_link", "VARCHAR(256)"),
            ("room_buyer_confirmed", "BOOLEAN NOT NULL DEFAULT 0"),
            ("room_seller_confirmed", "BOOLEAN NOT NULL DEFAULT 0"),
        ]
        for col_name, col_type in new_cols:
            try:
                await conn.execute(text(f"ALTER TABLE deals ADD COLUMN {col_name} {col_type}"))
            except Exception:
                pass
