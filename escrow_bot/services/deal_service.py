import secrets
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import Deal, DealStatus, User
from escrow_bot.database.repositories.audit_repo import AuditRepository
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.database.repositories.user_repo import UserRepository


class DealTransitionError(Exception):
    """Raised when a deal state transition or authorization check fails."""


ALLOWED_TRANSITIONS: dict[DealStatus, set[DealStatus]] = {
    DealStatus.DRAFT: {DealStatus.REQUESTED, DealStatus.WAITING_FOR_BUYER, DealStatus.WAITING_FOR_SELLER, DealStatus.CANCELLED},
    DealStatus.REQUESTED: {
        DealStatus.WAITING_FOR_BUYER,
        DealStatus.WAITING_FOR_SELLER,
        DealStatus.WAITING_FOR_ADMIN,
        DealStatus.CANCELLED,
    },
    DealStatus.WAITING_FOR_BUYER: {
        DealStatus.WAITING_FOR_ADMIN,
        DealStatus.WAITING_FOR_SELLER,
        DealStatus.CANCELLED,
    },
    DealStatus.WAITING_FOR_SELLER: {
        DealStatus.WAITING_FOR_ADMIN,
        DealStatus.WAITING_FOR_BUYER,
        DealStatus.CANCELLED,
    },
    DealStatus.WAITING_FOR_ADMIN: {
        DealStatus.ASSIGNED,
        DealStatus.CANCELLED,
    },
    DealStatus.ASSIGNED: {
        DealStatus.ACTIVE,
        DealStatus.CANCELLED,
        DealStatus.DISPUTED,
    },
    DealStatus.ACTIVE: {
        DealStatus.DELIVERY_PENDING,
        DealStatus.UNDER_REVIEW,
        DealStatus.COMPLETED,
        DealStatus.DISPUTED,
        DealStatus.CANCELLED,
    },
    DealStatus.DELIVERY_PENDING: {
        DealStatus.UNDER_REVIEW,
        DealStatus.COMPLETED,
        DealStatus.DISPUTED,
        DealStatus.CANCELLED,
    },
    DealStatus.UNDER_REVIEW: {
        DealStatus.COMPLETED,
        DealStatus.DISPUTED,
        DealStatus.CANCELLED,
        DealStatus.ACTIVE,
    },
    DealStatus.DISPUTED: {
        DealStatus.RESOLVED,
        DealStatus.COMPLETED,
        DealStatus.CANCELLED,
        DealStatus.ACTIVE,
    },
    DealStatus.RESOLVED: {DealStatus.COMPLETED, DealStatus.CANCELLED},
    DealStatus.COMPLETED: set(),
    DealStatus.CANCELLED: set(),
}


ALL_SUPPORTED_CURRENCIES = ["INR", "USDT", "TON", "BTC", "ETH", "EUR", "GBP"]
DEFAULT_ENABLED_CURRENCIES = ["INR", "USDT", "TON"]
DEFAULT_CURRENCY_FEES: dict[str, float] = {
    "INR": 5.0,
    "USDT": 3.0,
    "TON": 3.0,
    "USD": 5.0,
    "BTC": 3.0,
    "ETH": 3.0,
    "EUR": 5.0,
    "GBP": 5.0,
}


def get_enabled_currencies(configs: dict) -> list[str]:
    """Return list of currencies currently enabled by the owner."""
    enabled = configs.get("enabled_currencies")
    if isinstance(enabled, list) and enabled:
        return [str(c).upper() for c in enabled]
    return list(DEFAULT_ENABLED_CURRENCIES)


def get_fee_for_currency(
    configs: dict, currency: str, fallback_fee: float = 5.0
) -> Decimal:
    """Return configured escrow fee percentage for a specific currency."""
    fees = configs.get("currency_fees") or {}
    cur = currency.upper()
    if cur in fees:
        return Decimal(str(fees[cur]))
    if configs.get("escrow_fee_percent") is not None:
        return Decimal(str(configs["escrow_fee_percent"]))
    return Decimal(str(DEFAULT_CURRENCY_FEES.get(cur, fallback_fee)))


