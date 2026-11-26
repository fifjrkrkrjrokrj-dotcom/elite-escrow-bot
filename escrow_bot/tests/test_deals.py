from decimal import Decimal
import pytest

from escrow_bot.database.models import DealStatus, UserRole
from escrow_bot.database.repositories.user_repo import UserRepository
from escrow_bot.services.assignment_service import AssignmentService
from escrow_bot.services.deal_service import DealService, DealTransitionError


@pytest.mark.asyncio
async def test_deal_lifecycle_and_state_machine(session):
    users = UserRepository(session)
    buyer, _ = await users.upsert_user(1001, "buyer_one", "Buyer One")
    seller, _ = await users.upsert_user(1002, "seller_one", "Seller One")
    admin, _ = await users.upsert_user(9001, "escrow_admin", "Admin", default_role=UserRole.ADMIN)

    svc = DealService(session)
    deal = await svc.create_deal_request(
        initiator=buyer,
        initiator_role="buyer",
        counterparty_id=seller.id,
        counterparty_username=seller.username,
        category="Freelance & Development",
        description="Build Telegram landing page",
        amount=Decimal("250.00"),
        currency="USD",
        deadline="72 hours",
        terms="Deliver source code",
    )
    assert deal.status == DealStatus.WAITING_FOR_SELLER
    assert deal.buyer_approved is True
    assert deal.seller_approved is False

    # Cannot activate before seller approval & admin assignment
    with pytest.raises(DealTransitionError):
        await svc.activate_deal(deal, actor_id=admin.id)

    # Seller approves -> moves to WAITING_FOR_ADMIN
    deal = await svc.approve_by_party(deal, seller)
    assert deal.seller_approved is True
    assert deal.status == DealStatus.WAITING_FOR_ADMIN

    # Admin claims -> ASSIGNED
    deal = await AssignmentService(session, owner_id=9999).claim_deal(deal.id, admin)
    assert deal.status == DealStatus.ASSIGNED
    assert deal.assigned_admin_id == admin.id

    # Admin activates -> ACTIVE
    deal = await svc.activate_deal(deal, actor_id=admin.id)
    assert deal.status == DealStatus.ACTIVE

    # Seller submits delivery -> DELIVERY_PENDING
    deal = await svc.submit_delivery(deal, seller.id, "Delivered repo link")
    assert deal.status == DealStatus.DELIVERY_PENDING

    # Buyer confirms deliverable -> UNDER_REVIEW (awaiting escrower payout)
    deal = await svc.release_to_buyer(deal, buyer.id)
    assert deal.status == DealStatus.UNDER_REVIEW

    # Escrower releases payout to seller with 5% fee cutoff -> COMPLETED
    deal = await svc.complete_deal(deal, admin.id, fee_percent=Decimal("5.00"))
    assert deal.status == DealStatus.COMPLETED
    assert deal.completed_at is not None

    # Closed deal cannot transition further
    with pytest.raises(DealTransitionError):
        await svc.cancel_deal(deal, buyer.id)


@pytest.mark.asyncio
async def test_inr_fee_breakdown_and_one_hour_auto_cancel(session):
    from datetime import datetime, timedelta, timezone
    from escrow_bot.services.deal_service import calculate_fee_breakdown
    from escrow_bot.services.scheduler_service import cancel_stale_deals

    fee, net = calculate_fee_breakdown(Decimal("1000.00"), Decimal("5.00"))
    assert fee == Decimal("50.00")
    assert net == Decimal("950.00")

    users = UserRepository(session)
    buyer, _ = await users.upsert_user(7001, "inr_buyer", "INR Buyer")
    seller, _ = await users.upsert_user(7002, "inr_seller", "INR Seller")
    svc = DealService(session)

    stale_deal = await svc.create_deal_request(
        initiator=buyer,
        initiator_role="buyer",
        counterparty_id=seller.id,
        counterparty_username=seller.username,
        category="Digital Goods & Accounts",
        description="INR Escrow Deal",
        amount=Decimal("1000.00"),
        currency="INR",
        deadline="24 hours",
    )
    stale_deal.updated_at = datetime.now(timezone.utc) - timedelta(minutes=65)
    await session.flush()

    cancelled = await cancel_stale_deals(session, bot=None, owner_id=9999, default_timeout_minutes=60)
    assert len(cancelled) == 1
    assert cancelled[0].id == stale_deal.id
    assert cancelled[0].status == DealStatus.CANCELLED


@pytest.mark.asyncio
async def test_currency_fee_tiers_and_enabled_currencies(session):
    from escrow_bot.services.deal_service import (
        calculate_fee_breakdown,
        get_enabled_currencies,
        get_fee_for_currency,
    )

    configs = {
        "enabled_currencies": ["INR", "TON"],
        "currency_fees": {"INR": 5.0, "TON": 2.5},
    }
    assert get_enabled_currencies(configs) == ["INR", "TON"]
    ton_fee_pct = get_fee_for_currency(configs, "TON")
    assert ton_fee_pct == Decimal("2.5")
    fee, net = calculate_fee_breakdown(Decimal("100.00"), ton_fee_pct)
    assert fee == Decimal("2.50")
    assert net == Decimal("97.50")


@pytest.mark.asyncio
async def test_prevent_self_deal_and_duplicate(session):
    users = UserRepository(session)
    buyer, _ = await users.upsert_user(2001, "alice", "Alice")
    seller, _ = await users.upsert_user(2002, "bob_dev", "Bob")
    svc = DealService(session)

    with pytest.raises(DealTransitionError):
        await svc.create_deal_request(
            initiator=buyer,
            initiator_role="buyer",
            counterparty_id=buyer.id,
            counterparty_username="alice",
            category="Other",
            description="Self deal attempt",
            amount=Decimal("50.00"),
            currency="USD",
            deadline="24h",
        )

    await svc.create_deal_request(
        initiator=buyer,
        initiator_role="buyer",
        counterparty_id=seller.id,
        counterparty_username=seller.username,
        category="Other",
        description="First deal",
        amount=Decimal("100.00"),
        currency="USD",
        deadline="24h",
    )

    with pytest.raises(DealTransitionError):
        await svc.create_deal_request(
            initiator=buyer,
            initiator_role="buyer",
            counterparty_id=seller.id,
            counterparty_username=seller.username,
            category="Other",
            description="Duplicate deal",
            amount=Decimal("100.00"),
            currency="USD",
            deadline="24h",
        )
