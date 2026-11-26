import logging
from typing import Optional

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, ChatJoinRequest, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.config import get_settings
from escrow_bot.database.models import Deal, DealStatus, User
from escrow_bot.database.repositories.config_repo import ConfigRepository
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.handlers.common import load_ui_context
from escrow_bot.keyboards.themes import styled_button
from escrow_bot.services.deal_service import (
    DealService,
    DealTransitionError,
    calculate_fee_breakdown,
    get_fee_for_currency,
)
from escrow_bot.services.notification_service import NotificationService
from escrow_bot.utils.formatting import escape_html, format_deal_card, format_section
from escrow_bot.utils.permissions import can_manage_deal, is_owner

logger = logging.getLogger(__name__)
router = Router(name="escrow_room")

ROOM_ACTIVE_STATUSES = [
    DealStatus.ASSIGNED,
    DealStatus.ACTIVE,
    DealStatus.DELIVERY_PENDING,
    DealStatus.UNDER_REVIEW,
    DealStatus.DISPUTED,
]


def _room_start_keyboard(deal_id: int, theme, emojis) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "Complete Deal & Request Confirmation",
            callback_data=f"room:admin_complete:{deal_id}",
            purpose="confirm",
            row_index=0,
            theme=theme,
            emoji_key="completed",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def _room_confirm_keyboard(
    deal: Deal, admin_confirmed: bool, theme, emojis
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    b_label = "Buyer: Received (Done)" if deal.room_buyer_confirmed else "Buyer: Yes, Received"
    s_label = "Seller: Got Money (Done)" if deal.room_seller_confirmed else "Seller: Yes, Received Money"
    a_label = "Escrower: Released (Done)" if admin_confirmed else "Escrower: Yes, Released Payment"
    builder.row(
        styled_button(
            b_label,
            callback_data=f"room:confirm:buyer:{deal.id}",
            purpose="accept" if deal.room_buyer_confirmed else "create_deal",
            row_index=0,
            theme=theme,
            emoji_key="success" if deal.room_buyer_confirmed else "buyer",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            s_label,
            callback_data=f"room:confirm:seller:{deal.id}",
            purpose="accept" if deal.room_seller_confirmed else "create_deal",
            row_index=1,
            theme=theme,
            emoji_key="success" if deal.room_seller_confirmed else "seller",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            a_label,
            callback_data=f"room:confirm:admin:{deal.id}",
            purpose="accept" if admin_confirmed else "admin",
            row_index=2,
            theme=theme,
            emoji_key="success" if admin_confirmed else "admin",
            emojis=emojis,
        )
    )
    return builder.as_markup()


@router.message(Command("addescrowgc"))
async def cmd_add_escrow_gc(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    """Register the current group chat as an automated Escrow Room GC."""
    if not is_owner(db_user, owner_id=owner_id):
        await message.answer("Only the bot owner can register Escrow Room groups.")
        return
    if message.chat.type not in {"group", "supergroup"}:
        await message.answer("Run <code>/addescrowgc</code> inside the Escrow Room group.", parse_mode="HTML")
        return

    cfg = ConfigRepository(session)
    rooms = list(await cfg.get("escrow_room_chat_ids") or [])
    if any(int(r.get("chat_id", 0)) == message.chat.id for r in rooms):
        await message.answer("This group is already registered as an Escrow Room GC.")
        return

    rooms.append(
        {
            "chat_id": message.chat.id,
            "title": message.chat.title or f"Escrow Room {message.chat.id}",
            "busy_deal_id": None,
        }
    )
    await cfg.set("escrow_room_chat_ids", rooms, updated_by=db_user.id)
    await message.answer(
        f"Registered <b>{escape_html(message.chat.title or message.chat.id)}</b> (<code>{message.chat.id}</code>) as an Escrow Room GC ({len(rooms)} total).\n"
        "Make sure this bot is an <b>Admin</b> with <i>Invite Users</i> & <i>Ban Users</i> permissions.",
        parse_mode="HTML",
    )


@router.chat_join_request()
async def on_escrow_room_join_request(
    request: ChatJoinRequest, session: AsyncSession, owner_id: int
) -> None:
    """Wait for Buyer, Seller, and Assigned Admin to all request join, then approve all 3 together."""
    chat_id = request.chat.id
    user_id = request.from_user.id
    invite_url = request.invite_link.invite_link if request.invite_link else None

    stmt = (
        select(Deal)
        .where(Deal.escrow_room_chat_id == chat_id, Deal.status.in_(ROOM_ACTIVE_STATUSES))
        .order_by(Deal.updated_at.desc())
    )
    deals = list((await session.execute(stmt)).scalars().all())
    deal: Optional[Deal] = None
    if invite_url:
        deal = next((d for d in deals if d.escrow_invite_link == invite_url), None)
    if deal is None and deals:
        deal = deals[0]

    if not deal:
        return

    required_ids = {
        uid for uid in (deal.buyer_id, deal.seller_id, deal.assigned_admin_id) if uid
    }
    allowed_ids = required_ids | {owner_id}

    if user_id not in allowed_ids:
        try:
            await request.decline()
        except Exception as exc:
            logger.warning("Failed to decline unauthorized join request %s: %s", user_id, exc)
        return

    cfg = ConfigRepository(session)
    pending_key = f"room_pending_joins:{deal.id}"
    pending_list = list(await cfg.get(pending_key) or [])
    if user_id not in pending_list:
        pending_list.append(user_id)
        await cfg.set(pending_key, pending_list, updated_by=user_id)
        await session.flush()

    pending_set = set(pending_list)
    if not required_ids.issubset(pending_set):
        # Wait until all 3 (Buyer, Seller, Assigned Admin) have requested to join
        return

    # All 3 requested -> approve all 3 together
    for uid in pending_set:
        try:
            await request.bot.approve_chat_join_request(chat_id=chat_id, user_id=uid)
        except Exception as exc:
            logger.warning("Failed to approve join request %s in %s: %s", uid, chat_id, exc)

    await cfg.set(pending_key, [], updated_by=user_id)
    await session.flush()

    theme, emojis, configs = await load_ui_context(session)
    fee_pct = float(get_fee_for_currency(configs, deal.currency, get_settings().default_fee_percent))
    welcome_text = format_section(
        f"{emojis.render('welcome')} <b>Welcome to the Escrow Room — {escape_html(deal.deal_code)}</b>",
        f"{emojis.render('success')} Buyer, Seller, and Assigned Escrower have all joined!\n\n"
        + format_deal_card(deal, emojis, fee_percent=fee_pct),
        "Escrower: Click the button below once the deal is ready for final 3-way confirmation.",
    )
    try:
        await request.bot.send_message(
            chat_id=chat_id,
            text=welcome_text,
            reply_markup=_room_start_keyboard(deal.id, theme, emojis),
            parse_mode="HTML",
        )
    except Exception as exc:
        logger.warning("Failed to post welcome card in room %s: %s", chat_id, exc)


@router.callback_query(F.data.startswith("room:admin_complete:"))
async def cb_room_admin_complete(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    """Assigned Admin initiates 3-way completion confirmation inside the Escrow Room."""
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal or not can_manage_deal(db_user, deal, owner_id):
        await callback.answer("Only the assigned escrower or owner can trigger completion.", show_alert=True)
        return
    if deal.status in {DealStatus.COMPLETED, DealStatus.CANCELLED}:
        await callback.answer("This deal is already closed.", show_alert=True)
        return

    deal.room_buyer_confirmed = False
    deal.room_seller_confirmed = False
    cfg = ConfigRepository(session)
    await cfg.set(f"room_admin_confirmed:{deal.id}", False, updated_by=db_user.id)
    await session.flush()

    theme, emojis, _ = await load_ui_context(session)
    text = format_section(
        f"{emojis.render('completed')} <b>3-Way Deal Completion Confirmation</b>",
        f"Deal: <code>{escape_html(deal.deal_code)}</code>\n\n"
        f"{emojis.render('buyer')} <b>Buyer:</b> Did you receive the product/service? {emojis.render('pending')}\n"
        f"{emojis.render('seller')} <b>Seller:</b> Did you receive the payment? {emojis.render('pending')}\n"
        f"{emojis.render('admin')} <b>Escrower:</b> Did you release the payment? {emojis.render('pending')}\n\n"
        "All 3 must confirm below to finalize the deal, post vouch, and close this room.",
    )
    if callback.message:
        await callback.message.answer(
            text,
            reply_markup=_room_confirm_keyboard(deal, False, theme, emojis),
            parse_mode="HTML",
        )
    await callback.answer("3-way confirmation prompt sent.")


@router.callback_query(F.data.startswith("room:confirm:"))
async def cb_room_party_confirm(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    """Buyer, Seller, and Escrower each confirm; once all 3 confirm, complete, vouch, DM & close room."""
    _, _, role, deal_id_str = callback.data.split(":")  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(int(deal_id_str))
    if not deal:
        await callback.answer("Deal not found.", show_alert=True)
        return

    cfg = ConfigRepository(session)
    admin_key = f"room_admin_confirmed:{deal.id}"
    admin_confirmed = bool(await cfg.get(admin_key, False))

    if role == "buyer":
        if db_user.id != deal.buyer_id:
            await callback.answer("Only the Buyer can confirm receipt.", show_alert=True)
            return
        deal.room_buyer_confirmed = True
    elif role == "seller":
        if db_user.id != deal.seller_id:
            await callback.answer("Only the Seller can confirm receiving payment.", show_alert=True)
            return
        deal.room_seller_confirmed = True
    elif role == "admin":
        if not can_manage_deal(db_user, deal, owner_id):
            await callback.answer("Only the Assigned Escrower can confirm releasing payment.", show_alert=True)
            return
        admin_confirmed = True
        await cfg.set(admin_key, True, updated_by=db_user.id)
    await session.flush()

    theme, emojis, configs = await load_ui_context(session)

    if not (deal.room_buyer_confirmed and deal.room_seller_confirmed and admin_confirmed):
        status_text = format_section(
            f"{emojis.render('completed')} <b>3-Way Deal Completion Confirmation</b>",
            f"Deal: <code>{escape_html(deal.deal_code)}</code>\n\n"
            f"{emojis.render('buyer')} <b>Buyer (Received):</b> {emojis.render('success') if deal.room_buyer_confirmed else emojis.render('pending')}\n"
            f"{emojis.render('seller')} <b>Seller (Got Money):</b> {emojis.render('success') if deal.room_seller_confirmed else emojis.render('pending')}\n"
            f"{emojis.render('admin')} <b>Escrower (Released):</b> {emojis.render('success') if admin_confirmed else emojis.render('pending')}\n\n"
            "Waiting for remaining confirmations.",
        )
        if callback.message:
            try:
                await callback.message.edit_text(
                    status_text,
                    reply_markup=_room_confirm_keyboard(deal, admin_confirmed, theme, emojis),
                    parse_mode="HTML",
                )
            except Exception:
                pass
        await callback.answer("Your confirmation is recorded!")
        return

    # All 3 confirmed -> finalize deal!
    fee_pct = get_fee_for_currency(configs, deal.currency, get_settings().default_fee_percent)
    if deal.status == DealStatus.ASSIGNED:
        try:
            await DealService(session).activate_deal(deal, actor_id=deal.assigned_admin_id or owner_id)
        except DealTransitionError:
            pass

    try:
        deal = await DealService(session).complete_deal(
            deal,
            actor_id=deal.assigned_admin_id or owner_id,
            note="3-way confirmed (Buyer, Seller, Escrower) in Escrow Room",
            fee_percent=fee_pct,
        )
    except DealTransitionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    fee_amt, net_payout = calculate_fee_breakdown(deal.amount, fee_pct)
    summary_body = (
        f"Deal: <code>{escape_html(deal.deal_code)}</code>\n"
        f"Gross Amount: <code>{deal.amount} {escape_html(deal.currency)}</code>\n"
        f"Escrow Fee ({fee_pct}%): <code>{fee_amt} {escape_html(deal.currency)}</code>\n"
        f"Seller Net Payout: <code>{net_payout} {escape_html(deal.currency)}</code>\n"
        "Confirmed by Buyer, Seller, and Escrower."
    )

    if callback.message:
        try:
            await callback.message.edit_text(
                format_section(f"{emojis.render('completed')} <b>Deal Completed & Room Closing</b>", summary_body),
                parse_mode="HTML",
                reply_markup=None,
            )
        except Exception:
            pass

    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    dm_text = format_section(
        f"{emojis.render('completed')} <b>Deal Completed — {escape_html(deal.deal_code)}</b>",
        summary_body,
    )
    for uid in {u for u in (deal.buyer_id, deal.seller_id, deal.assigned_admin_id) if u}:
        await notifier.safe_send(uid, dm_text)

    await notifier.send_admin_log(
        f"{emojis.render('completed')} <b>ESCROW ROOM COMPLETED</b> | <code>{escape_html(deal.deal_code)}</code>\n"
        f"➤ Gross: <code>{deal.amount} {escape_html(deal.currency)}</code> | Fee ({fee_pct}%): <code>{fee_amt}</code> | Net: <code>{net_payout}</code>"
    )
    await notifier.send_vouch_post(deal, fee_pct, fee_amt, net_payout)

    # Expire invite link, remove all 3 members & unban them so they can rejoin in future
    room_id = deal.escrow_room_chat_id
    if room_id and callback.bot:
        if deal.escrow_invite_link:
            try:
                await callback.bot.revoke_chat_invite_link(
                    chat_id=room_id, invite_link=deal.escrow_invite_link
                )
            except Exception as exc:
                logger.warning("Could not revoke invite link in %s: %s", room_id, exc)

        for uid in {u for u in (deal.buyer_id, deal.seller_id, deal.assigned_admin_id) if u}:
            try:
                await callback.bot.ban_chat_member(chat_id=room_id, user_id=uid)
                await callback.bot.unban_chat_member(
                    chat_id=room_id, user_id=uid, only_if_banned=True
                )
            except Exception as exc:
                logger.warning("Could not remove/unban user %s from %s: %s", uid, room_id, exc)

        rooms = list(await cfg.get("escrow_room_chat_ids") or [])
        for r in rooms:
            if int(r.get("chat_id", 0)) == room_id and r.get("busy_deal_id") == deal.id:
                r["busy_deal_id"] = None
        await cfg.set("escrow_room_chat_ids", rooms, updated_by=owner_id)

    await callback.answer("Deal completed! Vouch posted & room closed.")
