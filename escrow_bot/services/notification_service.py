import logging
from typing import Optional

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import Deal, Dispute
from escrow_bot.database.repositories.config_repo import ConfigRepository
from escrow_bot.database.repositories.user_repo import UserRepository
from escrow_bot.services.emoji_service import EmojiService
from escrow_bot.utils.formatting import (
    escape_html,
    format_admin_group_request,
    format_deal_card,
    format_dispute_card,
    format_section,
)

logger = logging.getLogger(__name__)


class NotificationService:
    """Centralized Telegram notification dispatcher for deal and dispute lifecycle events."""

    def __init__(self, bot: Bot, session: AsyncSession, owner_id: int) -> None:
        self.bot = bot
        self.session = session
        self.owner_id = owner_id
        self.users = UserRepository(session)
        self.configs = ConfigRepository(session)
        self.emojis = EmojiService(session)

    async def safe_send(
        self,
        chat_id: int,
        text: str,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
    ) -> Optional[int]:
        try:
            msg = await self.bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=reply_markup,
                parse_mode="HTML",
            )
            return msg.message_id
        except (TelegramForbiddenError, TelegramBadRequest) as exc:
            logger.warning("Failed to send notification to %s: %s", chat_id, exc)
            return None
        except Exception as exc:
            logger.exception("Unexpected error sending notification to %s: %s", chat_id, exc)
            return None

    async def _should_notify_deal(self, user_id: Optional[int]) -> bool:
        if not user_id:
            return False
        user = await self.users.get_by_id(user_id)
        return bool(user and not user.is_banned and user.notify_deals)

    async def notify_counterparty_invitation(
        self, deal: Deal, reply_markup: Optional[InlineKeyboardMarkup] = None
    ) -> None:
        target_id = deal.seller_id if deal.initiator_role == "buyer" else deal.buyer_id
        if not await self._should_notify_deal(target_id):
            return
        em = await self.emojis.get_map()
        header = f"{em.render('escrow')} <b>New Escrow Invitation</b>"
        body = format_deal_card(deal, em)
        text = format_section(header, body, "Please review the deal terms and approve or decline.")
        await self.safe_send(target_id, text, reply_markup=reply_markup)  # type: ignore[arg-type]

    async def notify_deal_event(
        self,
        deal: Deal,
        title: str,
        subtitle: str,
        include_admin: bool = True,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
    ) -> None:
        em = await self.emojis.get_map()
        text = format_section(
            f"{em.render('notifications')} <b>{escape_html(title)}</b>",
            format_deal_card(deal, em),
            escape_html(subtitle),
        )
        recipients: set[int] = set()
        for uid in (deal.buyer_id, deal.seller_id):
            if await self._should_notify_deal(uid):
                recipients.add(uid)  # type: ignore[arg-type]
        if include_admin and deal.assigned_admin_id:
            recipients.add(deal.assigned_admin_id)
        for uid in recipients:
            await self.safe_send(uid, text, reply_markup=reply_markup)

    async def send_admin_log(self, text: str) -> Optional[int]:
        """Send an operational log entry to the configured Admin Log Group."""
        group_id = await self.configs.get("admin_group_id")
        if not group_id:
            return None
        return await self.safe_send(int(group_id), text)

    async def send_vouch_post(self, deal: Deal, fee_pct, fee_amt, net_payout) -> Optional[int]:
        """Post a verified deal vouch card to the configured Vouch Channel with a bot link button."""
        from aiogram.utils.keyboard import InlineKeyboardBuilder
        from escrow_bot.keyboards.themes import styled_button

        channel_id = await self.configs.get("vouch_channel_id")
        if not channel_id:
            return None

        buyer_tag = f"@{escape_html(deal.buyer_username)}" if deal.buyer_username else f"<code>{deal.buyer_id}</code>"
        seller_tag = f"@{escape_html(deal.seller_username)}" if deal.seller_username else f"<code>{deal.seller_id}</code>"
        text = format_section(
            "🏆 <b>VERIFIED ESCROW VOUCH</b>",
            f"🤝 <b>Deal ID:</b> <code>{escape_html(deal.deal_code)}</code>\n"
            f"➤ <b>Category:</b> {escape_html(deal.category)}\n"
            f"➤ <b>Amount:</b> <code>{deal.amount} {escape_html(deal.currency)}</code>\n"
            f"➤ <b>Escrow Fee ({fee_pct}%):</b> <code>{fee_amt} {escape_html(deal.currency)}</code>\n"
            f"➤ <b>Seller Payout:</b> <code>{net_payout} {escape_html(deal.currency)}</code>\n\n"
            f"🛒 <b>Buyer:</b> {buyer_tag}\n"
            f"💰 <b>Seller:</b> {seller_tag}\n"
            f"🛡️ <b>Escrower:</b> <code>{deal.assigned_admin_id}</code>\n"
            f"✅ <b>Status:</b> Completed & Verified",
        )
        reply_markup = None
        try:
            bot_me = await self.bot.get_me()
            if bot_me.username:
                builder = InlineKeyboardBuilder()
                builder.row(
                    styled_button(
                        f"Start Escrow (@{bot_me.username})",
                        url=f"https://t.me/{bot_me.username}?start=vouch",
                        purpose="create_deal",
                    )
                )
                reply_markup = builder.as_markup()
        except Exception as exc:
            logger.warning("Could not fetch bot username for vouch button: %s", exc)

        return await self.safe_send(int(channel_id), text, reply_markup=reply_markup)

    async def send_admin_group_request(
        self, deal: Deal, reply_markup: InlineKeyboardMarkup
    ) -> Optional[int]:
        group_id = await self.configs.get("admin_group_id")
        if not group_id:
            logger.warning("Admin group ID not configured; skipping group notification for %s", deal.deal_code)
            return None
        em = await self.emojis.get_map()
        template = await self.configs.get("admin_request_template")
        text = format_admin_group_request(deal, em, custom_template=template)
        msg_id = await self.safe_send(int(group_id), text, reply_markup=reply_markup)
        if msg_id:
            deal.admin_group_message_id = msg_id
            deal.admin_group_chat_id = int(group_id)
            await self.session.flush()
        return msg_id

    async def notify_dispute_opened(
        self,
        dispute: Dispute,
        deal: Deal,
        admin_markup: Optional[InlineKeyboardMarkup] = None,
    ) -> None:
        em = await self.emojis.get_map()
        text = format_section(
            f"{em.render('disputed')} <b>Dispute Opened — {escape_html(deal.deal_code)}</b>",
            format_dispute_card(dispute, deal, em),
            "An escrow administrator will review the evidence and respond shortly.",
        )
        targets: set[int] = {self.owner_id}
        if deal.assigned_admin_id:
            targets.add(deal.assigned_admin_id)
        for uid in (deal.buyer_id, deal.seller_id):
            if uid:
                user = await self.users.get_by_id(uid)
                if user and user.notify_disputes:
                    targets.add(uid)
        for uid in targets:
            markup = admin_markup if uid in {deal.assigned_admin_id, self.owner_id} else None
            await self.safe_send(uid, text, reply_markup=markup)
