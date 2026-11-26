from typing import Optional

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.repositories.config_repo import ConfigRepository
from escrow_bot.services.emoji_service import EmojiMap, EmojiService
from escrow_bot.services.theme_service import ThemeConfig, ThemeService

DEFAULT_CATEGORIES = [
    "Digital Goods & Accounts",
    "Freelance & Development",
    "Design & Media",
    "Consulting & Services",
    "Domain & Web Assets",
    "Other",
]


async def edit_or_send(
    event: Message | CallbackQuery,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    """Smoothly edit the current message on callback or send a new message."""
    if isinstance(event, CallbackQuery):
        if event.message:
            try:
                await event.message.edit_text(
                    text=text,
                    reply_markup=reply_markup,
                    parse_mode="HTML",
                )
                return
            except TelegramBadRequest as exc:
                if "message is not modified" in str(exc).lower():
                    return
            await event.message.answer(
                text=text,
                reply_markup=reply_markup,
                parse_mode="HTML",
            )
    else:
        await event.answer(text=text, reply_markup=reply_markup, parse_mode="HTML")


async def load_ui_context(
    session: AsyncSession,
) -> tuple[ThemeConfig, EmojiMap, dict]:
    """Load current button theme, custom emojis, and bot config."""
    theme = await ThemeService(session).get_theme()
    emojis = await EmojiService(session).get_map()
    configs = await ConfigRepository(session).get_all()
    return theme, emojis, configs
