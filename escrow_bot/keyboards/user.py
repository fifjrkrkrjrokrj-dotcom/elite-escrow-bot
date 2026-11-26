from typing import Optional

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from escrow_bot.database.models import User
from escrow_bot.keyboards.themes import styled_button
from escrow_bot.services.emoji_service import EmojiMap
from escrow_bot.services.theme_service import ThemeConfig


def main_menu_keyboard(
    theme: ThemeConfig,
    emojis: EmojiMap,
    is_staff_member: bool = False,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "Create Escrow",
            callback_data="deal:create",
            purpose="create_deal",
            row_index=0,
            theme=theme,
            emoji_key="escrow",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            "My Active Deals",
            callback_data="deals:list:active:0",
            purpose="navigation",
            row_index=1,
            theme=theme,
            emoji_key="lightning",
            emojis=emojis,
        ),
        styled_button(
            "Pending Deals",
            callback_data="deals:list:pending:0",
            purpose="navigation",
            row_index=1,
            theme=theme,
            emoji_key="pending",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "Deal History",
            callback_data="deals:list:history:0",
            purpose="navigation",
            row_index=2,
            theme=theme,
            emoji_key="attachment",
            emojis=emojis,
        ),
        styled_button(
            "My Statistics",
            callback_data="user:stats",
            purpose="navigation",
            row_index=2,
            theme=theme,
            emoji_key="statistics",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "User Profile",
            callback_data="user:profile",
            purpose="navigation",
            row_index=3,
            theme=theme,
            emoji_key="home",
            emojis=emojis,
        ),
        styled_button(
            "Referral System",
            callback_data="user:referrals",
            purpose="navigation",
            row_index=3,
            theme=theme,
            emoji_key="heart",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "Support Center",
            callback_data="user:support",
            purpose="navigation",
            row_index=4,
            theme=theme,
            emoji_key="support",
            emojis=emojis,
        ),
        styled_button(
            "Rules & FAQ",
            callback_data="user:rules",
            purpose="navigation",
            row_index=4,
            theme=theme,
            emoji_key="security",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "Main Group",
            callback_data="user:main_groups",
            purpose="navigation",
            row_index=5,
            theme=theme,
            emoji_key="plane",
            emojis=emojis,
        ),
        styled_button(
            "Settings",
            callback_data="settings:menu",
            purpose="navigation",
            row_index=5,
            theme=theme,
            emoji_key="settings",
            emojis=emojis,
        ),
    )
    if is_staff_member:
        builder.row(
            styled_button(
                "Admin Panel",
                callback_data="admin:home",
                purpose="admin",
                row_index=6,
                theme=theme,
                emoji_key="admin",
                emojis=emojis,
            )
        )
    return builder.as_markup()


def back_home_keyboard(
    theme: ThemeConfig, emojis: EmojiMap, back_cb: str = "nav:home"
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "Back",
            callback_data=back_cb,
            purpose="back",
            row_index=0,
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def cancel_back_keyboard(
    theme: ThemeConfig,
    emojis: EmojiMap,
    cancel_cb: str = "nav:home",
    back_cb: Optional[str] = None,
) -> InlineKeyboardMarkup:
    """Standard Cancel and optional Back keyboard for FSM prompts."""
    builder = InlineKeyboardBuilder()
    row = []
    if back_cb:
        row.append(
            styled_button(
                "Back",
                callback_data=back_cb,
                purpose="back",
                row_index=0,
                theme=theme,
                emoji_key="refresh",
                emojis=emojis,
            )
        )
    row.append(
        styled_button(
            "Cancel",
            callback_data=cancel_cb,
            purpose="cancel",
            row_index=0,
            theme=theme,
            emoji_key="failed",
            emojis=emojis,
        )
    )
    builder.row(*row)
    return builder.as_markup()


def user_settings_keyboard(
    user: User, theme: ThemeConfig, emojis: EmojiMap
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    d_state = "ON" if user.notify_deals else "OFF"
    disp_state = "ON" if user.notify_disputes else "OFF"
    b_state = "ON" if user.notify_broadcasts else "OFF"
    builder.row(
        styled_button(
            f"Deal Notifications: {d_state}",
            callback_data="settings:toggle:notify_deals",
            purpose="navigation",
            row_index=0,
            theme=theme,
            emoji_key="notifications",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            f"Dispute Notifications: {disp_state}",
            callback_data="settings:toggle:notify_disputes",
            purpose="navigation",
            row_index=1,
            theme=theme,
            emoji_key="disputed",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            f"Announcements: {b_state}",
            callback_data="settings:toggle:notify_broadcasts",
            purpose="navigation",
            row_index=2,
            theme=theme,
            emoji_key="notifications",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            f"Default Currency: {user.preferred_currency}",
            callback_data="settings:cycle_currency",
            purpose="navigation",
            row_index=3,
            theme=theme,
            emoji_key="coin",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            "Back to Menu",
            callback_data="nav:home",
            purpose="back",
            row_index=4,
            theme=theme,
            emoji_key="home",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def support_keyboard(
    support_username: Optional[str], theme: ThemeConfig, emojis: EmojiMap
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if support_username:
        clean = support_username.lstrip("@")
        builder.row(
            styled_button(
                f"Message @{clean}",
                url=f"https://t.me/{clean}",
                purpose="create_deal",
                row_index=0,
                theme=theme,
                emoji_key="support",
                emojis=emojis,
            )
        )
    builder.row(
        styled_button(
            "Back to Menu",
            callback_data="nav:home",
            purpose="back",
            row_index=1,
            theme=theme,
            emoji_key="home",
            emojis=emojis,
        )
    )
    return builder.as_markup()
