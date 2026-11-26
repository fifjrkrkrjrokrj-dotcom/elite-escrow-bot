from decimal import Decimal
import pytest

from escrow_bot.database.models import DealStatus, UserRole
from escrow_bot.database.repositories.user_repo import UserRepository
from escrow_bot.services.assignment_service import AssignmentError, AssignmentService
from escrow_bot.services.deal_service import DealService


@pytest.mark.asyncio
async def test_atomic_claim_and_owner_reassignment(session):
    users = UserRepository(session)
    buyer, _ = await users.upsert_user(3001, "b_user", "Buyer")
    seller, _ = await users.upsert_user(3002, "s_user", "Seller")
    admin1, _ = await users.upsert_user(9101, "admin1", "Admin 1", default_role=UserRole.ADMIN)
    admin2, _ = await users.upsert_user(9102, "admin2", "Admin 2", default_role=UserRole.ADMIN)
    regular, _ = await users.upsert_user(3003, "reg", "Regular")
    owner, _ = await users.upsert_user(9999, "owner", "Owner", default_role=UserRole.OWNER)

    deal_svc = DealService(session)
    deal = await deal_svc.create_deal_request(
        initiator=buyer,
        initiator_role="buyer",
        counterparty_id=seller.id,
        counterparty_username=seller.username,
        category="Design & Media",
        description="Logo package",
        amount=Decimal("120.00"),
        currency="USD",
        deadline="48h",
    )
    deal = await deal_svc.approve_by_party(deal, seller)
    assert deal.status == DealStatus.WAITING_FOR_ADMIN

    assign_svc = AssignmentService(session, owner_id=owner.id)

    # Regular user cannot claim
    with pytest.raises(AssignmentError):
        await assign_svc.claim_deal(deal.id, regular)

    # First admin claims successfully
    claimed = await assign_svc.claim_deal(deal.id, admin1)
    assert claimed.assigned_admin_id == admin1.id
    assert claimed.status == DealStatus.ASSIGNED

    # Second admin cannot claim already-claimed deal
    with pytest.raises(AssignmentError):
        await assign_svc.claim_deal(deal.id, admin2)

    # Non-owner cannot reassign
    with pytest.raises(AssignmentError):
        await assign_svc.reassign_deal(deal.id, admin1, admin2)

    # Owner can explicitly reassign
    reassigned = await assign_svc.reassign_deal(deal.id, owner, admin2)
    assert reassigned.assigned_admin_id == admin2.id
