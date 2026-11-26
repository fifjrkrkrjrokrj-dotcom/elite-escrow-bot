from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import Deal, DealStatus, User
from escrow_bot.database.repositories.audit_repo import AuditRepository
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.utils.permissions import has_permission, is_owner


class AssignmentError(Exception):
    """Raised when deal assignment or reassignment fails."""


class AssignmentService:
    """Atomic deal assignment and owner reassignment service."""

    def __init__(self, session: AsyncSession, owner_id: Optional[int] = None) -> None:
        self.session = session
        self.owner_id = owner_id
        self.deals = DealRepository(session)
        self.audits = AuditRepository(session)

    async def claim_deal(self, deal_id: int, admin: User) -> Deal:
        """Atomically assign a deal to the first authorized admin who accepts it."""
        if not has_permission(admin, "can_accept_deals", owner_id=self.owner_id):
            raise AssignmentError("You are not authorized to accept escrow deals.")

        claimed = await self.deals.atomic_claim_deal(deal_id=deal_id, admin_id=admin.id)
        if not claimed:
            deal = await self.deals.get_by_id(deal_id)
            if not deal:
                raise AssignmentError("Deal not found.")
            if deal.assigned_admin_id:
                raise AssignmentError(
                    f"Deal already claimed by Admin ID {deal.assigned_admin_id}."
                )
            raise AssignmentError(
                f"Deal cannot be claimed in its current status ({deal.status.value})."
            )

        deal = await self.deals.get_by_id(deal_id)
        assert deal is not None
        await self.deals.add_log(
            deal_id=deal.id,
            actor_id=admin.id,
            action="admin_claimed",
            from_status=DealStatus.WAITING_FOR_ADMIN.value,
            to_status=DealStatus.ASSIGNED.value,
            details=f"Claimed by admin {admin.id} (@{admin.username or 'N/A'})",
        )
        await self.audits.log(
            actor_id=admin.id,
            action="deal_claimed",
            target_type="deal",
            target_id=deal.deal_code,
        )
        await self.session.flush()
        return deal

    async def decline_deal(self, deal_id: int, admin: User, reason: str = "Declined by admin") -> Deal:
        """Decline an unassigned deal request from the admin queue."""
        if not has_permission(admin, "can_accept_deals", owner_id=self.owner_id):
            raise AssignmentError("You are not authorized to decline escrow deals.")

        deal = await self.deals.get_by_id(deal_id)
        if not deal:
            raise AssignmentError("Deal not found.")
        if deal.assigned_admin_id is not None and not is_owner(admin, owner_id=self.owner_id):
            raise AssignmentError("This deal is already assigned to another admin.")
        if deal.status not in {DealStatus.WAITING_FOR_ADMIN, DealStatus.ASSIGNED}:
            raise AssignmentError(f"Deal cannot be declined in status {deal.status.value}.")

        prev = deal.status
        deal.status = DealStatus.CANCELLED
        deal.cancellation_reason = reason
        deal.updated_at = datetime.now(timezone.utc)
        deal.version += 1
        await self.deals.add_log(
            deal_id=deal.id,
            actor_id=admin.id,
            action="admin_declined",
            from_status=prev.value,
            to_status=DealStatus.CANCELLED.value,
            details=reason,
        )
        await self.audits.log(
            actor_id=admin.id,
            action="deal_declined",
            target_type="deal",
            target_id=deal.deal_code,
            metadata={"reason": reason},
        )
        await self.session.flush()
        return deal

    async def reassign_deal(self, deal_id: int, owner: User, new_admin: User) -> Deal:
        """Explicitly reassign a deal to another staff member (Owner only)."""
        if not is_owner(owner, owner_id=self.owner_id):
            raise AssignmentError("Only the bot owner can reassign deals.")
        if not has_permission(new_admin, "can_accept_deals", owner_id=self.owner_id):
            raise AssignmentError("Target user does not have deal-management permissions.")

        deal = await self.deals.get_by_id(deal_id)
        if not deal:
            raise AssignmentError("Deal not found.")
        if deal.status in {DealStatus.COMPLETED, DealStatus.CANCELLED}:
            raise AssignmentError("Closed deals cannot be reassigned.")

        old_admin_id = deal.assigned_admin_id
        prev_status = deal.status
        deal.assigned_admin_id = new_admin.id
        deal.assigned_at = datetime.now(timezone.utc)
        if deal.status == DealStatus.WAITING_FOR_ADMIN:
            deal.status = DealStatus.ASSIGNED
        deal.version += 1
        deal.updated_at = datetime.now(timezone.utc)

        await self.deals.add_log(
            deal_id=deal.id,
            actor_id=owner.id,
            action="deal_reassigned",
            from_status=prev_status.value,
            to_status=deal.status.value,
            details=f"Reassigned from {old_admin_id} to {new_admin.id}",
        )
        await self.audits.log(
            actor_id=owner.id,
            action="deal_reassigned",
            target_type="deal",
            target_id=deal.deal_code,
            metadata={"old_admin_id": old_admin_id, "new_admin_id": new_admin.id},
        )
        await self.session.flush()
        return deal
