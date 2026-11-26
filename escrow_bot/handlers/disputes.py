from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import DealStatus, Dispute, DisputeStatus, User
from escrow_bot.database.repositories.audit_repo import AuditRepository
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.database.repositories.dispute_repo import DisputeRepository
from escrow_bot.handlers.common import edit_or_send, load_ui_context
from escrow_bot.keyboards.themes import styled_button
from escrow_bot.keyboards.user import cancel_back_keyboard
from escrow_bot.services.deal_service import DealService, DealTransitionError
from escrow_bot.services.notification_service import NotificationService
from escrow_bot.states.deal_states import DisputeStates
from escrow_bot.utils.formatting import escape_html, format_dispute_card, format_section
from escrow_bot.utils.permissions import can_manage_deal, has_permission, is_deal_party
from escrow_bot.utils.validators import validate_text_length

router = Router(name="disputes")


@router.callback_query(F.data.startswith("dispute:open:"))
async def cb_dispute_open(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User
) -> None:
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal or not is_deal_party(db_user.id, deal):
        await callback.answer("Only deal parties can open a dispute.", show_alert=True)
        return
    await state.set_state(DisputeStates.entering_reason)
    await state.update_data(dispute_deal_id=deal.id)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('disputed')} <b>Open Dispute</b>",
            f"Explain the issue for deal <code>{escape_html(deal.deal_code)}</code>:",
        ),
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb=f"deal:view:{deal.id}"),
    )
    await callback.answer()


@router.message(DisputeStates.entering_reason)
async def msg_dispute_reason(
    message: Message, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    reason = validate_text_length(message.text or "", min_len=5, max_len=2000)
    if not reason:
        await message.answer("⚠️ Please provide a clear explanation (5–2000 characters).")
        return
    data = await state.get_data()
    deal_id = int(data["dispute_deal_id"])
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal:
        await state.clear()
        await message.answer("Deal not found.")
        return

    try:
        await DealService(session).transition_status(
            deal, DealStatus.DISPUTED, actor_id=db_user.id, details=f"Dispute opened: {reason[:200]}"
        )
    except DealTransitionError as exc:
        await state.clear()
        await message.answer(f"❌ {exc}")
        return

    dispute = Dispute(
        deal_id=deal.id,
        opened_by_id=db_user.id,
        reason=reason,
        assigned_admin_id=deal.assigned_admin_id,
        status=DisputeStatus.OPEN,
    )
    await DisputeRepository(session).create(dispute)
    await AuditRepository(session).log(
        actor_id=db_user.id,
        action="dispute_opened",
        target_type="dispute",
        target_id=str(dispute.id),
        metadata={"deal_code": deal.deal_code},
    )

    await state.set_state(DisputeStates.adding_evidence)
    await state.update_data(dispute_id=dispute.id)

    theme, emojis, _ = await load_ui_context(session)
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "✅ Finish & Notify Admin",
            callback_data=f"dispute:finish:{dispute.id}",
            purpose="confirm",
            row_index=0,
            theme=theme,
        )
    )
    await message.answer(
        format_section(
            f"{emojis.render('disputed')} <b>Dispute #{dispute.id} Created</b>",
            "You may now send screenshots, documents, or additional messages as evidence.\n"
            "Click <b>Finish & Notify Admin</b> when done.",
        ),
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )


@router.message(DisputeStates.adding_evidence)
async def msg_dispute_evidence(
    message: Message, state: FSMContext, session: AsyncSession, db_user: User
) -> None:
    data = await state.get_data()
    dispute_id = int(data["dispute_id"])
    item: dict = {"uploaded_by": db_user.id}
    if message.photo:
        item["file_type"] = "photo"
        item["file_id"] = message.photo[-1].file_id
        item["caption"] = message.caption
    elif message.document:
        item["file_type"] = "document"
        item["file_id"] = message.document.file_id
        item["caption"] = message.caption
    elif message.video:
        item["file_type"] = "video"
        item["file_id"] = message.video.file_id
        item["caption"] = message.caption
    elif message.text:
        item["file_type"] = "text"
        item["text"] = message.text[:1000]
    else:
        await message.answer("⚠️ Unsupported attachment type. Send text, photo, video, or document.")
        return

    await DisputeRepository(session).add_evidence(dispute_id, item)
    await message.answer("📎 Evidence attached. Send more or click <b>Finish & Notify Admin</b>.", parse_mode="HTML")


@router.callback_query(F.data.startswith("dispute:finish:"))
async def cb_dispute_finish(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, owner_id: int
) -> None:
    dispute_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    await state.clear()
    dispute = await DisputeRepository(session).get_by_id(dispute_id)
    if not dispute:
        await callback.answer("Dispute not found.", show_alert=True)
        return
    deal = dispute.deal
    theme, emojis, _ = await load_ui_context(session)

    admin_kb = InlineKeyboardBuilder()
    admin_kb.row(
        styled_button(
            "⚖️ Review & Resolve Dispute",
            callback_data=f"dispute:resolve_start:{dispute.id}",
            purpose="admin",
            row_index=0,
            theme=theme,
        )
    )
    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.notify_dispute_opened(dispute, deal, admin_markup=admin_kb.as_markup())

    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('disputed')} <b>Dispute Submitted</b>",
            format_dispute_card(dispute, deal, emojis),
        ),
    )
    await callback.answer("Admin notified.")


@router.callback_query(F.data.startswith("dispute:resolve_start:"))
async def cb_dispute_resolve_start(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    dispute_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    dispute = await DisputeRepository(session).get_by_id(dispute_id)
    if not dispute:
        await callback.answer("Dispute not found.", show_alert=True)
        return
    if not (
        has_permission(db_user, "can_resolve_disputes", owner_id=owner_id)
        and can_manage_deal(db_user, dispute.deal, owner_id=owner_id)
    ):
        await callback.answer("Only the assigned admin or owner can resolve this dispute.", show_alert=True)
        return
    await state.set_state(DisputeStates.resolving_note)
    await state.update_data(resolve_dispute_id=dispute.id)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('disputed')} <b>Resolve Dispute</b>",
            f"Enter the official resolution decision for Dispute #{dispute.id} (<code>{escape_html(dispute.deal.deal_code)}</code>):",
        ),
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="admin:disputes"),
    )
    await callback.answer()


@router.message(DisputeStates.resolving_note)
async def msg_dispute_resolve_note(
    message: Message, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    note = validate_text_length(message.text or "", min_len=3, max_len=2000)
    if not note:
        await message.answer("⚠️ Resolution note must be 3–2000 characters.")
        return
    data = await state.get_data()
    dispute_id = int(data["resolve_dispute_id"])
    await state.clear()

    dispute = await DisputeRepository(session).resolve(dispute_id, db_user.id, note)
    if not dispute:
        await message.answer("Dispute not found.")
        return

    deal = await DealService(session).transition_status(
        dispute.deal, DealStatus.RESOLVED, actor_id=db_user.id, details=f"Dispute #{dispute.id} resolved: {note[:200]}"
    )
    await AuditRepository(session).log(
        actor_id=db_user.id,
        action="dispute_resolved",
        target_type="dispute",
        target_id=str(dispute.id),
        metadata={"resolution": note},
    )
    notifier = NotificationService(message.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.notify_deal_event(
        deal,
        title=f"Dispute #{dispute.id} Resolved",
        subtitle=f"Decision: {note}",
    )
    await message.answer(f"✅ Dispute #{dispute.id} resolved and both parties notified.")
