from aiogram import F, Router
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.config import get_settings
from escrow_bot.database.models import User
from escrow_bot.handlers.common import edit_or_send, load_ui_context
from escrow_bot.keyboards.user import back_home_keyboard, support_keyboard
from escrow_bot.services.statistics_service import StatisticsService
from escrow_bot.utils.formatting import escape_html, format_section, format_user_profile

router = Router(name="users")


@router.callback_query(F.data == "user:profile")
async def cb_user_profile(
    callback: CallbackQuery, session: AsyncSession, db_user: User
) -> None:
    theme, emojis, _ = await load_ui_context(session)
    stats = await StatisticsService(session).get_user_stats(db_user.id)
    text = format_user_profile(db_user, stats, emojis)
    await edit_or_send(callback, text, reply_markup=back_home_keyboard(theme, emojis))
    await callback.answer()


@router.callback_query(F.data == "user:stats")
async def cb_user_stats(
    callback: CallbackQuery, session: AsyncSession, db_user: User
) -> None:
    theme, emojis, _ = await load_ui_context(session)
    stats = await StatisticsService(session).get_user_stats(db_user.id)
    rate = round((stats["completed"] / stats["total"]) * 100, 1) if stats["total"] > 0 else 0.0
    body = (
        f"• <b>Total Deals:</b> <code>{stats['total']}</code>\n"
        f"• <b>Active Deals:</b> <code>{stats['active']}</code>\n"
        f"• <b>Pending Approvals:</b> <code>{stats['pending']}</code>\n"
        f"• <b>Completed Deals:</b> <code>{stats['completed']}</code>\n"
        f"• <b>Cancelled Deals:</b> <code>{stats['cancelled']}</code>\n"
        f"• <b>Disputed Deals:</b> <code>{stats['disputed']}</code>\n"
        f"• <b>Completion Rate:</b> <code>{rate}%</code>\n"
        f"• <b>Completed Volume:</b> <code>{stats['completed_volume']}</code>"
    )
    text = format_section(f"{emojis.render('statistics')} <b>My Statistics</b>", body)
    await edit_or_send(callback, text, reply_markup=back_home_keyboard(theme, emojis))
    await callback.answer()


@router.callback_query(F.data == "user:referrals")
async def cb_user_referrals(
    callback: CallbackQuery, session: AsyncSession, db_user: User
) -> None:
    theme, emojis, _ = await load_ui_context(session)
    bot_info = await callback.bot.get_me()  # type: ignore[union-attr]
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{db_user.id}"
    body = (
        "Invite trusted counterparties to the platform using your personal referral link:\n\n"
        f"<code>{escape_html(ref_link)}</code>\n\n"
        f"<b>Total Referrals:</b> <code>{db_user.referral_count}</code>"
    )
    text = format_section(f"{emojis.render('welcome')} <b>Referral System</b>", body)
    await edit_or_send(callback, text, reply_markup=back_home_keyboard(theme, emojis))
    await callback.answer()


@router.callback_query(F.data == "user:support")
async def cb_user_support(callback: CallbackQuery, session: AsyncSession) -> None:
    theme, emojis, configs = await load_ui_context(session)
    support_user = configs.get("support_username") or get_settings().default_support_username
    support_line = (
        f"Direct Support Contact: @{escape_html(support_user.lstrip('@'))}"
        if support_user
        else "Support contact has not been configured yet. Use an active deal's dispute option for urgent assistance."
    )
    body = (
        f"{support_line}\n\n"
        "<b>When contacting support, please include:</b>\n"
        "• Your Deal ID (e.g., <code>ESC-...</code>)\n"
        "• Your Telegram User ID\n"
        "• A concise summary of your inquiry"
    )
    text = format_section(f"{emojis.render('support')} <b>Support Center</b>", body)
    await edit_or_send(callback, text, reply_markup=support_keyboard(support_user, theme, emojis))
    await callback.answer()


@router.callback_query(F.data == "user:rules")
async def cb_user_rules(callback: CallbackQuery, session: AsyncSession) -> None:
    theme, emojis, _ = await load_ui_context(session)
    body = (
        "<b>1. Dual Agreement</b>\n"
        "Both Buyer and Seller must explicitly approve a deal before it enters the admin queue.\n\n"
        "<b>2. Admin Assignment</b>\n"
        "An authorized escrow administrator claims and moderates each approved deal.\n\n"
        "<b>3. Transparency & Auditability</b>\n"
        "Every approval, status change, and dispute decision is permanently logged.\n\n"
        "<b>4. Disputes & Evidence</b>\n"
        "Either party may open a dispute and attach evidence for administrator review."
    )
    text = format_section(f"{emojis.render('security')} <b>Rules & FAQ</b>", body)
    await edit_or_send(callback, text, reply_markup=back_home_keyboard(theme, emojis))
    await callback.answer()


@router.callback_query(F.data.in_({"user:main_groups", "user:escrow_groups"}))
async def cb_user_main_groups(callback: CallbackQuery, session: AsyncSession) -> None:
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    from escrow_bot.keyboards.themes import styled_button

    theme, emojis, configs = await load_ui_context(session)
    groups = configs.get("main_groups") or configs.get("escrow_groups") or []
    builder = InlineKeyboardBuilder()
    for idx, grp in enumerate(groups):
        title = grp.get("title") or f"Main Group #{idx + 1}"
        url = grp.get("url")
        if url:
            builder.row(
                styled_button(
                    title,
                    url=url,
                    purpose="create_deal",
                    row_index=idx,
                    theme=theme,
                    emoji_key="plane",
                    emojis=emojis,
                )
            )
    builder.row(
        styled_button(
            "Back to Menu",
            callback_data="nav:home",
            purpose="back",
            row_index=len(groups),
            theme=theme,
            emoji_key="home",
            emojis=emojis,
        )
    )
    body = (
        f"Join our official Main Group below ({len(groups)} available):"
        if groups
        else "No Main Group link has been configured by the owner yet."
    )
    await edit_or_send(
        callback,
        format_section(f"{emojis.render('plane')} <b>Main Group</b>", body),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()
