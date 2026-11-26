from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import BotConfig


class ConfigRepository:
    """Data access layer for dynamic BotConfig settings."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, key: str, default: Any = None) -> Any:
        row = await self.session.get(BotConfig, key)
        return row.value if row is not None else default

    async def set(self, key: str, value: Any, updated_by: Optional[int] = None) -> BotConfig:
        row = await self.session.get(BotConfig, key)
        if row:
            row.value = value
            row.updated_by = updated_by
        else:
            row = BotConfig(key=key, value=value, updated_by=updated_by)
            self.session.add(row)
        await self.session.flush()
        return row

    async def get_all(self) -> dict[str, Any]:
        result = await self.session.execute(select(BotConfig))
        return {row.key: row.value for row in result.scalars().all()}
