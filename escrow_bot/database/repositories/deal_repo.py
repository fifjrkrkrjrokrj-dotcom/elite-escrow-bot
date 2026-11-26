from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from escrow_bot.database.models import Deal, DealLog, DealStatus


class DealRepository:
    """Data access layer for Deal and DealLog entities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, deal_id: int) -> Optional[Deal]:
        stmt = (
            select(Deal)
            .options(selectinload(Deal.logs), selectinload(Deal.disputes))
            .where(Deal.id == deal_id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_code(self, deal_code: str) -> Optional[Deal]:
        stmt = (
            select(Deal)
            .options(selectinload(Deal.logs), selectinload(Deal.disputes))
            .where(func.upper(Deal.deal_code) == deal_code.strip().upper())
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_deal(self, deal: Deal) -> Deal:
        self.session.add(deal)
        await self.session.flush()
        return deal

    async def add_log(
        self,
        deal_id: int,
        actor_id: Optional[int],
        action: str,
        from_status: Optional[str] = None,
        to_status: Optional[str] = None,
        details: Optional[str] = None,
    ) -> DealLog:
        log = DealLog(
            deal_id=deal_id,
            actor_id=actor_id,
            action=action,
            from_status=from_status,
            to_status=to_status,
            details=details,
        )
        self.session.add(log)
        await self.session.flush()
        return log

    async def atomic_claim_deal(self, deal_id: int, admin_id: int) -> bool:
        """Atomically assign a deal to an admin only if it is currently unassigned and waiting."""
        now = datetime.now(timezone.utc)
        stmt = (
            update(Deal)
            .where(
                Deal.id == deal_id,
                Deal.assigned_admin_id.is_(None),
                Deal.status == DealStatus.WAITING_FOR_ADMIN,
            )
            .values(
                assigned_admin_id=admin_id,
                assigned_at=now,
                status=DealStatus.ASSIGNED,
                updated_at=now,
                version=Deal.version + 1,
            )
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return (result.rowcount or 0) == 1

    async def list_user_deals(
        self,
        user_id: int,
        statuses: Optional[Sequence[DealStatus]] = None,
        offset: int = 0,
        limit: int = 10,
    ) -> Sequence[Deal]:
        stmt = select(Deal).where(
            or_(Deal.buyer_id == user_id, Deal.seller_id == user_id, Deal.initiator_id == user_id)
        )
        if statuses:
            stmt = stmt.where(Deal.status.in_(statuses))
        stmt = stmt.order_by(Deal.updated_at.desc()).offset(offset).limit(limit)
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def count_user_deals(
        self, user_id: int, statuses: Optional[Sequence[DealStatus]] = None
    ) -> int:
        stmt = select(func.count(Deal.id)).where(
            or_(Deal.buyer_id == user_id, Deal.seller_id == user_id, Deal.initiator_id == user_id)
        )
        if statuses:
            stmt = stmt.where(Deal.status.in_(statuses))
        result = await self.session.execute(stmt)
        return int(result.scalar_one())

    async def list_deals(
        self,
        statuses: Optional[Sequence[DealStatus]] = None,
        assigned_only: Optional[bool] = None,
        assigned_admin_id: Optional[int] = None,
        offset: int = 0,
        limit: int = 10,
    ) -> Sequence[Deal]:
        stmt = select(Deal)
        if statuses:
            stmt = stmt.where(Deal.status.in_(statuses))
        if assigned_only is True:
            stmt = stmt.where(Deal.assigned_admin_id.is_not(None))
        elif assigned_only is False:
            stmt = stmt.where(Deal.assigned_admin_id.is_(None))
        if assigned_admin_id is not None:
            stmt = stmt.where(Deal.assigned_admin_id == assigned_admin_id)
        stmt = stmt.order_by(Deal.updated_at.desc()).offset(offset).limit(limit)
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def count_deals(
        self,
        statuses: Optional[Sequence[DealStatus]] = None,
        assigned_only: Optional[bool] = None,
    ) -> int:
        stmt = select(func.count(Deal.id))
        if statuses:
            stmt = stmt.where(Deal.status.in_(statuses))
        if assigned_only is True:
            stmt = stmt.where(Deal.assigned_admin_id.is_not(None))
        elif assigned_only is False:
            stmt = stmt.where(Deal.assigned_admin_id.is_(None))
        result = await self.session.execute(stmt)
        return int(result.scalar_one())

    async def total_volume(self, statuses: Optional[Sequence[DealStatus]] = None) -> Decimal:
        stmt = select(func.coalesce(func.sum(Deal.amount), 0))
        if statuses:
            stmt = stmt.where(Deal.status.in_(statuses))
        result = await self.session.execute(stmt)
        return Decimal(str(result.scalar_one()))

    async def find_duplicate_pending(
        self, initiator_id: int, counterparty_id: Optional[int], counterparty_username: Optional[str], amount: Decimal
    ) -> Optional[Deal]:
        pending_statuses = [
            DealStatus.REQUESTED,
            DealStatus.WAITING_FOR_BUYER,
            DealStatus.WAITING_FOR_SELLER,
            DealStatus.WAITING_FOR_ADMIN,
        ]
        stmt = select(Deal).where(
            Deal.initiator_id == initiator_id,
            Deal.amount == amount,
            Deal.status.in_(pending_statuses),
        )
        if counterparty_id:
            stmt = stmt.where(
                or_(Deal.buyer_id == counterparty_id, Deal.seller_id == counterparty_id)
            )
        elif counterparty_username:
            clean = counterparty_username.lstrip("@").lower()
            stmt = stmt.where(
                or_(
                    func.lower(Deal.buyer_username) == clean,
                    func.lower(Deal.seller_username) == clean,
                )
            )
        result = await self.session.execute(stmt.limit(1))
        return result.scalar_one_or_none()

    async def link_pending_username_deals(self, user_id: int, username: Optional[str]) -> int:
        """When a user interacts with the bot, bind any deals invited by their @username."""
        if not username:
            return 0
        clean = username.lstrip("@").lower()
        r1 = await self.session.execute(
            update(Deal)
            .where(Deal.buyer_id.is_(None), func.lower(Deal.buyer_username) == clean)
            .values(buyer_id=user_id)
        )
        r2 = await self.session.execute(
            update(Deal)
            .where(Deal.seller_id.is_(None), func.lower(Deal.seller_username) == clean)
            .values(seller_id=user_id)
        )
        await self.session.flush()
        return (r1.rowcount or 0) + (r2.rowcount or 0)
