from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import User
from escrow_bot.handlers.common import edit_or_send, load_ui_context
from escrow_bot.keyboards.user import user_settings_keyboard
from escrow_bot.services.deal_service import get_enabled_currencies
from escrow_bot.utils.formatting import format_section

router = Router(name="settings")


async def _render_settings(event: Message | CallbackQuery, session: AsyncSession, db_user: User) -> None:
    theme, emojis, _ = await load_ui_context(session)
    text = format_section(
        f"{emojis.render('settings')} <b>Account Settings</b>",
        "Customize your notification preferences and default display currency below.",
    )
    await edit_or_send(event, text, reply_markup=user_settings_keyboard(db_user, theme, emojis))


@router.message(Command("settings"))
async def cmd_settings(message: Message, session: AsyncSession, db_user: User) -> None:
    await _render_settings(message, session, db_user)


@router.callback_query(F.data == "settings:menu")
async def cb_settings_menu(callback: CallbackQuery, session: AsyncSession, db_user: User) -> None:
    await _render_settings(callback, session, db_user)
    await callback.answer()


@router.callback_query(F.data.startswith("settings:toggle:"))
async def cb_settings_toggle(callback: CallbackQuery, session: AsyncSession, db_user: User) -> None:
    field = callback.data.split(":")[2]  # type: ignore[union-attr]
    if field in {"notify_deals", "notify_disputes", "notify_broadcasts"}:
        setattr(db_user, field, not getattr(db_user, field))
        await session.flush()
    await _render_settings(callback, session, db_user)
    await callback.answer("Preference updated.")


@router.callback_query(F.data == "settings:cycle_currency")
async def cb_settings_currency(callback: CallbackQuery, session: AsyncSession, db_user: User) -> None:
    _, _, configs = await load_ui_context(session)
    enabled = get_enabled_currencies(configs)
    cur = db_user.preferred_currency.upper()
    idx = (enabled.index(cur) + 1) % len(enabled) if cur in enabled else 0
    db_user.preferred_currency = enabled[idx]
    await session.flush()
    await _render_settings(callback, session, db_user)
    await callback.answer(f"Default currency set to {db_user.preferred_currency}")
