import csv
import io
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import Deal, DealStatus, Dispute, User, UserRole
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.database.repositories.user_repo import UserRepository

PENDING_STATUSES = [
    DealStatus.DRAFT,
    DealStatus.REQUESTED,
    DealStatus.WAITING_FOR_BUYER,
    DealStatus.WAITING_FOR_SELLER,
    DealStatus.WAITING_FOR_ADMIN,
]
ACTIVE_STATUSES = [
    DealStatus.ASSIGNED,
    DealStatus.ACTIVE,
    DealStatus.DELIVERY_PENDING,
    DealStatus.UNDER_REVIEW,
]


class StatisticsService:
    """Real-time analytics, user stats, admin performance, and CSV export."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.deals = DealRepository(session)

    async def get_user_stats(self, user_id: int) -> dict[str, Any]:
        total = await self.deals.count_user_deals(user_id)
        completed = await self.deals.count_user_deals(user_id, [DealStatus.COMPLETED])
        cancelled = await self.deals.count_user_deals(user_id, [DealStatus.CANCELLED])
        disputed = await self.deals.count_user_deals(user_id, [DealStatus.DISPUTED])
        active = await self.deals.count_user_deals(user_id, ACTIVE_STATUSES)
        pending = await self.deals.count_user_deals(user_id, PENDING_STATUSES)

        vol_stmt = select(func.coalesce(func.sum(Deal.amount), 0)).where(
            or_(Deal.buyer_id == user_id, Deal.seller_id == user_id),
            Deal.status == DealStatus.COMPLETED,
        )
        volume = Decimal(str((await self.session.execute(vol_stmt)).scalar_one()))
        return {
            "total": total,
            "completed": completed,
            "cancelled": cancelled,
            "disputed": disputed,
            "active": active,
            "pending": pending,
            "completed_volume": volume,
        }

    async def get_admin_dashboard_stats(self) -> dict[str, Any]:
        total_users = await self.users.count_all()
        total_deals = await self.deals.count_deals()
        active_deals = await self.deals.count_deals(ACTIVE_STATUSES)
        pending_deals = await self.deals.count_deals(PENDING_STATUSES)
        completed_deals = await self.deals.count_deals([DealStatus.COMPLETED])
        cancelled_deals = await self.deals.count_deals([DealStatus.CANCELLED])
        disputed_deals = await self.deals.count_deals([DealStatus.DISPUTED])
        assigned_deals = await self.deals.count_deals(assigned_only=True)
        unassigned_deals = await self.deals.count_deals(assigned_only=False)
        total_volume = await self.deals.total_volume()

        completion_rate = (
            round((completed_deals / total_deals) * 100, 1) if total_deals > 0 else 0.0
        )
        return {
            "total_users": total_users,
            "total_deals": total_deals,
            "active_deals": active_deals,
            "pending_deals": pending_deals,
            "completed_deals": completed_deals,
            "cancelled_deals": cancelled_deals,
            "disputed_deals": disputed_deals,
            "assigned_deals": assigned_deals,
            "unassigned_deals": unassigned_deals,
            "total_volume": total_volume,
            "completion_rate": completion_rate,
        }

    async def get_period_analytics(self, days: int) -> dict[str, Any]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        new_users = int(
            (
                await self.session.execute(
                    select(func.count(User.id)).where(User.created_at >= cutoff)
                )
            ).scalar_one()
        )
        new_deals = int(
            (
                await self.session.execute(
                    select(func.count(Deal.id)).where(Deal.created_at >= cutoff)
                )
            ).scalar_one()
        )
        completed_deals = int(
            (
                await self.session.execute(
                    select(func.count(Deal.id)).where(
                        Deal.completed_at >= cutoff, Deal.status == DealStatus.COMPLETED
                    )
                )
            ).scalar_one()
        )
        disputes_opened = int(
            (
                await self.session.execute(
                    select(func.count(Dispute.id)).where(Dispute.created_at >= cutoff)
                )
            ).scalar_one()
        )
        volume = Decimal(
            str(
                (
                    await self.session.execute(
                        select(func.coalesce(func.sum(Deal.amount), 0)).where(
                            Deal.created_at >= cutoff
                        )
                    )
                ).scalar_one()
            )
        )
        return {
            "days": days,
            "new_users": new_users,
            "new_deals": new_deals,
            "completed_deals": completed_deals,
            "disputes_opened": disputes_opened,
            "volume": volume,
        }

    async def get_admin_performance(self) -> list[dict[str, Any]]:
        staff = await self.users.list_staff()
        rows: list[dict[str, Any]] = []
        for member in staff:
            assigned_count = int(
                (
                    await self.session.execute(
                        select(func.count(Deal.id)).where(Deal.assigned_admin_id == member.id)
                    )
                ).scalar_one()
            )
            completed_count = int(
                (
                    await self.session.execute(
                        select(func.count(Deal.id)).where(
                            Deal.assigned_admin_id == member.id,
                            Deal.status == DealStatus.COMPLETED,
                        )
                    )
                ).scalar_one()
            )
            rows.append(
                {
                    "user_id": member.id,
                    "username": member.username,
                    "role": member.role.value,
                    "assigned": assigned_count,
                    "completed": completed_count,
                }
            )
        return rows

    async def export_deals_csv(self) -> bytes:
        deals = await self.deals.list_deals(limit=5000)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "deal_code",
                "status",
                "category",
                "amount",
                "currency",
                "initiator_id",
                "buyer_id",
                "seller_id",
                "assigned_admin_id",
                "buyer_approved",
                "seller_approved",
                "created_at",
                "completed_at",
            ]
        )
        for d in deals:
            writer.writerow(
                [
                    d.deal_code,
                    d.status.value,
                    d.category,
                    str(d.amount),
                    d.currency,
                    d.initiator_id,
                    d.buyer_id or "",
                    d.seller_id or "",
                    d.assigned_admin_id or "",
                    d.buyer_approved,
                    d.seller_approved,
                    d.created_at.isoformat(),
                    d.completed_at.isoformat() if d.completed_at else "",
                ]
            )
        return buf.getvalue().encode("utf-8")
