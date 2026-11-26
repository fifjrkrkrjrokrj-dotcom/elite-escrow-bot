from typing import Optional, Sequence

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from escrow_bot.database.models import Deal, DealStatus, User
from escrow_bot.keyboards.themes import styled_button
from escrow_bot.services.emoji_service import EMOJI_KEYS, EmojiMap
from escrow_bot.services.theme_service import BUTTON_PURPOSES, NATIVE_STYLES, THEME_PRESETS, ThemeConfig


def admin_dashboard_keyboard(
    theme: ThemeConfig, emojis: EmojiMap, is_owner_user: bool
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "User Management",
            callback_data="admin:users:0",
            purpose="admin",
            row_index=0,
            theme=theme,
            emoji_key="home",
            emojis=emojis,
        ),
        styled_button(
            "Deal Management",
            callback_data="admin:deals_menu",
            purpose="admin",
            row_index=0,
            theme=theme,
            emoji_key="escrow",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "Broadcast System",
            callback_data="admin:broadcast",
            purpose="create_deal",
            row_index=1,
            theme=theme,
            emoji_key="notifications",
            emojis=emojis,
        ),
        styled_button(
            "Open Disputes",
            callback_data="admin:disputes",
            purpose="decline",
            row_index=1,
            theme=theme,
            emoji_key="disputed",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "Analytics & CSV",
            callback_data="admin:analytics",
            purpose="navigation",
            row_index=2,
            theme=theme,
            emoji_key="statistics",
            emojis=emojis,
        ),
        styled_button(
            "Admin Staff",
            callback_data="admin:staff",
            purpose="navigation",
            row_index=2,
            theme=theme,
            emoji_key="admin",
            emojis=emojis,
        ),
    )
    if is_owner_user:
        builder.row(
            styled_button(
                "Add Admin",
                callback_data="admin:staff_add",
                purpose="accept",
                row_index=3,
                theme=theme,
                emoji_key="success",
                emojis=emojis,
            ),
            styled_button(
                "Remove Admin",
                callback_data="admin:staff_rem",
                purpose="decline",
                row_index=3,
                theme=theme,
                emoji_key="failed",
                emojis=emojis,
            ),
        )
        builder.row(
            styled_button(
                "Bot Configuration",
                callback_data="admin:config",
                purpose="create_deal",
                row_index=4,
                theme=theme,
                emoji_key="settings",
                emojis=emojis,
            ),
            styled_button(
                "Button Themes",
                callback_data="admin:themes",
                purpose="navigation",
                row_index=4,
                theme=theme,
                emoji_key="welcome",
                emojis=emojis,
            ),
        )
        builder.row(
            styled_button(
                "Custom Emoji Manager",
                callback_data="admin:emojis",
                purpose="navigation",
                row_index=5,
                theme=theme,
                emoji_key="welcome",
                emojis=emojis,
            )
        )
    builder.row(
        styled_button(
            "Refresh",
            callback_data="admin:home",
            purpose="refresh",
            row_index=6,
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        ),
        styled_button(
            "Main Menu",
            callback_data="nav:home",
            purpose="back",
            row_index=6,
            theme=theme,
            emoji_key="home",
            emojis=emojis,
        ),
    )
    return builder.as_markup()


