import html
from datetime import datetime
from typing import Any, Optional

from escrow_bot.database.models import Deal, DealStatus, Dispute, User
from escrow_bot.services.emoji_service import EmojiMap

DIVIDER = "━━━━━━━━━━━━━━━━━━━━━━"
THIN_DIVIDER = "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄"

STATUS_BADGES: dict[DealStatus, tuple[str, str]] = {
    DealStatus.DRAFT: ("settings", "Draft"),
    DealStatus.REQUESTED: ("plane", "Requested"),
    DealStatus.WAITING_FOR_BUYER: ("pending", "Waiting for Buyer"),
    DealStatus.WAITING_FOR_SELLER: ("pending", "Waiting for Seller"),
    DealStatus.WAITING_FOR_ADMIN: ("admin", "Waiting for Admin"),
    DealStatus.ASSIGNED: ("home", "Assigned to Admin"),
    DealStatus.ACTIVE: ("lightning", "Active"),
    DealStatus.DELIVERY_PENDING: ("attachment", "Delivery Pending"),
    DealStatus.UNDER_REVIEW: ("disputed", "Under Review"),
    DealStatus.COMPLETED: ("completed", "Completed"),
    DealStatus.CANCELLED: ("failed", "Cancelled"),
    DealStatus.DISPUTED: ("warning", "Disputed"),
    DealStatus.RESOLVED: ("success", "Resolved"),
}


def escape_html(value: Any) -> str:
    """Safely escape any dynamic value for Telegram HTML parse_mode."""
    if value is None:
        return "—"
    return html.escape(str(value), quote=False)


def format_dt(dt: Optional[datetime]) -> str:
    if not dt:
        return "—"
    return dt.strftime("%Y-%m-%d %H:%M UTC")


def format_party(user_id: Optional[int], username: Optional[str]) -> str:
    if username and user_id:
        return f"@{escape_html(username)} (<code>{user_id}</code>)"
    if username:
        return f"@{escape_html(username)}"
    if user_id:
        return f"<code>{user_id}</code>"
    return "Pending"


def format_status_badge(status: DealStatus, em: Optional[EmojiMap] = None) -> str:
    emoji_key, label = STATUS_BADGES.get(status, ("escrow", status.value))
    icon = em.render(emoji_key) if em else "➤"
    return f"{icon} <b>{escape_html(label)}</b>"


def format_section(title: str, body: str, footer: Optional[str] = None) -> str:
    """Central message-design system layout with consistent branding and dividers."""
    parts = [title, f"<code>{DIVIDER}</code>", body]
    if footer:
        parts.extend([f"<code>{THIN_DIVIDER}</code>", f"<i>{footer}</i>"])
    return "\n".join(parts)


def format_welcome_banner(
    bot_name: str,
    user: User,
    em: EmojiMap,
    custom_welcome: Optional[str] = None,
) -> str:
    title = f"{em.render('welcome')} <b>{escape_html(bot_name)} — Escrow Platform</b>"
    greeting = custom_welcome or (
        "Welcome to a transparent, structured, and admin-moderated escrow workspace.\n"
        "Create deals, track approvals, and manage every milestone from one dashboard."
    )
    body = (
        f"Hello, <b>{escape_html(user.full_name)}</b>!\n\n"
        f"{escape_html(greeting)}"
    )
    footer = "Select an option below to get started."
    return format_section(title, body, footer)


def format_deal_card(
    deal: Deal, em: EmojiMap, fee_percent: float = 5.0
) -> str:
    from decimal import Decimal
    from escrow_bot.services.deal_service import calculate_fee_breakdown

    buyer_str = format_party(deal.buyer_id, deal.buyer_username)
    seller_str = format_party(deal.seller_id, deal.seller_username)
    buyer_ack = em.render("success") if deal.buyer_approved else em.render("pending")
    seller_ack = em.render("success") if deal.seller_approved else em.render("pending")
    admin_str = f"<code>{deal.assigned_admin_id}</code>" if deal.assigned_admin_id else "Unassigned"
    terms_str = escape_html(deal.terms) if deal.terms else "Standard platform terms"
    fee_amt, net_payout = calculate_fee_breakdown(deal.amount, Decimal(str(fee_percent)))

    lines = [
        f"{em.render('escrow')} <b>Deal ID:</b> <code>{escape_html(deal.deal_code)}</code>",
        f"<b>Status:</b> {format_status_badge(deal.status, em)}",
        f"<b>Category:</b> {escape_html(deal.category)}",
        f"<b>Amount:</b> <code>{deal.amount} {escape_html(deal.currency)}</code>",
        f"<b>Escrow Fee ({fee_percent}%):</b> <code>{fee_amt} {escape_html(deal.currency)}</code>",
        f"<b>Seller Net Payout:</b> <code>{net_payout} {escape_html(deal.currency)}</code>",
        f"<b>Deadline:</b> {escape_html(deal.deadline)}",
        "",
        f"{em.render('buyer')} <b>Buyer:</b> {buyer_str} {buyer_ack}",
        f"{em.render('seller')} <b>Seller:</b> {seller_str} {seller_ack}",
        f"{em.render('admin')} <b>Assigned Escrower:</b> {admin_str}",
        "",
        f"<b>Description:</b>\n<blockquote>{escape_html(deal.description)}</blockquote>",
        f"<b>Terms:</b> {terms_str}",
        f"<b>Created:</b> <code>{format_dt(deal.created_at)}</code>",
    ]
    if deal.delivery_note:
        lines.append(f"<b>Delivery Note:</b> {escape_html(deal.delivery_note)}")
    return "\n".join(lines)


