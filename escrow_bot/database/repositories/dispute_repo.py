from datetime import datetime, timezone
from typing import Any, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from escrow_bot.database.models import Dispute, DisputeStatus


class DisputeRepository:
    """Data access layer for Dispute records."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, dispute: Dispute) -> Dispute:
        self.session.add(dispute)
        await self.session.flush()
        return dispute

    async def get_by_id(self, dispute_id: int) -> Optional[Dispute]:
        stmt = select(Dispute).options(selectinload(Dispute.deal)).where(Dispute.id == dispute_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_active_by_deal(self, deal_id: int) -> Optional[Dispute]:
        stmt = (
            select(Dispute)
            .where(
                Dispute.deal_id == deal_id,
                Dispute.status != DisputeStatus.RESOLVED,
            )
            .order_by(Dispute.created_at.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def add_evidence(self, dispute_id: int, item: dict[str, Any]) -> Optional[Dispute]:
        dispute = await self.get_by_id(dispute_id)
        if not dispute:
            return None
        items = list(dispute.evidence_items or [])
        items.append(item)
        dispute.evidence_items = items
        await self.session.flush()
        return dispute

    async def resolve(
        self, dispute_id: int, resolved_by_id: int, resolution_note: str
    ) -> Optional[Dispute]:
        dispute = await self.get_by_id(dispute_id)
        if not dispute:
            return None
        dispute.status = DisputeStatus.RESOLVED
        dispute.resolved_by_id = resolved_by_id
        dispute.resolution_note = resolution_note
        dispute.resolved_at = datetime.now(timezone.utc)
        await self.session.flush()
        return dispute

    async def list_open(self, limit: int = 20) -> Sequence[Dispute]:
        stmt = (
            select(Dispute)
            .options(selectinload(Dispute.deal))
            .where(Dispute.status != DisputeStatus.RESOLVED)
            .order_by(Dispute.created_at.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return result.scalars().all()