def calculate_fee_breakdown(
    amount: Decimal, fee_percent: Decimal = Decimal("5.00")
) -> tuple[Decimal, Decimal]:
    """Return (escrow_fee_amount, net_seller_payout) rounded to 2 decimal places."""
    fee = (amount * fee_percent / Decimal("100")).quantize(Decimal("0.01"))
    net = (amount - fee).quantize(Decimal("0.01"))
    return fee, net


def generate_deal_code() -> str:
    """Generate a unique human-readable deal identifier."""
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    rand_part = secrets.token_hex(3).upper()
    return f"ESC-{date_part}-{rand_part}"


class DealService:
    """Business logic and strict state machine for escrow deals."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.deals = DealRepository(session)
        self.users = UserRepository(session)
        self.audits = AuditRepository(session)

    async def create_deal_request(
        self,
        initiator: User,
        initiator_role: str,
        counterparty_id: Optional[int],
        counterparty_username: Optional[str],
        category: str,
        description: str,
        amount: Decimal,
        currency: str,
        deadline: str,
        terms: Optional[str] = None,
    ) -> Deal:
        """Create a new escrow deal request and set initial approval state."""
        if initiator.is_banned or initiator.is_restricted:
            raise DealTransitionError("Your account is currently restricted from creating deals.")

        if initiator_role not in {"buyer", "seller"}:
            raise DealTransitionError("Initiator role must be 'buyer' or 'seller'.")

        if counterparty_id == initiator.id or (
            counterparty_username
            and initiator.username
            and counterparty_username.lstrip("@").lower() == initiator.username.lower()
        ):
            raise DealTransitionError("You cannot create an escrow deal with yourself.")

        # Resolve counterparty user if already registered
        resolved_counterparty: Optional[User] = None
        if counterparty_id:
            resolved_counterparty = await self.users.get_by_id(counterparty_id)
        elif counterparty_username:
            resolved_counterparty = await self.users.get_by_username(counterparty_username)

        if resolved_counterparty:
            counterparty_id = resolved_counterparty.id
            counterparty_username = resolved_counterparty.username or counterparty_username

        duplicate = await self.deals.find_duplicate_pending(
            initiator_id=initiator.id,
            counterparty_id=counterparty_id,
            counterparty_username=counterparty_username,
            amount=amount,
        )
        if duplicate:
            raise DealTransitionError(
                f"A similar pending deal ({duplicate.deal_code}) already exists with this counterparty."
            )

        now = datetime.now(timezone.utc)
        if initiator_role == "buyer":
            buyer_id = initiator.id
            buyer_username = initiator.username
            seller_id = counterparty_id
            seller_username = counterparty_username
            buyer_approved = True
            buyer_approved_at = now
            seller_approved = False
            seller_approved_at = None
            initial_status = DealStatus.WAITING_FOR_SELLER
        else:
            seller_id = initiator.id
            seller_username = initiator.username
            buyer_id = counterparty_id
            buyer_username = counterparty_username
            seller_approved = True
            seller_approved_at = now
            buyer_approved = False
            buyer_approved_at = None
            initial_status = DealStatus.WAITING_FOR_BUYER

        deal = Deal(
            deal_code=generate_deal_code(),
            initiator_id=initiator.id,
            initiator_role=initiator_role,
            buyer_id=buyer_id,
            buyer_username=buyer_username,
            seller_id=seller_id,
            seller_username=seller_username,
            category=category,
            description=description,
            amount=amount,
            currency=currency.upper(),
            deadline=deadline,
            terms=terms,
            status=initial_status,
            buyer_approved=buyer_approved,
            seller_approved=seller_approved,
            buyer_approved_at=buyer_approved_at,
            seller_approved_at=seller_approved_at,
        )
        await self.deals.create_deal(deal)
        await self.deals.add_log(
            deal_id=deal.id,
            actor_id=initiator.id,
            action="deal_created",
            from_status=None,
            to_status=initial_status.value,
            details=f"Initiated by {initiator_role} for {amount} {currency}",
        )
        await self.audits.log(
            actor_id=initiator.id,
            action="deal_created",
            target_type="deal",
            target_id=deal.deal_code,
        )
        return deal

    def validate_transition(self, current: DealStatus, target: DealStatus) -> None:
        allowed = ALLOWED_TRANSITIONS.get(current, set())
        if target not in allowed:
            raise DealTransitionError(
                f"Invalid status transition from {current.value} to {target.value}."
            )

    async def approve_by_party(self, deal: Deal, user: User) -> Deal:
        """Record buyer or seller approval. Transitions to WAITING_FOR_ADMIN once both approve."""
        if deal.status in {DealStatus.CANCELLED, DealStatus.COMPLETED}:
            raise DealTransitionError("This deal is already closed.")

        now = datetime.now(timezone.utc)
        is_buyer = deal.buyer_id == user.id or (
            deal.buyer_id is None
            and user.username
            and deal.buyer_username
            and user.username.lower() == deal.buyer_username.lower()
        )
        is_seller = deal.seller_id == user.id or (
            deal.seller_id is None
            and user.username
            and deal.seller_username
            and user.username.lower() == deal.seller_username.lower()
        )

        if not is_buyer and not is_seller:
            raise DealTransitionError("You are not a party to this deal.")

        prev_status = deal.status
        if is_buyer:
            if deal.buyer_approved:
                raise DealTransitionError("You have already approved this deal.")
            deal.buyer_id = user.id
            deal.buyer_username = user.username
            deal.buyer_approved = True
            deal.buyer_approved_at = now
            action_name = "buyer_approved"
        else:
            if deal.seller_approved:
                raise DealTransitionError("You have already approved this deal.")
            deal.seller_id = user.id
            deal.seller_username = user.username
            deal.seller_approved = True
            deal.seller_approved_at = now
            action_name = "seller_approved"

        if deal.buyer_approved and deal.seller_approved:
            self.validate_transition(deal.status, DealStatus.WAITING_FOR_ADMIN)
            deal.status = DealStatus.WAITING_FOR_ADMIN
        elif deal.buyer_approved and not deal.seller_approved:
            deal.status = DealStatus.WAITING_FOR_SELLER
        elif deal.seller_approved and not deal.buyer_approved:
            deal.status = DealStatus.WAITING_FOR_BUYER

        deal.version += 1
        deal.updated_at = now
        await self.deals.add_log(
            deal_id=deal.id,
            actor_id=user.id,
            action=action_name,
            from_status=prev_status.value,
            to_status=deal.status.value,
            details=f"Approved by {user.id}",
        )
        await self.session.flush()
        return deal

    async def activate_deal(self, deal: Deal, actor_id: int) -> Deal:
        """Activate an assigned deal (requires both party approvals and assigned admin)."""
        if not (deal.buyer_approved and deal.seller_approved):
            raise DealTransitionError("Both buyer and seller approvals are required before activation.")
        if not deal.assigned_admin_id:
            raise DealTransitionError("An admin must be assigned before activating the deal.")
        self.validate_transition(deal.status, DealStatus.ACTIVE)
        prev = deal.status
        deal.status = DealStatus.ACTIVE
        deal.version += 1
        deal.updated_at = datetime.now(timezone.utc)
        await self.deals.add_log(
            deal_id=deal.id,
            actor_id=actor_id,
            action="deal_activated",
            from_status=prev.value,
            to_status=DealStatus.ACTIVE.value,
        )
        await self.session.flush()
        return deal

    async def submit_delivery(self, deal: Deal, seller_id: int, delivery_note: str) -> Deal:
        """Seller submits delivery confirmation/details for review."""
        if deal.seller_id != seller_id:
            raise DealTransitionError("Only the seller can submit delivery.")
        self.validate_transition(deal.status, DealStatus.DELIVERY_PENDING)
        prev = deal.status
        deal.status = DealStatus.DELIVERY_PENDING
        deal.delivery_note = delivery_note
        deal.version += 1
        deal.updated_at = datetime.now(timezone.utc)
        await self.deals.add_log(
            deal_id=deal.id,
            actor_id=seller_id,
            action="delivery_submitted",
            from_status=prev.value,
            to_status=DealStatus.DELIVERY_PENDING.value,
            details=delivery_note[:300],
        )
        await self.session.flush()
        return deal

    async def release_to_buyer(self, deal: Deal, actor_id: int) -> Deal:
        """Buyer confirms receipt / Seller releases deliverable -> UNDER_REVIEW for Escrower payout."""
        self.validate_transition(deal.status, DealStatus.UNDER_REVIEW)
        prev = deal.status
        deal.status = DealStatus.UNDER_REVIEW
        deal.version += 1
        deal.updated_at = datetime.now(timezone.utc)
        await self.deals.add_log(
            deal_id=deal.id,
            actor_id=actor_id,
            action="released_to_buyer",
            from_status=prev.value,
            to_status=DealStatus.UNDER_REVIEW.value,
            details="Deliverable confirmed by buyer; awaiting escrower payout release to seller.",
        )
        await self.session.flush()
        return deal

    async def complete_deal(
        self,
        deal: Deal,
        actor_id: int,
        note: Optional[str] = None,
        fee_percent: Decimal = Decimal("5.00"),
    ) -> Deal:
        """Mark deal as COMPLETED with fee cutoff breakdown and update party reputation."""
        self.validate_transition(deal.status, DealStatus.COMPLETED)
        prev = deal.status
        now = datetime.now(timezone.utc)
        fee_amount, net_payout = calculate_fee_breakdown(deal.amount, fee_percent)
        deal.status = DealStatus.COMPLETED
        deal.completed_at = now
        deal.updated_at = now
        deal.version += 1
        fee_summary = (
            f"Amount: {deal.amount} {deal.currency} | "
            f"Escrow Fee ({fee_percent}%): {fee_amount} {deal.currency} | "
            f"Seller Net Payout: {net_payout} {deal.currency}"
        )
        full_note = f"{note} | {fee_summary}" if note else fee_summary
        await self.deals.add_log(
            deal_id=deal.id,
            actor_id=actor_id,
            action="deal_completed",
            from_status=prev.value,
            to_status=DealStatus.COMPLETED.value,
            details=full_note,
        )
        await self.audits.log(
            actor_id=actor_id,
            action="escrower_payout_released",
            target_type="deal",
            target_id=deal.deal_code,
            metadata={
                "amount": str(deal.amount),
                "currency": deal.currency,
                "fee_percent": str(fee_percent),
                "fee_amount": str(fee_amount),
                "net_payout": str(net_payout),
            },
        )
        for uid in (deal.buyer_id, deal.seller_id):
            if uid:
                u = await self.users.get_by_id(uid)
                if u:
                    u.reputation_score = min(Decimal("10.00"), u.reputation_score + Decimal("0.10"))
        await self.session.flush()
        return deal

    async def cancel_deal(self, deal: Deal, actor_id: int, reason: Optional[str] = None) -> Deal:
        """Cancel a deal following state machine rules."""
        self.validate_transition(deal.status, DealStatus.CANCELLED)
        prev = deal.status
        deal.status = DealStatus.CANCELLED
        deal.cancellation_reason = reason
        deal.updated_at = datetime.now(timezone.utc)
        deal.version += 1
        await self.deals.add_log(
            deal_id=deal.id,
            actor_id=actor_id,
            action="deal_cancelled",
            from_status=prev.value,
            to_status=DealStatus.CANCELLED.value,
            details=reason,
        )
        await self.session.flush()
        return deal

    async def transition_status(
        self, deal: Deal, target_status: DealStatus, actor_id: int, details: Optional[str] = None
    ) -> Deal:
        """Authorized generic state transition."""
        self.validate_transition(deal.status, target_status)
        prev = deal.status
        now = datetime.now(timezone.utc)
        deal.status = target_status
        deal.updated_at = now
        deal.version += 1
        if target_status == DealStatus.COMPLETED:
            deal.completed_at = now
        await self.deals.add_log(
            deal_id=deal.id,
            actor_id=actor_id,
            action=f"status_changed_to_{target_status.value.lower()}",
            from_status=prev.value,
            to_status=target_status.value,
            details=details,
        )
        await self.audits.log(
            actor_id=actor_id,
            action="deal_status_changed",
            target_type="deal",
            target_id=deal.deal_code,
            metadata={"from": prev.value, "to": target_status.value, "details": details},
        )
        await self.session.flush()
        return deal
