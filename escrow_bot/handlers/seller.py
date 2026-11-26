from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import User
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.handlers.common import edit_or_send, load_ui_context
from escrow_bot.keyboards.deal import deal_detail_keyboard
from escrow_bot.keyboards.user import cancel_back_keyboard
from escrow_bot.services.deal_service import DealService, DealTransitionError
from escrow_bot.services.notification_service import NotificationService
from escrow_bot.states.deal_states import DealDeliveryStates
from escrow_bot.utils.formatting import format_deal_card, format_section
from escrow_bot.utils.permissions import can_manage_deal
from escrow_bot.utils.validators import validate_text_length

router = Router(name="seller")


@router.callback_query(F.data.startswith("deal:deliver:"))
async def cb_seller_deliver_start(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User
) -> None:
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal or deal.seller_id != db_user.id:
        await callback.answer("Only the seller can submit delivery.", show_alert=True)
        return
    await state.set_state(DealDeliveryStates.entering_note)
    await state.update_data(delivery_deal_id=deal.id)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('plane')} <b>Submit Delivery</b>",
            f"Enter your delivery summary or handover reference for <code>{deal.deal_code}</code>:",
        ),
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb=f"deal:view:{deal.id}"),
    )
    await callback.answer()


@router.message(DealDeliveryStates.entering_note)
async def msg_seller_deliver_note(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
    owner_id: int,
) -> None:
    note = validate_text_length(message.text or "", min_len=3, max_len=1500)
    if not note:
        await message.answer("⚠️ Please provide a valid delivery note (3–1500 characters).")
        return
    data = await state.get_data()
    deal_id = data.get("delivery_deal_id")
    await state.clear()

    deal = await DealRepository(session).get_by_id(int(deal_id))
    if not deal:
        await message.answer("Deal not found.")
        return

    try:
        deal = await DealService(session).submit_delivery(deal, db_user.id, note)
    except DealTransitionError as exc:
        await message.answer(f"❌ {exc}")
        return

    notifier = NotificationService(message.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.notify_deal_event(
        deal,
        title="Delivery Submitted",
        subtitle="Seller submitted delivery. Buyer may now review and confirm completion.",
    )
    theme, emojis, _ = await load_ui_context(session)
    text = format_section(
        f"{emojis.render('success')} <b>Delivery Submitted</b>",
        format_deal_card(deal, emojis),
    )
    kb = deal_detail_keyboard(
        deal, db_user, theme, emojis, is_assigned_admin_or_owner=can_manage_deal(db_user, deal, owner_id)
    )
    await message.answer(text, reply_markup=kb, parse_mode="HTML")
