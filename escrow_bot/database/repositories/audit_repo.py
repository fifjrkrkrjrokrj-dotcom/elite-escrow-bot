from typing import Any, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import AuditLog


class AuditRepository:
    """Immutable audit log repository."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def log(
        self,
        actor_id: Optional[int],
        action: str,
        target_type: Optional[str] = None,
        target_id: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> AuditLog:
        entry = AuditLog(
            actor_id=actor_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            metadata_json=metadata,
        )
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def list_recent(
        self, actor_id: Optional[int] = None, limit: int = 25
    ) -> Sequence[AuditLog]:
        stmt = select(AuditLog)
        if actor_id is not None:
            stmt = stmt.where(AuditLog.actor_id == actor_id)
        stmt = stmt.order_by(AuditLog.created_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return result.scalars().all()
