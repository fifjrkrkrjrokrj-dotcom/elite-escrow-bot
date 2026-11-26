from datetime import datetime, timezone
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import Broadcast


class BroadcastRepository:
    """Data access layer for Broadcast records."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, broadcast: Broadcast) -> Broadcast:
        self.session.add(broadcast)
        await self.session.flush()
        return broadcast

    async def get_by_id(self, broadcast_id: int) -> Optional[Broadcast]:
        return await self.session.get(Broadcast, broadcast_id)

    async def mark_completed(
        self,
        broadcast_id: int,
        sent_count: int,
        failed_count: int,
        blocked_count: int,
        status: str = "completed",
    ) -> None:
        record = await self.get_by_id(broadcast_id)
        if record:
            record.sent_count = sent_count
            record.failed_count = failed_count
            record.blocked_count = blocked_count
            record.status = status
            record.completed_at = datetime.now(timezone.utc)
            await self.session.flush()

    async def list_recent(self, limit: int = 10) -> Sequence[Broadcast]:
        stmt = select(Broadcast).order_by(Broadcast.created_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return result.scalars().all()