def admin_deals_menu_keyboard(
    theme: ThemeConfig, emojis: Optional[EmojiMap] = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    filters = [
        ("All Deals", "all", "escrow"),
        ("Active", "active", "lightning"),
        ("Pending", "pending", "pending"),
        ("Completed", "completed", "completed"),
        ("Cancelled", "cancelled", "failed"),
        ("Disputed", "disputed", "disputed"),
        ("Unassigned", "unassigned", "warning"),
        ("Assigned", "assigned", "admin"),
    ]
    for i in range(0, len(filters), 2):
        row_btns = [
            styled_button(
                label,
                callback_data=f"admin:deals_list:{key}:0",
                purpose="navigation",
                row_index=i // 2,
                theme=theme,
                emoji_key=ek,
                emojis=emojis,
            )
            for label, key, ek in filters[i : i + 2]
        ]
        builder.row(*row_btns)
    builder.row(
        styled_button(
            "Search by Deal ID",
            callback_data="admin:deal_search",
            purpose="create_deal",
            row_index=4,
            theme=theme,
            emoji_key="statistics",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            "Back to Admin",
            callback_data="admin:home",
            purpose="back",
            row_index=5,
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def admin_deal_list_keyboard(
    deals: Sequence[Deal],
    filter_key: str,
    page: int,
    total: int,
    page_size: int,
    theme: ThemeConfig,
    emojis: Optional[EmojiMap] = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for idx, d in enumerate(deals):
        builder.row(
            styled_button(
                f"{d.deal_code} | {d.amount} {d.currency} [{d.status.value}]",
                callback_data=f"admin:deal_view:{d.id}",
                purpose="view_details",
                row_index=idx,
                theme=theme,
                emoji_key="escrow",
                emojis=emojis,
            )
        )
    nav = []
    if page > 0:
        nav.append(
            styled_button(
                "Prev",
                callback_data=f"admin:deals_list:{filter_key}:{page - 1}",
                purpose="navigation",
                row_index=len(deals),
                theme=theme,
            )
        )
    if (page + 1) * page_size < total:
        nav.append(
            styled_button(
                "Next",
                callback_data=f"admin:deals_list:{filter_key}:{page + 1}",
                purpose="navigation",
                row_index=len(deals),
                theme=theme,
            )
        )
    if nav:
        builder.row(*nav)
    builder.row(
        styled_button(
            "Back",
            callback_data="admin:deals_menu",
            purpose="back",
            row_index=len(deals) + 1,
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def admin_deal_manage_keyboard(
    deal: Deal, theme: ThemeConfig, is_owner_user: bool, emojis: Optional[EmojiMap] = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    row = 0
    if deal.status == DealStatus.ASSIGNED:
        builder.row(
            styled_button(
                "Activate Deal",
                callback_data=f"admin:deal_activate:{deal.id}",
                purpose="accept",
                row_index=row,
                theme=theme,
                emoji_key="lightning",
                emojis=emojis,
            )
        )
        row += 1
    if deal.status in {
        DealStatus.ASSIGNED,
        DealStatus.ACTIVE,
        DealStatus.DELIVERY_PENDING,
        DealStatus.UNDER_REVIEW,
        DealStatus.DISPUTED,
    }:
        builder.row(
            styled_button(
                "Cancel Deal",
                callback_data=f"admin:deal_status:{deal.id}:CANCELLED",
                purpose="decline",
                row_index=row,
                theme=theme,
                emoji_key="failed",
                emojis=emojis,
            ),
        )
        row += 1
    builder.row(
        styled_button(
            "View Deal Logs",
            callback_data=f"admin:deal_logs:{deal.id}",
            purpose="view_details",
            row_index=row,
            theme=theme,
            emoji_key="attachment",
            emojis=emojis,
        )
    )
    row += 1
    if is_owner_user and deal.status not in {DealStatus.COMPLETED, DealStatus.CANCELLED}:
        builder.row(
            styled_button(
                "Reassign Deal",
                callback_data=f"admin:deal_reassign:{deal.id}",
                purpose="admin",
                row_index=row,
                theme=theme,
                emoji_key="refresh",
                emojis=emojis,
            )
        )
        row += 1
    builder.row(
        styled_button(
            "Back to Deals",
            callback_data="admin:deals_menu",
            purpose="back",
            row_index=row,
            theme=theme,
            emoji_key="home",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def admin_users_keyboard(
    users: Sequence[User],
    page: int,
    total: int,
    page_size: int,
    theme: ThemeConfig,
    emojis: Optional[EmojiMap] = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "Search User",
            callback_data="admin:user_search",
            purpose="create_deal",
            row_index=0,
            theme=theme,
            emoji_key="statistics",
            emojis=emojis,
        )
    )
    for idx, u in enumerate(users, start=1):
        prefix = "[BANNED] " if u.is_banned else ""
        label = f"{prefix}@{u.username or u.id} ({u.role.value})"
        builder.row(
            styled_button(
                label,
                callback_data=f"admin:user_view:{u.id}",
                purpose="view_details",
                row_index=idx,
                theme=theme,
                emoji_key="home",
                emojis=emojis,
            )
        )
    nav = []
    if page > 0:
        nav.append(
            styled_button(
                "Prev",
                callback_data=f"admin:users:{page - 1}",
                purpose="navigation",
                row_index=len(users) + 1,
                theme=theme,
            )
        )
    if (page + 1) * page_size < total:
        nav.append(
            styled_button(
                "Next",
                callback_data=f"admin:users:{page + 1}",
                purpose="navigation",
                row_index=len(users) + 1,
                theme=theme,
            )
        )
    if nav:
        builder.row(*nav)
    builder.row(
        styled_button(
            "Back to Admin",
            callback_data="admin:home",
            purpose="back",
            row_index=len(users) + 2,
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def admin_user_detail_keyboard(
    target: User, theme: ThemeConfig, emojis: Optional[EmojiMap] = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "Unban User" if target.is_banned else "Ban User",
            callback_data=f"admin:user_toggle_ban:{target.id}",
            purpose="accept" if target.is_banned else "decline",
            row_index=0,
            theme=theme,
            emoji_key="success" if target.is_banned else "failed",
            emojis=emojis,
        ),
        styled_button(
            "Unrestrict" if target.is_restricted else "Restrict",
            callback_data=f"admin:user_toggle_restrict:{target.id}",
            purpose="accept" if target.is_restricted else "decline",
            row_index=0,
            theme=theme,
            emoji_key="warning",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "Add Admin Note",
            callback_data=f"admin:user_note:{target.id}",
            purpose="navigation",
            row_index=1,
            theme=theme,
            emoji_key="attachment",
            emojis=emojis,
        ),
        styled_button(
            "Deal History",
            callback_data=f"admin:user_deals:{target.id}",
            purpose="view_details",
            row_index=1,
            theme=theme,
            emoji_key="escrow",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "Back to Users",
            callback_data="admin:users:0",
            purpose="back",
            row_index=2,
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def admin_config_keyboard(
    maintenance_mode: bool, theme: ThemeConfig, emojis: Optional[EmojiMap] = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    items = [
        ("Set Admin Group ID", "admin:cfg:admin_group_id", "admin"),
        ("Set Vouch Channel ID", "admin:cfg:vouch_channel", "completed"),
        ("Manage Main Group (Start Menu)", "admin:cfg:main_groups", "plane"),
        ("Manage Escrow Room GCs (Auto-Link)", "admin:cfg:escrow_rooms", "escrow"),
        ("Manage Escrow Room Links (Static)", "admin:cfg:escrow_groups", "attachment"),
        ("Currencies & Fee Tiers", "admin:cfg:currencies", "coin"),
        ("Default Escrow Fee (%)", "admin:cfg:fee_percent", "coin"),
        ("Auto-Cancel Timeout (min)", "admin:cfg:auto_cancel", "pending"),
        ("Set Support Username", "admin:cfg:support_username", "support"),
        ("Set Bot Name", "admin:cfg:bot_name", "welcome"),
        ("Set Welcome Message", "admin:cfg:welcome_message", "notifications"),
        ("Configure Categories", "admin:cfg:categories", "escrow"),
        ("Configure Currency", "admin:cfg:currency", "coin"),
        ("Request Template", "admin:cfg:request_template", "attachment"),
        (
            f"Maintenance: {'ON' if maintenance_mode else 'OFF'}",
            "admin:cfg:toggle_maintenance",
            "settings",
        ),
    ]
    for idx, (label, cb, ek) in enumerate(items):
        builder.row(
            styled_button(
                label,
                callback_data=cb,
                purpose="navigation",
                row_index=idx,
                theme=theme,
                emoji_key=ek,
                emojis=emojis,
            )
        )
    builder.row(
        styled_button(
            "Back to Admin",
            callback_data="admin:home",
            purpose="back",
            row_index=len(items),
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def admin_theme_keyboard(
    theme: ThemeConfig, emojis: Optional[EmojiMap] = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for i in range(0, len(THEME_PRESETS), 2):
        row = []
        for preset in THEME_PRESETS[i : i + 2]:
            mark = " [ACTIVE]" if theme.preset == preset else ""
            row.append(
                styled_button(
                    f"{preset}{mark}",
                    callback_data=f"admin:theme_preset:{preset}",
                    purpose="create_deal" if theme.preset == preset else "navigation",
                    row_index=i // 2,
                    theme=theme,
                )
            )
        builder.row(*row)
    builder.row(
        styled_button(
            "Customize Button Purposes",
            callback_data="admin:theme_custom",
            purpose="admin",
            row_index=3,
            theme=theme,
            emoji_key="settings",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            "Preview Keyboard",
            callback_data="admin:theme_preview",
            purpose="view_details",
            row_index=4,
            theme=theme,
            emoji_key="welcome",
            emojis=emojis,
        ),
        styled_button(
            "Reset Theme",
            callback_data="admin:theme_reset",
            purpose="decline",
            row_index=4,
            theme=theme,
            emoji_key="failed",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "Back to Admin",
            callback_data="admin:home",
            purpose="back",
            row_index=5,
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def admin_theme_purposes_keyboard(theme: ThemeConfig) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for idx, purpose in enumerate(BUTTON_PURPOSES):
        cur = theme.resolve_style(purpose=purpose, row_index=idx) or "default"
        builder.row(
            styled_button(
                f"{purpose} -> {cur}",
                callback_data=f"admin:theme_purpose:{purpose}",
                purpose=purpose,
                row_index=idx,
                theme=theme,
            )
        )
    builder.row(
        styled_button(
            "Back to Themes",
            callback_data="admin:themes",
            purpose="back",
            row_index=len(BUTTON_PURPOSES),
            theme=theme,
        )
    )
    return builder.as_markup()


def admin_theme_style_pick_keyboard(purpose: str, theme: ThemeConfig) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for idx, style in enumerate(NATIVE_STYLES):
        label = (style or "NONE (default)").upper()
        cb_val = style or "none"
        builder.row(
            styled_button(
                label,
                callback_data=f"admin:theme_set:{purpose}:{cb_val}",
                purpose="navigation",
                row_index=idx,
                theme=theme,
            )
        )
    builder.row(
        styled_button(
            "Back",
            callback_data="admin:theme_custom",
            purpose="back",
            row_index=len(NATIVE_STYLES),
            theme=theme,
        )
    )
    return builder.as_markup()


def admin_emoji_list_keyboard(
    custom_ids: dict[str, str | None], theme: ThemeConfig, emojis: Optional[EmojiMap] = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for i in range(0, len(EMOJI_KEYS), 2):
        row = []
        for key in EMOJI_KEYS[i : i + 2]:
            status_tag = "[ON]" if custom_ids.get(key) else "[OFF]"
            row.append(
                styled_button(
                    f"{key} {status_tag}",
                    callback_data=f"admin:emoji_edit:{key}",
                    purpose="navigation",
                    row_index=i // 2,
                    theme=theme,
                    emoji_key=key,
                    emojis=emojis,
                )
            )
        builder.row(*row)
    builder.row(
        styled_button(
            "Test Emoji Rendering",
            callback_data="admin:emoji_test",
            purpose="view_details",
            row_index=13,
            theme=theme,
            emoji_key="welcome",
            emojis=emojis,
        ),
        styled_button(
            "Reset Emojis",
            callback_data="admin:emoji_reset",
            purpose="decline",
            row_index=13,
            theme=theme,
            emoji_key="failed",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "Back to Admin",
            callback_data="admin:home",
            purpose="back",
            row_index=14,
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        )
    )
    return builder.as_markup()