def format_admin_group_request(
    deal: Deal, em: EmojiMap, custom_template: Optional[str] = None
) -> str:
    if custom_template:
        try:
            return custom_template.format(
                deal_code=escape_html(deal.deal_code),
                buyer=format_party(deal.buyer_id, deal.buyer_username),
                seller=format_party(deal.seller_id, deal.seller_username),
                initiator=f"<code>{deal.initiator_id}</code> ({escape_html(deal.initiator_role)})",
                category=escape_html(deal.category),
                amount=f"{deal.amount} {escape_html(deal.currency)}",
                description=escape_html(deal.description),
                terms=escape_html(deal.terms or "None"),
                created_at=format_dt(deal.created_at),
                status=escape_html(deal.status.value),
            )
        except Exception:
            pass

    header = f"{em.render('admin')} <b>NEW ESCROW REQUEST</b>"
    body = (
        f"{em.render('escrow')} <b>Deal ID:</b> <code>{escape_html(deal.deal_code)}</code>\n"
        f"{em.render('buyer')} <b>Buyer:</b> {format_party(deal.buyer_id, deal.buyer_username)}\n"
        f"{em.render('seller')} <b>Seller:</b> {format_party(deal.seller_id, deal.seller_username)}\n"
        f"<b>Initiator:</b> <code>{deal.initiator_id}</code> ({escape_html(deal.initiator_role.title())})\n"
        f"<b>Category:</b> {escape_html(deal.category)}\n"
        f"<b>Amount:</b> <code>{deal.amount} {escape_html(deal.currency)}</code>\n"
        f"<b>Deadline:</b> {escape_html(deal.deadline)}\n"
        f"<b>Approvals:</b> Buyer {em.render('success') if deal.buyer_approved else em.render('pending')} | Seller {em.render('success') if deal.seller_approved else em.render('pending')}\n"
        f"<b>Status:</b> {format_status_badge(deal.status, em)}\n\n"
        f"<b>Description:</b>\n<blockquote>{escape_html(deal.description)}</blockquote>\n"
        f"<b>Terms:</b> {escape_html(deal.terms or 'Standard')}\n"
        f"<b>Created:</b> <code>{format_dt(deal.created_at)}</code>"
    )
    return format_section(header, body, "First authorized admin to accept will be assigned.")


def format_dispute_card(dispute: Dispute, deal: Deal, em: EmojiMap) -> str:
    evidence_count = len(dispute.evidence_items or [])
    return "\n".join(
        [
            f"{em.render('disputed')} <b>Dispute #{dispute.id}</b> — <code>{escape_html(deal.deal_code)}</code>",
            f"<b>Status:</b> <code>{escape_html(dispute.status.value)}</code>",
            f"<b>Opened By:</b> <code>{dispute.opened_by_id}</code>",
            f"<b>Deal Amount:</b> <code>{deal.amount} {escape_html(deal.currency)}</code>",
            f"<b>Evidence Attachments:</b> <code>{evidence_count}</code>",
            "",
            f"<b>Reason:</b>\n<blockquote>{escape_html(dispute.reason)}</blockquote>",
            f"<b>Opened At:</b> <code>{format_dt(dispute.created_at)}</code>",
        ]
    )


def format_user_profile(user: User, stats: dict[str, Any], em: EmojiMap) -> str:
    title = f"{em.render('home')} <b>User Profile</b>"
    username_str = f"@{escape_html(user.username)}" if user.username else "Not set"
    body = (
        f"<b>User ID:</b> <code>{user.id}</code>\n"
        f"<b>Username:</b> {username_str}\n"
        f"<b>Role:</b> <code>{escape_html(user.role.value.upper())}</code>\n"
        f"<b>Registered:</b> <code>{format_dt(user.created_at)}</code>\n\n"
        f"{em.render('statistics')} <b>Deal Summary</b>\n"
        f"➤ Total Deals: <code>{stats['total']}</code>\n"
        f"➤ Completed Deals: <code>{stats['completed']}</code>\n"
        f"➤ Cancelled Deals: <code>{stats['cancelled']}</code>\n"
        f"➤ Disputes: <code>{stats['disputed']}</code>\n"
        f"➤ Completed Volume: <code>{stats['completed_volume']}</code>\n\n"
        f"{em.render('completed')} <b>Reputation Score:</b> <code>{user.reputation_score}/10.00</code>"
    )
    return format_section(title, body)
