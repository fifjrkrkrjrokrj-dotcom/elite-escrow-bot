from aiogram import F, Router
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import DealStatus, User
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.handlers.common import edit_or_send, load_ui_context
from escrow_bot.keyboards.deal import admin_group_request_keyboard, confirm_action_keyboard, deal_detail_keyboard
from escrow_bot.services.deal_service import DealService, DealTransitionError
from escrow_bot.services.notification_service import NotificationService
from escrow_bot.utils.formatting import escape_html, format_deal_card, format_section
from escrow_bot.utils.permissions import can_manage_deal

router = Router(name="buyer")


@router.callback_query(F.data.startswith("deal:complete_confirm:"))
async def cb_buyer_complete_confirm(
    callback: CallbackQuery, session: AsyncSession, db_user: User
) -> None:
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal or deal.buyer_id != db_user.id:
        await callback.answer("Only the buyer can confirm delivery completion.", show_alert=True)
        return
    theme, emojis, _ = await load_ui_context(session)
    text = format_section(
        f"{emojis.render('completed')} <b>Confirm Deliverable Release</b>",
        f"Confirm that you have received the deliverable for <code>{escape_html(deal.deal_code)}</code>?\n"
        "Once confirmed, the assigned Escrower will release the net payout (after escrow fee) to the Seller.",
    )
    kb = confirm_action_keyboard(
        confirm_cb=f"deal:complete_exec:{deal.id}",
        cancel_cb=f"deal:view:{deal.id}",
        theme=theme,
        emojis=emojis,
    )
    await edit_or_send(callback, text, reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("deal:complete_exec:"))
async def cb_buyer_complete_exec(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal or deal.buyer_id != db_user.id:
        await callback.answer("Unauthorized.", show_alert=True)
        return
    try:
        deal = await DealService(session).release_to_buyer(deal, actor_id=db_user.id)
    except DealTransitionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.notify_deal_event(
        deal,
        title="Deliverable Confirmed by Buyer",
        subtitle="Buyer confirmed receipt. Escrower may now release payout to Seller (after escrow fee cutoff).",
    )
    await notifier.send_admin_log(
        f"✅ <b>DELIVERABLE CONFIRMED</b> | <code>{escape_html(deal.deal_code)}</code>\n"
        f"Buyer confirmed receipt. Ready for Escrower payout release to Seller."
    )
    theme, emojis, _ = await load_ui_context(session)
    text = format_section(
        f"{emojis.render('success')} <b>Deliverable Confirmed</b>",
        format_deal_card(deal, emojis),
        "Waiting for Escrower to release payout to Seller.",
    )
    kb = deal_detail_keyboard(
        deal, db_user, theme, emojis, is_assigned_admin_or_owner=can_manage_deal(db_user, deal, owner_id)
    )
    await edit_or_send(callback, text, reply_markup=kb)
    await callback.answer("Confirmed! Escrower notified to release payout.")


@router.callback_query(F.data.startswith("deal:approve:"))
async def cb_party_approve(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal:
        await callback.answer("Deal not found.", show_alert=True)
        return
    try:
        deal = await DealService(session).approve_by_party(deal, db_user)
    except DealTransitionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    theme, emojis, _ = await load_ui_context(session)
    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    role_label = "Buyer" if deal.buyer_id == db_user.id else "Seller"
    await notifier.notify_deal_event(
        deal,
        title=f"{role_label} Approved Deal",
        subtitle="Both parties have approved. Sent to Admin Group."
        if deal.status == DealStatus.WAITING_FOR_ADMIN
        else "Waiting for counterparty approval.",
        include_admin=False,
    )
    if deal.status == DealStatus.WAITING_FOR_ADMIN:
        await notifier.send_admin_group_request(
            deal, reply_markup=admin_group_request_keyboard(deal.id, theme, emojis)
        )

    text = format_section(
        f"{emojis.render('success')} <b>Approval Recorded</b>",
        format_deal_card(deal, emojis),
    )
    kb = deal_detail_keyboard(
        deal, db_user, theme, emojis, is_assigned_admin_or_owner=can_manage_deal(db_user, deal, owner_id)
    )
    await edit_or_send(callback, text, reply_markup=kb)
    await callback.answer("Approval recorded!")
