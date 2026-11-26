from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.config import get_settings
from escrow_bot.database.models import User
from escrow_bot.database.repositories.broadcast_repo import BroadcastRepository
from escrow_bot.handlers.common import edit_or_send, load_ui_context
from escrow_bot.keyboards.themes import styled_button
from escrow_bot.keyboards.user import cancel_back_keyboard
from escrow_bot.services.broadcast_service import BroadcastService
from escrow_bot.states.admin_states import BroadcastStates
from escrow_bot.utils.formatting import escape_html, format_dt, format_section
from escrow_bot.utils.permissions import has_permission

router = Router(name="broadcast")

SEGMENTS = [
    ("All Users", "all", "home"),
    ("Active Users (30d)", "active", "lightning"),
    ("Selected User IDs", "selected", "settings"),
    ("Buyer Group", "buyers", "buyer"),
    ("Seller Group", "sellers", "seller"),
    ("Admins & Staff", "admins", "admin"),
]


async def _show_broadcast_menu(
    event: Message | CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    await state.clear()
    theme, emojis, _ = await load_ui_context(session)
    builder = InlineKeyboardBuilder()
    for i in range(0, len(SEGMENTS), 2):
        row = [
            styled_button(
                label,
                callback_data=f"bcast:seg:{seg}",
                purpose="navigation",
                row_index=i // 2,
                theme=theme,
                emoji_key=ek,
                emojis=emojis,
            )
            for label, seg, ek in SEGMENTS[i : i + 2]
        ]
        builder.row(*row)
    builder.row(
        styled_button("Broadcast History", callback_data="bcast:history", purpose="view_details", row_index=3, theme=theme, emoji_key="attachment", emojis=emojis),
        styled_button("Back to Admin", callback_data="admin:home", purpose="back", row_index=3, theme=theme, emoji_key="refresh", emojis=emojis),
    )
    await edit_or_send(
        event,
        format_section(f"{emojis.render('notifications')} <b>Broadcast Manager</b>", "Select the target audience segment:"),
        reply_markup=builder.as_markup(),
    )


@router.message(Command("broadcast"))
async def cmd_broadcast(
    message: Message, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not has_permission(db_user, "can_broadcast", owner_id=owner_id):
        await message.answer("⛔ You do not have broadcast permission.")
        return
    await _show_broadcast_menu(message, state, session)


@router.callback_query(F.data == "admin:broadcast")
async def cb_admin_broadcast(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not has_permission(db_user, "can_broadcast", owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    await _show_broadcast_menu(callback, state, session)
    await callback.answer()


@router.callback_query(F.data == "bcast:history")
async def cb_bcast_history(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not has_permission(db_user, "can_broadcast", owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    records = await BroadcastRepository(session).list_recent(limit=10)
    lines = [
        f"• <b>#{r.id}</b> [{escape_html(r.target_segment)}] — Sent: <code>{r.sent_count}/{r.total_targets}</code> | Failed: <code>{r.failed_count}</code> | Blocked: <code>{r.blocked_count}</code> ({format_dt(r.created_at)})"
        for r in records
    ]
    theme, _, _ = await load_ui_context(session)
    builder = InlineKeyboardBuilder()
    builder.row(styled_button("⬅️ Back", callback_data="admin:broadcast", purpose="back", theme=theme))
    await edit_or_send(
        callback,
        format_section("📜 <b>Broadcast History</b>", "\n".join(lines) or "No broadcasts sent yet."),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("bcast:seg:"))
async def cb_bcast_segment(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not has_permission(db_user, "can_broadcast", owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    segment = callback.data.split(":")[2]  # type: ignore[union-attr]
    await state.update_data(segment=segment, selected_ids=None)
    theme, emojis, _ = await load_ui_context(session)
    kb = cancel_back_keyboard(theme, emojis, cancel_cb="admin:home", back_cb="admin:broadcast")
    if segment == "selected":
        await state.set_state(BroadcastStates.entering_selected_ids)
        await edit_or_send(callback, f"{emojis.render('settings')} Enter comma-separated Telegram User IDs:", reply_markup=kb)
    else:
        await state.set_state(BroadcastStates.entering_content)
        await edit_or_send(
            callback,
            f"{emojis.render('notifications')} Send the broadcast content now.\nSupported: <b>Text</b>, <b>Photo</b>, <b>Video</b>, <b>Document</b>, or <b>Animation (GIF)</b> with optional caption.",
            reply_markup=kb,
        )
    await callback.answer()


@router.message(BroadcastStates.entering_selected_ids)
async def msg_bcast_selected_ids(message: Message, state: FSMContext) -> None:
    ids = [int(x.strip()) for x in (message.text or "").split(",") if x.strip().isdigit()]
    if not ids:
        await message.answer("⚠️ Please provide at least one valid numeric User ID.")
        return
    await state.update_data(selected_ids=ids)
    await state.set_state(BroadcastStates.entering_content)
    await message.answer(
        f"✅ Selected {len(ids)} user(s). Now send the broadcast message or media:",
        parse_mode="HTML",
    )


@router.message(BroadcastStates.entering_content)
async def msg_bcast_content(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    content_type = "text"
    media_file_id = None
    text = message.html_text if (message.text or message.caption) else None

    if message.photo:
        content_type = "photo"
        media_file_id = message.photo[-1].file_id
    elif message.video:
        content_type = "video"
        media_file_id = message.video.file_id
    elif message.document:
        content_type = "document"
        media_file_id = message.document.file_id
    elif message.animation:
        content_type = "animation"
        media_file_id = message.animation.file_id
    elif not message.text:
        await message.answer("⚠️ Unsupported media type.")
        return

    await state.update_data(content_type=content_type, media_file_id=media_file_id, text=text)
    await state.set_state(BroadcastStates.confirming)

    data = await state.get_data()
    targets = await BroadcastService(message.bot, session).resolve_targets(
        data["segment"], selected_ids=data.get("selected_ids")
    )
    theme, _, _ = await load_ui_context(session)
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button("✅ Send Broadcast", callback_data="bcast:confirm", purpose="confirm", row_index=0, theme=theme),
        styled_button("❌ Cancel", callback_data="bcast:cancel", purpose="cancel", row_index=0, theme=theme),
    )
    await message.answer(
        format_section(
            "👁️ <b>Broadcast Preview & Confirmation</b>",
            f"<b>Target Segment:</b> <code>{escape_html(data['segment'])}</code>\n"
            f"<b>Content Type:</b> <code>{escape_html(content_type)}</code>\n"
            f"<b>Estimated Recipients:</b> <code>{len(targets)}</code>\n\n"
            f"<b>Preview Text:</b>\n{text or '<i>(media only)</i>'}",
        ),
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )


@router.callback_query(BroadcastStates.confirming, F.data == "bcast:cancel")
async def cb_bcast_cancel(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    await state.clear()
    theme, _, _ = await load_ui_context(session)
    builder = InlineKeyboardBuilder()
    builder.row(styled_button("⬅️ Back to Admin", callback_data="admin:home", purpose="back", theme=theme))
    await edit_or_send(callback, "❌ Broadcast cancelled.", reply_markup=builder.as_markup())
    await callback.answer("Cancelled.")


@router.callback_query(BroadcastStates.confirming, F.data == "bcast:confirm")
async def cb_bcast_confirm(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User
) -> None:
    data = await state.get_data()
    await state.clear()
    await edit_or_send(callback, "📤 <b>Sending broadcast...</b> Please wait.")
    await callback.answer()

    svc = BroadcastService(
        callback.bot, session, batch_delay=get_settings().broadcast_batch_delay
    )
    record = await svc.send_broadcast(
        sender_id=db_user.id,
        segment=data["segment"],
        content_type=data["content_type"],
        text=data.get("text"),
        media_file_id=data.get("media_file_id"),
        selected_ids=data.get("selected_ids"),
    )
    theme, _, _ = await load_ui_context(session)
    builder = InlineKeyboardBuilder()
    builder.row(styled_button("⬅️ Back to Admin", callback_data="admin:home", purpose="back", theme=theme))
    await edit_or_send(
        callback,
        format_section(
            "✅ <b>Broadcast Completed</b>",
            f"• <b>Total Targets:</b> <code>{record.total_targets}</code>\n"
            f"• <b>Delivered:</b> <code>{record.sent_count}</code>\n"
            f"• <b>Blocked Bot:</b> <code>{record.blocked_count}</code>\n"
            f"• <b>Failed:</b> <code>{record.failed_count}</code>",
        ),
        reply_markup=builder.as_markup(),
    )
