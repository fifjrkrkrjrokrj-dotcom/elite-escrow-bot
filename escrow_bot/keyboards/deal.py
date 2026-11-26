from typing import Sequence

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from escrow_bot.database.models import Deal, DealStatus, User
from escrow_bot.keyboards.themes import styled_button
from escrow_bot.services.emoji_service import EmojiMap
from escrow_bot.services.theme_service import ThemeConfig
from escrow_bot.utils.permissions import is_deal_party


def deal_role_keyboard(theme: ThemeConfig, emojis: EmojiMap) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "I am the Buyer",
            callback_data="deal:role:buyer",
            purpose="create_deal",
            row_index=0,
            theme=theme,
            emoji_key="buyer",
            emojis=emojis,
        ),
        styled_button(
            "I am the Seller",
            callback_data="deal:role:seller",
            purpose="create_deal",
            row_index=0,
            theme=theme,
            emoji_key="seller",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "Back",
            callback_data="nav:home",
            purpose="back",
            row_index=1,
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        ),
        styled_button(
            "Cancel",
            callback_data="deal:create:cancel",
            purpose="cancel",
            row_index=1,
            theme=theme,
            emoji_key="failed",
            emojis=emojis,
        ),
    )
    return builder.as_markup()


def deal_categories_keyboard(
    categories: list[str], theme: ThemeConfig, emojis: EmojiMap | None = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for idx, cat in enumerate(categories):
        builder.row(
            styled_button(
                cat,
                callback_data=f"deal:cat:{cat[:40]}",
                purpose="navigation",
                row_index=idx,
                theme=theme,
                emoji_key="escrow",
                emojis=emojis,
            )
        )
    builder.row(
        styled_button(
            "Cancel",
            callback_data="deal:create:cancel",
            purpose="cancel",
            row_index=len(categories),
            theme=theme,
            emoji_key="failed",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def deal_currency_keyboard(
    theme: ThemeConfig,
    emojis: EmojiMap,
    enabled_currencies: list[str] | None = None,
) -> InlineKeyboardMarkup:
    """Currency / Amount mode selector showing only owner-enabled currencies."""
    builder = InlineKeyboardBuilder()
    currency_labels = {
        "INR": ("INR", "seller"),
        "USDT": ("USDT", "seller"),
        "TON": ("TON (Gram)", "coin"),
        "BTC": ("BTC", "lightning"),
        "ETH": ("ETH", "lightning"),
        "EUR": ("EUR", "seller"),
        "GBP": ("GBP", "seller"),
    }
    active = enabled_currencies or ["INR", "USDT", "TON"]
    modes = [
        (currency_labels.get(c, (c, "coin"))[0], c, currency_labels.get(c, (c, "coin"))[1])
        for c in active
    ]
    for i in range(0, len(modes), 2):
        row = [
            styled_button(
                label,
                callback_data=f"deal:cur:{code}",
                purpose="navigation",
                row_index=i // 2,
                theme=theme,
                emoji_key=ek,
                emojis=emojis,
            )
            for label, code, ek in modes[i : i + 2]
        ]
        builder.row(*row)
    builder.row(
        styled_button(
            "Cancel",
            callback_data="deal:create:cancel",
            purpose="cancel",
            row_index=(len(modes) + 1) // 2,
            theme=theme,
            emoji_key="failed",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def counterparty_invite_keyboard(
    deal_id: int, theme: ThemeConfig, emojis: EmojiMap
) -> InlineKeyboardMarkup:
    """Action keyboard sent directly to the invited counterparty."""
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "Approve Agreement",
            callback_data=f"deal:approve:{deal_id}",
            purpose="accept",
            row_index=0,
            theme=theme,
            emoji_key="success",
            emojis=emojis,
        ),
        styled_button(
            "Decline",
            callback_data=f"deal:cancel_confirm:{deal_id}",
            purpose="decline",
            row_index=0,
            theme=theme,
            emoji_key="failed",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "View Deal Details",
            callback_data=f"deal:view:{deal_id}",
            purpose="view_details",
            row_index=1,
            theme=theme,
            emoji_key="escrow",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def deal_terms_skip_keyboard(
    theme: ThemeConfig, emojis: EmojiMap | None = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "Skip Terms",
            callback_data="deal:terms:skip",
            purpose="navigation",
            row_index=0,
            theme=theme,
            emoji_key="plane",
            emojis=emojis,
        ),
        styled_button(
            "Cancel",
            callback_data="deal:create:cancel",
            purpose="cancel",
            row_index=0,
            theme=theme,
            emoji_key="failed",
            emojis=emojis,
        ),
    )
    return builder.as_markup()


def deal_review_keyboard(theme: ThemeConfig, emojis: EmojiMap) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "Submit Deal Request",
            callback_data="deal:submit",
            purpose="confirm",
            row_index=0,
            theme=theme,
            emoji_key="success",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            "Cancel",
            callback_data="deal:create:cancel",
            purpose="cancel",
            row_index=1,
            theme=theme,
            emoji_key="failed",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def deal_list_keyboard(
    deals: Sequence[Deal],
    category_key: str,
    page: int,
    total_count: int,
    page_size: int,
    theme: ThemeConfig,
    emojis: EmojiMap,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for idx, deal in enumerate(deals):
        builder.row(
            styled_button(
                f"{deal.deal_code} • {deal.amount} {deal.currency} [{deal.status.value}]",
                callback_data=f"deal:view:{deal.id}",
                purpose="view_details",
                row_index=idx,
                theme=theme,
                emoji_key="escrow",
                emojis=emojis,
            )
        )
    nav_row = []
    if page > 0:
        nav_row.append(
            styled_button(
                "Prev",
                callback_data=f"deals:list:{category_key}:{page - 1}",
                purpose="navigation",
                row_index=len(deals),
                theme=theme,
            )
        )
    if (page + 1) * page_size < total_count:
        nav_row.append(
            styled_button(
                "Next",
                callback_data=f"deals:list:{category_key}:{page + 1}",
                purpose="navigation",
                row_index=len(deals),
                theme=theme,
            )
        )
    if nav_row:
        builder.row(*nav_row)
    builder.row(
        styled_button(
            "Back to Menu",
            callback_data="nav:home",
            purpose="back",
            row_index=len(deals) + 1,
            theme=theme,
            emoji_key="home",
            emojis=emojis,
        )
    )
    return builder.as_markup()


def deal_detail_keyboard(
    deal: Deal,
    viewer: User,
    theme: ThemeConfig,
    emojis: EmojiMap,
    is_assigned_admin_or_owner: bool = False,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    row = 0

    if is_deal_party(viewer.id, deal):
        needs_my_approval = (
            (deal.buyer_id == viewer.id and not deal.buyer_approved)
            or (deal.seller_id == viewer.id and not deal.seller_approved)
        )
        if needs_my_approval and deal.status in {
            DealStatus.WAITING_FOR_BUYER,
            DealStatus.WAITING_FOR_SELLER,
            DealStatus.REQUESTED,
        }:
            builder.row(
                styled_button(
                    "Approve Agreement",
                    callback_data=f"deal:approve:{deal.id}",
                    purpose="accept",
                    row_index=row,
                    theme=theme,
                    emoji_key="success",
                    emojis=emojis,
                ),
                styled_button(
                    "Decline",
                    callback_data=f"deal:cancel_confirm:{deal.id}",
                    purpose="decline",
                    row_index=row,
                    theme=theme,
                    emoji_key="failed",
                    emojis=emojis,
                ),
            )
            row += 1

        if deal.status == DealStatus.ACTIVE and deal.seller_id == viewer.id:
            builder.row(
                styled_button(
                    "Submit Delivery",
                    callback_data=f"deal:deliver:{deal.id}",
                    purpose="confirm",
                    row_index=row,
                    theme=theme,
                    emoji_key="plane",
                    emojis=emojis,
                )
            )
            row += 1

        if deal.status == DealStatus.DELIVERY_PENDING and deal.buyer_id == viewer.id:
            builder.row(
                styled_button(
                    "Confirm Delivery (Release to Buyer)",
                    callback_data=f"deal:complete_confirm:{deal.id}",
                    purpose="confirm",
                    row_index=row,
                    theme=theme,
                    emoji_key="completed",
                    emojis=emojis,
                )
            )
            row += 1

        if deal.status in {
            DealStatus.ASSIGNED,
            DealStatus.ACTIVE,
            DealStatus.DELIVERY_PENDING,
            DealStatus.UNDER_REVIEW,
        }:
            builder.row(
                styled_button(
                    "Open Dispute",
                    callback_data=f"dispute:open:{deal.id}",
                    purpose="decline",
                    row_index=row,
                    theme=theme,
                    emoji_key="disputed",
                    emojis=emojis,
                )
            )
            row += 1

        if deal.status in {
            DealStatus.DRAFT,
            DealStatus.REQUESTED,
            DealStatus.WAITING_FOR_BUYER,
            DealStatus.WAITING_FOR_SELLER,
            DealStatus.WAITING_FOR_ADMIN,
        }:
            builder.row(
                styled_button(
                    "Cancel Deal",
                    callback_data=f"deal:cancel_confirm:{deal.id}",
                    purpose="cancel",
                    row_index=row,
                    theme=theme,
                    emoji_key="failed",
                    emojis=emojis,
                )
            )
            row += 1

        if deal.status in {DealStatus.COMPLETED, DealStatus.CANCELLED}:
            builder.row(
                styled_button(
                    "Repeat Deal",
                    callback_data=f"deal:repeat:{deal.id}",
                    purpose="create_deal",
                    row_index=row,
                    theme=theme,
                    emoji_key="refresh",
                    emojis=emojis,
                )
            )
            row += 1

    if is_assigned_admin_or_owner and deal.status not in {
        DealStatus.COMPLETED,
        DealStatus.CANCELLED,
    }:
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
        builder.row(
            styled_button(
                "Admin Deal Panel",
                callback_data=f"admin:deal_view:{deal.id}",
                purpose="admin",
                row_index=row,
                theme=theme,
                emoji_key="admin",
                emojis=emojis,
            )
        )
        row += 1

    builder.row(
        styled_button(
            "Refresh",
            callback_data=f"deal:view:{deal.id}",
            purpose="refresh",
            row_index=row,
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        ),
        styled_button(
            "Back",
            callback_data="deals:list:active:0",
            purpose="back",
            row_index=row,
            theme=theme,
            emoji_key="home",
            emojis=emojis,
        ),
    )
    return builder.as_markup()


def confirm_action_keyboard(
    confirm_cb: str, cancel_cb: str, theme: ThemeConfig, emojis: EmojiMap
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "Confirm",
            callback_data=confirm_cb,
            purpose="confirm",
            row_index=0,
            theme=theme,
            emoji_key="success",
            emojis=emojis,
        ),
        styled_button(
            "Back",
            callback_data=cancel_cb,
            purpose="back",
            row_index=0,
            theme=theme,
            emoji_key="failed",
            emojis=emojis,
        ),
    )
    return builder.as_markup()


def admin_group_request_keyboard(
    deal_id: int, theme: ThemeConfig, emojis: EmojiMap
) -> InlineKeyboardMarkup:
    """Buttons for new escrow requests posted in the configured Admin Group."""
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button(
            "Accept Deal",
            callback_data=f"admingrp:accept:{deal_id}",
            purpose="accept",
            row_index=0,
            theme=theme,
            emoji_key="success",
            emojis=emojis,
        ),
        styled_button(
            "Decline Deal",
            callback_data=f"admingrp:decline:{deal_id}",
            purpose="decline",
            row_index=0,
            theme=theme,
            emoji_key="failed",
            emojis=emojis,
        ),
    )
    builder.row(
        styled_button(
            "View Full Details",
            callback_data=f"admingrp:details:{deal_id}",
            purpose="view_details",
            row_index=1,
            theme=theme,
            emoji_key="statistics",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            "Report",
            callback_data=f"admingrp:report:{deal_id}",
            purpose="cancel",
            row_index=2,
            theme=theme,
            emoji_key="warning",
            emojis=emojis,
        )
    )
    return builder.as_markup()
