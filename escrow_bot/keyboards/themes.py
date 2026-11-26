from typing import Optional

from aiogram.types import InlineKeyboardButton

from escrow_bot.services.emoji_service import EmojiMap
from escrow_bot.services.theme_service import ThemeConfig

_SUPPORTS_STYLE = "style" in getattr(InlineKeyboardButton, "model_fields", {})
_SUPPORTS_ICON = "icon_custom_emoji_id" in getattr(InlineKeyboardButton, "model_fields", {})


def styled_button(
    text: str,
    callback_data: Optional[str] = None,
    url: Optional[str] = None,
    purpose: str = "navigation",
    row_index: int = 0,
    theme: Optional[ThemeConfig] = None,
    emoji_key: Optional[str] = None,
    emojis: Optional[EmojiMap] = None,
) -> InlineKeyboardButton:
    """Build an InlineKeyboardButton with theme-resolved native style and optional custom emoji icon."""
    kwargs: dict = {"text": text}
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if url is not None:
        kwargs["url"] = url

    resolved_style = theme.resolve_style(purpose=purpose, row_index=row_index) if theme else None
    if resolved_style in {"primary", "success", "danger"}:
        if _SUPPORTS_STYLE:
            kwargs["style"] = resolved_style
        else:
            # Pydantic extra fields in Aiogram 3 pass through to Bot API JSON
            kwargs["style"] = resolved_style

    if emoji_key and emojis:
        icon_id = emojis.button_icon(emoji_key)
        if icon_id:
            kwargs["icon_custom_emoji_id"] = icon_id

    try:
        return InlineKeyboardButton(**kwargs)
    except Exception:
        # Fallback if strict validation rejects extra Bot API fields on older aiogram builds
        kwargs.pop("style", None)
        kwargs.pop("icon_custom_emoji_id", None)
        return InlineKeyboardButton(**kwargs)
