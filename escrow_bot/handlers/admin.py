import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import DealStatus, User, UserRole
from escrow_bot.database.repositories.audit_repo import AuditRepository
from escrow_bot.database.repositories.config_repo import ConfigRepository
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.database.repositories.dispute_repo import DisputeRepository
from escrow_bot.database.repositories.user_repo import UserRepository
from escrow_bot.handlers.common import edit_or_send, load_ui_context
from escrow_bot.keyboards.admin import (
    admin_config_keyboard,
    admin_dashboard_keyboard,
    admin_deal_list_keyboard,
    admin_deal_manage_keyboard,
    admin_deals_menu_keyboard,
    admin_emoji_list_keyboard,
    admin_theme_keyboard,
    admin_theme_purposes_keyboard,
    admin_theme_style_pick_keyboard,
    admin_user_detail_keyboard,
    admin_users_keyboard,
)
from escrow_bot.keyboards.deal import deal_detail_keyboard
from escrow_bot.keyboards.themes import styled_button
from escrow_bot.keyboards.user import cancel_back_keyboard
from escrow_bot.services.assignment_service import AssignmentError, AssignmentService
from escrow_bot.services.deal_service import DealService, DealTransitionError
from escrow_bot.services.emoji_service import EMOJI_KEYS, EmojiService
from escrow_bot.services.notification_service import NotificationService
from escrow_bot.services.statistics_service import ACTIVE_STATUSES, PENDING_STATUSES, StatisticsService
from escrow_bot.services.theme_service import ThemeService
from escrow_bot.states.admin_states import (
    AdminConfigStates,
    AdminDealSearchStates,
    AdminStaffStates,
    AdminUserSearchStates,
)
from escrow_bot.utils.formatting import escape_html, format_deal_card, format_dt, format_section, format_user_profile
from escrow_bot.utils.permissions import can_manage_deal, can_open_admin_panel, has_permission, is_admin, is_owner, is_staff
from escrow_bot.utils.validators import validate_custom_emoji_id, validate_text_length

logger = logging.getLogger(__name__)
router = Router(name="admin")
PAGE_SIZE = 8


# ---------------------------------------------------------------------------
# Admin Group Request Callbacks
# ---------------------------------------------------------------------------


@router.callback_query(F.data.startswith("admingrp:accept:"))
async def cb_admingrp_accept(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    try:
        deal = await AssignmentService(session, owner_id=owner_id).claim_deal(deal_id, db_user)
    except AssignmentError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    theme, emojis, configs = await load_ui_context(session)
    # Remove obsolete action buttons in the admin group message
    if callback.message:
        claimed_banner = format_section(
            f"{emojis.render('success')} <b>DEAL CLAIMED</b>",
            f"<b>Deal ID:</b> <code>{escape_html(deal.deal_code)}</code>\n"
            f"<b>Assigned Escrower:</b> @{escape_html(db_user.username or str(db_user.id))} (<code>{db_user.id}</code>)\n"
            f"<b>Amount:</b> <code>{deal.amount} {escape_html(deal.currency)}</code>",
            "Obsolete action buttons have been removed.",
        )
        try:
            await callback.message.edit_text(claimed_banner, parse_mode="HTML", reply_markup=None)
        except Exception:
            pass

    # Prefer automated Escrow Room GC pool (creates join-request invite link)
    rooms = list(configs.get("escrow_room_chat_ids") or [])
    party_builder = InlineKeyboardBuilder()
    group_lines: list[str] = []
    room_errors: list[str] = []

    if rooms and callback.bot:
        candidate_rooms = [r for r in rooms if not r.get("busy_deal_id")] + [
            r for r in rooms if r.get("busy_deal_id")
        ]
        for chosen_room in candidate_rooms:
            room_chat_id = int(chosen_room["chat_id"])
            try:
                invite = await callback.bot.create_chat_invite_link(
                    chat_id=room_chat_id,
                    creates_join_request=True,
                    name=f"Deal {deal.deal_code}",
                )
                deal.escrow_room_chat_id = room_chat_id
                deal.escrow_invite_link = invite.invite_link
                chosen_room["busy_deal_id"] = deal.id
                await ConfigRepository(session).set("escrow_room_chat_ids", rooms, updated_by=db_user.id)
                await session.flush()

                room_title = chosen_room.get("title") or "Escrow Room"
                group_lines.append(f"➤ <b>{escape_html(room_title)}</b>: {escape_html(invite.invite_link)}")
                party_builder.row(
                    styled_button(
                        f"Join {room_title}",
                        url=invite.invite_link,
                        purpose="create_deal",
                        row_index=0,
                        theme=theme,
                        emoji_key="plane",
                        emojis=emojis,
                    )
                )
                break
            except Exception as exc:
                logger.warning("Failed to create dynamic invite link in room %s: %s", room_chat_id, exc)
                room_errors.append(f"Room <code>{room_chat_id}</code>: {escape_html(str(exc))}")

    if not group_lines:
        escrow_groups = configs.get("escrow_groups") or []
        for idx, grp in enumerate(escrow_groups):
            g_title = grp.get("title") or f"Escrow Room #{idx + 1}"
            g_url = grp.get("url")
            if g_url:
                group_lines.append(f"➤ {escape_html(g_title)}: {escape_html(g_url)}")
                party_builder.row(
                    styled_button(
                        f"Join {g_title}",
                        url=g_url,
                        purpose="create_deal",
                        row_index=idx,
                        theme=theme,
                        emoji_key="plane",
                        emojis=emojis,
                    )
                )

    party_builder.row(
        styled_button(
            "View Deal",
            callback_data=f"deal:view:{deal.id}",
            purpose="view_details",
            row_index=max(1, len(group_lines)),
            theme=theme,
            emoji_key="escrow",
            emojis=emojis,
        )
    )
    links_text = (
        "\n\n<b>Escrow Group Link(s):</b>\n" + "\n".join(group_lines)
        if group_lines
        else ""
    )

    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.notify_deal_event(
        deal,
        title="Admin Assigned to Deal",
        subtitle=(
            f"Escrower {db_user.id} claimed this deal. Join the Escrow Group below to proceed."
            + links_text
        ),
        include_admin=False,
        reply_markup=party_builder.as_markup(),
    )
    # Send private deal-management panel + escrow group links to the accepting admin
    error_notice = (
        "\n\n<b>Escrow Room Link Error:</b>\n"
        + "\n".join(room_errors)
        + "\n<i>Make sure the bot is added to the Escrow Group as Admin with Invite & Ban permissions, or run /addescrowgc inside the group.</i>"
        if room_errors and not group_lines
        else ""
    )
    panel_text = format_section(
        f"{emojis.render('admin')} <b>Private Deal Management Panel</b>",
        format_deal_card(deal, emojis) + links_text + error_notice,
    )
    await notifier.safe_send(
        db_user.id,
        panel_text,
        reply_markup=admin_deal_manage_keyboard(deal, theme, is_owner(db_user, owner_id), emojis),
    )
    if room_errors and not group_lines and db_user.id != owner_id:
        await notifier.safe_send(
            owner_id,
            f"Escrow Room Link Error on <code>{escape_html(deal.deal_code)}</code>:\n" + "\n".join(room_errors),
        )
    await callback.answer("Deal claimed! Management panel & group links sent.")


@router.callback_query(F.data.startswith("admingrp:decline:"))
async def cb_admingrp_decline(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    try:
        deal = await AssignmentService(session, owner_id=owner_id).decline_deal(deal_id, db_user)
    except AssignmentError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    if callback.message:
        try:
            await callback.message.edit_text(
                f"❌ <b>DEAL DECLINED</b>\nDeal <code>{escape_html(deal.deal_code)}</code> was declined by <code>{db_user.id}</code>.",
                parse_mode="HTML",
                reply_markup=None,
            )
        except Exception:
            pass

    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.notify_deal_event(
        deal, title="Deal Declined by Admin", subtitle="Your escrow request was declined."
    )
    await callback.answer("Deal declined.")


@router.callback_query(F.data.startswith("admingrp:details:"))
async def cb_admingrp_details(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Staff only.", show_alert=True)
        return
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal:
        await callback.answer("Deal not found.", show_alert=True)
        return
    _, emojis, _ = await load_ui_context(session)
    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.safe_send(
        db_user.id,
        format_section("🔍 <b>Full Deal Details</b>", format_deal_card(deal, emojis)),
    )
    await callback.answer("Full details sent to your DM.")


@router.callback_query(F.data.startswith("admingrp:report:"))
async def cb_admingrp_report(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Staff only.", show_alert=True)
        return
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal:
        await callback.answer("Deal not found.", show_alert=True)
        return
    await AuditRepository(session).log(
        actor_id=db_user.id,
        action="deal_reported_in_group",
        target_type="deal",
        target_id=deal.deal_code,
    )
    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.safe_send(
        owner_id,
        f"🚩 <b>Deal Reported by Staff</b>\nDeal: <code>{escape_html(deal.deal_code)}</code>\nReported by: <code>{db_user.id}</code>",
    )
    await callback.answer("Reported to the bot owner.")


# ---------------------------------------------------------------------------
# Admin Dashboard & Commands
# ---------------------------------------------------------------------------


async def _render_admin_home(
    event: Message | CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    theme, emojis, _ = await load_ui_context(session)
    stats = await StatisticsService(session).get_admin_dashboard_stats()
    body = (
        f"• <b>Total Users:</b> <code>{stats['total_users']}</code>\n"
        f"• <b>Total Deals:</b> <code>{stats['total_deals']}</code>\n"
        f"• <b>Active Deals:</b> <code>{stats['active_deals']}</code>\n"
        f"• <b>Pending Deals:</b> <code>{stats['pending_deals']}</code>\n"
        f"• <b>Completed Deals:</b> <code>{stats['completed_deals']}</code>\n"
        f"• <b>Cancelled Deals:</b> <code>{stats['cancelled_deals']}</code>\n"
        f"• <b>Disputed Deals:</b> <code>{stats['disputed_deals']}</code>\n"
        f"• <b>Assigned Deals:</b> <code>{stats['assigned_deals']}</code>\n"
        f"• <b>Unassigned Deals:</b> <code>{stats['unassigned_deals']}</code>\n"
        f"• <b>Recorded Volume:</b> <code>{stats['total_volume']}</code>"
    )
    text = format_section(f"{emojis.render('admin')} <b>Admin Control Panel</b>", body)
    kb = admin_dashboard_keyboard(theme, emojis, is_owner_user=is_owner(db_user, owner_id))
    await edit_or_send(event, text, reply_markup=kb)


@router.message(Command("admin"))
async def cmd_admin(
    message: Message, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not can_open_admin_panel(db_user, owner_id=owner_id):
        await message.answer("You do not have permission to access the admin panel.")
        return
    await state.clear()
    await _render_admin_home(message, session, db_user, owner_id)


@router.callback_query(F.data == "admin:home")
async def cb_admin_home(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not can_open_admin_panel(db_user, owner_id=owner_id):
        await callback.answer("Admin panel access is disabled for your account.", show_alert=True)
        return
    await state.clear()
    await _render_admin_home(callback, session, db_user, owner_id)
    await callback.answer()


@router.message(Command("stats"))
async def cmd_stats(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not can_open_admin_panel(db_user, owner_id=owner_id):
        await message.answer("Unauthorized.")
        return
    await _render_admin_home(message, session, db_user, owner_id)


@router.message(Command("setgroup"))
async def cmd_setgroup(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id=owner_id):
        await message.answer("⛔ Only the bot owner can configure the admin group.")
        return
    parts = (message.text or "").split(maxsplit=1)
    target_chat_id = int(parts[1]) if len(parts) == 2 and parts[1].lstrip("-").isdigit() else message.chat.id
    await ConfigRepository(session).set("admin_group_id", target_chat_id, updated_by=db_user.id)
    await AuditRepository(session).log(
        actor_id=db_user.id, action="set_admin_group", target_id=str(target_chat_id)
    )
    await message.answer(f"✅ Admin Group Chat ID set to <code>{target_chat_id}</code>.", parse_mode="HTML")


@router.message(Command("maintenance"))
async def cmd_maintenance(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id=owner_id):
        await message.answer("⛔ Owner only.")
        return
    cfg = ConfigRepository(session)
    cur = bool(await cfg.get("maintenance_mode", False))
    await cfg.set("maintenance_mode", not cur, updated_by=db_user.id)
    await message.answer(f"🛠️ Maintenance mode is now <b>{'ON' if not cur else 'OFF'}</b>.", parse_mode="HTML")


@router.message(Command("ban"))
async def cmd_ban(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not has_permission(db_user, "can_manage_users", owner_id=owner_id):
        await message.answer("⛔ Unauthorized.")
        return
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Usage: <code>/ban &lt;user_id&gt; [reason]</code>", parse_mode="HTML")
        return
    target = await UserRepository(session).get_by_id(int(parts[1]))
    if not target or target.id == owner_id:
        await message.answer("User not found or protected.")
        return
    target.is_banned = True
    target.ban_reason = parts[2] if len(parts) == 3 else "Banned by admin"
    await AuditRepository(session).log(actor_id=db_user.id, action="user_banned", target_id=str(target.id))
    await message.answer(f"🚫 User <code>{target.id}</code> banned.", parse_mode="HTML")


@router.message(Command("unban"))
async def cmd_unban(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not has_permission(db_user, "can_manage_users", owner_id=owner_id):
        await message.answer("⛔ Unauthorized.")
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Usage: <code>/unban &lt;user_id&gt;</code>", parse_mode="HTML")
        return
    target = await UserRepository(session).get_by_id(int(parts[1]))
    if not target:
        await message.answer("User not found.")
        return
    target.is_banned = False
    target.ban_reason = None
    await AuditRepository(session).log(actor_id=db_user.id, action="user_unbanned", target_id=str(target.id))
    await message.answer(f"✅ User <code>{target.id}</code> unbanned.", parse_mode="HTML")


@router.message(Command("addadmin"))
async def cmd_addadmin(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id=owner_id):
        await message.answer("⛔ Owner only.")
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Usage: <code>/addadmin &lt;user_id&gt;</code>", parse_mode="HTML")
        return
    target = await UserRepository(session).get_by_id(int(parts[1]))
    if not target:
        await message.answer("User must start the bot first.")
        return
    target.role = UserRole.ADMIN
    await AuditRepository(session).log(actor_id=db_user.id, action="admin_added", target_id=str(target.id))
    await message.answer(f"🛡️ User <code>{target.id}</code> promoted to ADMIN.", parse_mode="HTML")


@router.message(Command("removeadmin"))
async def cmd_removeadmin(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id=owner_id):
        await message.answer("⛔ Owner only.")
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Usage: <code>/removeadmin &lt;user_id&gt;</code>", parse_mode="HTML")
        return
    target = await UserRepository(session).get_by_id(int(parts[1]))
    if not target or target.id == owner_id:
        await message.answer("User not found or protected.")
        return
    target.role = UserRole.USER
    await AuditRepository(session).log(actor_id=db_user.id, action="admin_removed", target_id=str(target.id))
    await message.answer(f"✅ User <code>{target.id}</code> demoted to USER.", parse_mode="HTML")


@router.message(Command("users"))
async def cmd_users(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await message.answer("⛔ Unauthorized.")
        return
    repo = UserRepository(session)
    total = await repo.count_all()
    users = await repo.list_users(offset=0, limit=PAGE_SIZE)
    theme, _, _ = await load_ui_context(session)
    await message.answer(
        format_section("👥 <b>User Management</b>", f"Total registered users: <b>{total}</b>"),
        reply_markup=admin_users_keyboard(users, 0, total, PAGE_SIZE, theme),
        parse_mode="HTML",
    )


@router.message(Command("deals"))
async def cmd_deals(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await message.answer("⛔ Unauthorized.")
        return
    theme, _, _ = await load_ui_context(session)
    await message.answer(
        format_section("🤝 <b>Deal Management</b>", "Select a category or search by Deal ID:"),
        reply_markup=admin_deals_menu_keyboard(theme),
        parse_mode="HTML",
    )


@router.message(Command("userinfo"))
async def cmd_userinfo(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await message.answer("⛔ Unauthorized.")
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2:
        await message.answer("Usage: <code>/userinfo &lt;user_id|@username&gt;</code>", parse_mode="HTML")
        return
    matches = await UserRepository(session).search(parts[1], limit=1)
    if not matches:
        await message.answer("User not found.")
        return
    target = matches[0]
    theme, emojis, _ = await load_ui_context(session)
    stats = await StatisticsService(session).get_user_stats(target.id)
    await message.answer(
        format_user_profile(target, stats, emojis),
        reply_markup=admin_user_detail_keyboard(target, theme),
        parse_mode="HTML",
    )


@router.message(Command("dealinfo"))
async def cmd_dealinfo(
    message: Message, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await message.answer("⛔ Unauthorized.")
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2:
        await message.answer("Usage: <code>/dealinfo &lt;deal_code&gt;</code>", parse_mode="HTML")
        return
    deal = await DealRepository(session).get_by_code(parts[1])
    if not deal:
        await message.answer("Deal not found.")
        return
    theme, emojis, _ = await load_ui_context(session)
    await message.answer(
        format_section("🤝 <b>Deal Inspector</b>", format_deal_card(deal, emojis)),
        reply_markup=admin_deal_manage_keyboard(deal, theme, is_owner(db_user, owner_id)),
        parse_mode="HTML",
    )


# ---------------------------------------------------------------------------
# User Management Callbacks
# ---------------------------------------------------------------------------


@router.callback_query(F.data.startswith("admin:users:"))
async def cb_admin_users(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    page = max(0, int(callback.data.split(":")[2]))  # type: ignore[union-attr]
    repo = UserRepository(session)
    total = await repo.count_all()
    users = await repo.list_users(offset=page * PAGE_SIZE, limit=PAGE_SIZE)
    theme, _, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        format_section("👥 <b>User Management</b>", f"Total Users: <b>{total}</b>"),
        reply_markup=admin_users_keyboard(users, page, total, PAGE_SIZE, theme),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:user_search")
async def cb_admin_user_search(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    await state.set_state(AdminUserSearchStates.entering_query)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        f"{emojis.render('statistics')} Enter a User ID, @username, or name to search:",
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="admin:users:0"),
    )
    await callback.answer()


@router.message(AdminUserSearchStates.entering_query)
async def msg_admin_user_search(
    message: Message, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    await state.clear()
    results = await UserRepository(session).search(message.text or "", limit=10)
    theme, _, _ = await load_ui_context(session)
    if not results:
        await message.answer("No matching users found.")
        return
    await message.answer(
        f"Found <b>{len(results)}</b> user(s):",
        reply_markup=admin_users_keyboard(results, 0, len(results), PAGE_SIZE, theme),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("admin:user_view:"))
async def cb_admin_user_view(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    target_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    target = await UserRepository(session).get_by_id(target_id)
    if not target:
        await callback.answer("User not found.", show_alert=True)
        return
    theme, emojis, _ = await load_ui_context(session)
    stats = await StatisticsService(session).get_user_stats(target.id)
    extra = (
        f"\n\n<b>Status:</b> {'BANNED' if target.is_banned else 'Restricted' if target.is_restricted else 'Active'}\n"
        f"<b>Admin Notes:</b> {escape_html(target.admin_notes or 'None')}"
    )
    await edit_or_send(
        callback,
        format_user_profile(target, stats, emojis) + extra,
        reply_markup=admin_user_detail_keyboard(target, theme),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:user_toggle_ban:"))
async def cb_admin_user_toggle_ban(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not has_permission(db_user, "can_manage_users", owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    target_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    target = await UserRepository(session).get_by_id(target_id)
    if not target or target.id == owner_id:
        await callback.answer("Cannot modify this user.", show_alert=True)
        return
    target.is_banned = not target.is_banned
    await AuditRepository(session).log(
        actor_id=db_user.id,
        action="user_ban_toggled",
        target_id=str(target.id),
        metadata={"is_banned": target.is_banned},
    )
    await cb_admin_user_view(callback, session, db_user, owner_id)


@router.callback_query(F.data.startswith("admin:user_toggle_restrict:"))
async def cb_admin_user_toggle_restrict(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not has_permission(db_user, "can_manage_users", owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    target_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    target = await UserRepository(session).get_by_id(target_id)
    if not target or target.id == owner_id:
        await callback.answer("Cannot modify this user.", show_alert=True)
        return
    target.is_restricted = not target.is_restricted
    await cb_admin_user_view(callback, session, db_user, owner_id)


@router.callback_query(F.data.startswith("admin:user_note:"))
async def cb_admin_user_note(
    callback: CallbackQuery, state: FSMContext, db_user: User, owner_id: int
) -> None:
    if not has_permission(db_user, "can_manage_users", owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    target_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    await state.set_state(AdminUserSearchStates.entering_note)
    await state.update_data(note_user_id=target_id)
    await edit_or_send(callback, f"📝 Enter admin note for User <code>{target_id}</code>:")
    await callback.answer()


@router.message(AdminUserSearchStates.entering_note)
async def msg_admin_user_note(
    message: Message, state: FSMContext, session: AsyncSession, db_user: User
) -> None:
    data = await state.get_data()
    target_id = int(data["note_user_id"])
    await state.clear()
    target = await UserRepository(session).get_by_id(target_id)
    if target:
        target.admin_notes = (message.text or "").strip()[:1000]
        await AuditRepository(session).log(actor_id=db_user.id, action="user_note_updated", target_id=str(target_id))
    await message.answer(f"✅ Note saved for User <code>{target_id}</code>.", parse_mode="HTML")


@router.callback_query(F.data.startswith("admin:user_deals:"))
async def cb_admin_user_deals(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    target_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deals = await DealRepository(session).list_user_deals(target_id, limit=10)
    theme, _, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        format_section("📜 <b>User Deal History</b>", f"Showing up to 10 deals for <code>{target_id}</code>:"),
        reply_markup=admin_deal_list_keyboard(deals, "all", 0, len(deals), 10, theme),
    )
    await callback.answer()


# ---------------------------------------------------------------------------
# Deal Management Callbacks
# ---------------------------------------------------------------------------


@router.callback_query(F.data == "admin:deals_menu")
async def cb_admin_deals_menu(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    theme, _, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        format_section("🤝 <b>Deal Management</b>", "Filter deals or search by Deal ID:"),
        reply_markup=admin_deals_menu_keyboard(theme),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:deals_list:"))
async def cb_admin_deals_list(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    _, _, filter_key, page_str = callback.data.split(":")  # type: ignore[union-attr]
    page = max(0, int(page_str))
    repo = DealRepository(session)
    statuses = None
    assigned_only = None
    if filter_key == "active":
        statuses = ACTIVE_STATUSES
    elif filter_key == "pending":
        statuses = PENDING_STATUSES
    elif filter_key == "completed":
        statuses = [DealStatus.COMPLETED]
    elif filter_key == "cancelled":
        statuses = [DealStatus.CANCELLED]
    elif filter_key == "disputed":
        statuses = [DealStatus.DISPUTED]
    elif filter_key == "assigned":
        assigned_only = True
    elif filter_key == "unassigned":
        assigned_only = False

    total = await repo.count_deals(statuses=statuses, assigned_only=assigned_only)
    deals = await repo.list_deals(
        statuses=statuses, assigned_only=assigned_only, offset=page * PAGE_SIZE, limit=PAGE_SIZE
    )
    theme, _, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        format_section(
            f"🤝 <b>Deals — {escape_html(filter_key.title())}</b>",
            f"Showing <b>{len(deals)}</b> of <b>{total}</b> deal(s).",
        ),
        reply_markup=admin_deal_list_keyboard(deals, filter_key, page, total, PAGE_SIZE, theme),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:deal_search")
async def cb_admin_deal_search(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    await state.set_state(AdminDealSearchStates.entering_code)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        f"{emojis.render('escrow')} Enter the Deal ID (e.g. <code>ESC-20261126-A1B2C3</code>):",
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="admin:deals_menu"),
    )
    await callback.answer()


@router.message(AdminDealSearchStates.entering_code)
async def msg_admin_deal_search(
    message: Message, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    await state.clear()
    deal = await DealRepository(session).get_by_code(message.text or "")
    if not deal:
        await message.answer("❌ Deal not found.")
        return
    theme, emojis, _ = await load_ui_context(session)
    await message.answer(
        format_section("🤝 <b>Deal Inspector</b>", format_deal_card(deal, emojis)),
        reply_markup=admin_deal_manage_keyboard(deal, theme, is_owner(db_user, owner_id)),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("admin:deal_view:"))
async def cb_admin_deal_view(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal:
        await callback.answer("Deal not found.", show_alert=True)
        return
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        format_section("🛡️ <b>Admin Deal Panel</b>", format_deal_card(deal, emojis)),
        reply_markup=admin_deal_manage_keyboard(deal, theme, is_owner(db_user, owner_id)),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:deal_activate:"))
async def cb_admin_deal_activate(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal or not can_manage_deal(db_user, deal, owner_id):
        await callback.answer("Only the assigned admin or owner can activate this deal.", show_alert=True)
        return
    try:
        deal = await DealService(session).activate_deal(deal, actor_id=db_user.id)
    except DealTransitionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.notify_deal_event(
        deal, title="Deal Activated", subtitle="Escrow is now ACTIVE. Seller may proceed with delivery."
    )
    await cb_admin_deal_view(callback, session, db_user, owner_id)


@router.callback_query(F.data.startswith("admin:deal_status:"))
async def cb_admin_deal_status(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    _, _, deal_id_str, target_str = callback.data.split(":")  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(int(deal_id_str))
    if not deal or not can_manage_deal(db_user, deal, owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    try:
        target = DealStatus(target_str)
        deal = await DealService(session).transition_status(
            deal, target, actor_id=db_user.id, details=f"Admin {db_user.id} updated status"
        )
    except (ValueError, DealTransitionError) as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.notify_deal_event(
        deal, title=f"Deal Status: {deal.status.value}", subtitle="Updated by assigned administrator."
    )
    await cb_admin_deal_view(callback, session, db_user, owner_id)


@router.callback_query(F.data.startswith("admin:deal_release_payout:"))
async def cb_admin_deal_release_payout(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    from decimal import Decimal
    from escrow_bot.config import get_settings
    from escrow_bot.services.deal_service import calculate_fee_breakdown

    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal or not can_manage_deal(db_user, deal, owner_id):
        await callback.answer("Only the assigned escrower or owner can release payout.", show_alert=True)
        return
    fee_pct_val = await ConfigRepository(session).get("escrow_fee_percent")
    fee_pct = Decimal(str(fee_pct_val if fee_pct_val is not None else get_settings().default_fee_percent))
    try:
        deal = await DealService(session).complete_deal(
            deal,
            actor_id=db_user.id,
            note=f"Escrower {db_user.id} released payout to seller",
            fee_percent=fee_pct,
        )
    except DealTransitionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    fee_amt, net_payout = calculate_fee_breakdown(deal.amount, fee_pct)
    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.notify_deal_event(
        deal,
        title="Payout Released to Seller",
        subtitle=(
            f"Escrower released {net_payout} {deal.currency} to Seller "
            f"(Escrow Fee {fee_pct}%: {fee_amt} {deal.currency})."
        ),
    )
    await notifier.send_admin_log(
        f"💸 <b>PAYOUT RELEASED</b> | <code>{escape_html(deal.deal_code)}</code>\n"
        f"• Escrower: <code>{db_user.id}</code>\n"
        f"• Gross: <code>{deal.amount} {escape_html(deal.currency)}</code>\n"
        f"• Fee ({fee_pct}%): <code>{fee_amt} {escape_html(deal.currency)}</code>\n"
        f"• Net to Seller: <code>{net_payout} {escape_html(deal.currency)}</code>"
    )
    await cb_admin_deal_view(callback, session, db_user, owner_id)


@router.callback_query(F.data.startswith("admin:deal_logs:"))
async def cb_admin_deal_logs(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal:
        await callback.answer("Deal not found.", show_alert=True)
        return
    lines = [
        f"• <code>{format_dt(l.created_at)}</code> | <b>{escape_html(l.action)}</b> (by <code>{l.actor_id}</code>)"
        for l in (deal.logs or [])[:15]
    ]
    theme, _, _ = await load_ui_context(session)
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button("⬅️ Back to Deal", callback_data=f"admin:deal_view:{deal.id}", purpose="back", theme=theme)
    )
    await edit_or_send(
        callback,
        format_section(f"📜 <b>Deal Logs — {escape_html(deal.deal_code)}</b>", "\n".join(lines) or "No logs."),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:deal_reassign:"))
async def cb_admin_deal_reassign(
    callback: CallbackQuery, state: FSMContext, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id=owner_id):
        await callback.answer("Only the owner can reassign deals.", show_alert=True)
        return
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    await state.set_state(AdminDealSearchStates.entering_reassign_admin)
    await state.update_data(reassign_deal_id=deal_id)
    await edit_or_send(callback, "🔄 Enter the new Admin's Telegram User ID:")
    await callback.answer()


@router.message(AdminDealSearchStates.entering_reassign_admin)
async def msg_admin_deal_reassign(
    message: Message, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    data = await state.get_data()
    deal_id = int(data["reassign_deal_id"])
    await state.clear()
    if not (message.text or "").strip().isdigit():
        await message.answer("⚠️ Invalid User ID.")
        return
    new_admin = await UserRepository(session).get_by_id(int(message.text.strip()))
    if not new_admin:
        await message.answer("❌ Target admin not found.")
        return
    try:
        deal = await AssignmentService(session, owner_id=owner_id).reassign_deal(deal_id, db_user, new_admin)
    except AssignmentError as exc:
        await message.answer(f"❌ {exc}")
        return
    notifier = NotificationService(message.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.notify_deal_event(
        deal, title="Deal Reassigned", subtitle=f"Assigned to Admin {new_admin.id}."
    )
    await message.answer(f"✅ Deal <code>{deal.deal_code}</code> reassigned to <code>{new_admin.id}</code>.", parse_mode="HTML")


# ---------------------------------------------------------------------------
# Disputes List, Staff, Config, Themes, Emojis, Analytics
# ---------------------------------------------------------------------------


@router.callback_query(F.data == "admin:disputes")
async def cb_admin_disputes(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    disputes = await DisputeRepository(session).list_open()
    theme, _, _ = await load_ui_context(session)
    builder = InlineKeyboardBuilder()
    for idx, disp in enumerate(disputes):
        builder.row(
            styled_button(
                f"⚖️ Dispute #{disp.id} ({disp.deal.deal_code})",
                callback_data=f"dispute:resolve_start:{disp.id}",
                purpose="decline",
                row_index=idx,
                theme=theme,
            )
        )
    builder.row(styled_button("⬅️ Back", callback_data="admin:home", purpose="back", theme=theme))
    await edit_or_send(
        callback,
        format_section("⚖️ <b>Open Disputes</b>", f"Found <b>{len(disputes)}</b> open dispute(s)."),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:staff")
async def cb_admin_staff(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not can_open_admin_panel(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    staff = await UserRepository(session).list_staff()
    lines = [
        f"➤ <b>{escape_html(u.role.value.upper())}</b> — @{escape_html(u.username or str(u.id))} (<code>{u.id}</code>)"
        for u in staff
    ]
    theme, emojis, _ = await load_ui_context(session)
    builder = InlineKeyboardBuilder()
    if is_owner(db_user, owner_id):
        for idx, member in enumerate(staff):
            if member.id != owner_id:
                builder.row(
                    styled_button(
                        f"Rights: @{member.username or member.id} ({member.role.value})",
                        callback_data=f"admin:staff_perms:{member.id}",
                        purpose="navigation",
                        row_index=idx,
                        theme=theme,
                        emoji_key="admin",
                        emojis=emojis,
                    )
                )
        builder.row(
            styled_button("Add Admin", callback_data="admin:staff_add", purpose="accept", theme=theme, emoji_key="success", emojis=emojis),
            styled_button("Remove Admin", callback_data="admin:staff_rem", purpose="decline", theme=theme, emoji_key="failed", emojis=emojis),
        )
    builder.row(styled_button("Back", callback_data="admin:home", purpose="back", theme=theme, emoji_key="refresh", emojis=emojis))
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('admin')} <b>Admin & Moderator Staff</b>",
            ("\n".join(lines) or "No staff found.")
            + ("\n\n<i>Tap any staff member below to customize their rights.</i>" if is_owner(db_user, owner_id) else ""),
        ),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


STAFF_PERMISSION_LABELS = [
    ("can_accept_deals", "Deal Claim (Admin Group)"),
    ("can_access_admin_panel", "Admin Panel Access"),
    ("can_resolve_disputes", "Resolve Disputes"),
    ("can_broadcast", "Broadcast System"),
    ("can_manage_users", "User Management"),
    ("can_view_analytics", "Analytics & CSV"),
    ("can_full_owner_access", "Full Owner Power"),
]


@router.callback_query(F.data.startswith("admin:staff_perms:"))
async def cb_admin_staff_perms(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id=owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    target_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    target = await UserRepository(session).get_by_id(target_id)
    if not target or target.id == owner_id:
        await callback.answer("Staff member not found or protected.", show_alert=True)
        return

    theme, emojis, _ = await load_ui_context(session)
    builder = InlineKeyboardBuilder()
    for idx, (perm_key, label) in enumerate(STAFF_PERMISSION_LABELS):
        enabled = has_permission(target, perm_key, owner_id=owner_id)
        builder.row(
            styled_button(
                f"{label}: {'ON' if enabled else 'OFF'}",
                callback_data=f"admin:staff_perm_toggle:{target.id}:{perm_key}",
                purpose="accept" if enabled else "decline",
                row_index=idx,
                theme=theme,
                emoji_key="success" if enabled else "failed",
                emojis=emojis,
            )
        )
    builder.row(
        styled_button(
            "Only Deal Claim Preset",
            callback_data=f"admin:staff_preset_claim:{target.id}",
            purpose="admin",
            row_index=len(STAFF_PERMISSION_LABELS),
            theme=theme,
            emoji_key="escrow",
            emojis=emojis,
        )
    )
    builder.row(
        styled_button(
            "Back to Staff",
            callback_data="admin:staff",
            purpose="back",
            row_index=len(STAFF_PERMISSION_LABELS) + 1,
            theme=theme,
            emoji_key="refresh",
            emojis=emojis,
        )
    )
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('admin')} <b>Staff Rights — @{escape_html(target.username or str(target.id))}</b>",
            f"User ID: <code>{target.id}</code> | Role: <code>{target.role.value.upper()}</code>\n"
            "Toggle individual permissions below:",
        ),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:staff_perm_toggle:"))
async def cb_admin_staff_perm_toggle(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id=owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    _, _, uid_str, perm_key = callback.data.split(":", 3)  # type: ignore[union-attr]
    target = await UserRepository(session).get_by_id(int(uid_str))
    if not target or target.id == owner_id:
        await callback.answer("Protected or not found.", show_alert=True)
        return
    perms = dict(target.permissions or {})
    current = has_permission(target, perm_key, owner_id=owner_id)
    perms[perm_key] = not current
    target.permissions = perms
    await AuditRepository(session).log(
        actor_id=db_user.id,
        action="staff_permission_toggled",
        target_id=str(target.id),
        metadata={"permission": perm_key, "enabled": not current},
    )
    await session.flush()
    # Re-render the rights menu
    callback.data = f"admin:staff_perms:{target.id}"  # type: ignore[misc]
    await cb_admin_staff_perms(callback, session, db_user, owner_id)


@router.callback_query(F.data.startswith("admin:staff_preset_claim:"))
async def cb_admin_staff_preset_claim(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id=owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    target_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    target = await UserRepository(session).get_by_id(target_id)
    if not target or target.id == owner_id:
        await callback.answer("Protected or not found.", show_alert=True)
        return
    target.permissions = {
        "can_accept_deals": True,
        "can_access_admin_panel": False,
        "can_resolve_disputes": False,
        "can_broadcast": False,
        "can_manage_users": False,
        "can_view_analytics": False,
        "can_configure_bot": False,
    }
    await AuditRepository(session).log(
        actor_id=db_user.id,
        action="staff_preset_deal_claim_only",
        target_id=str(target.id),
    )
    await session.flush()
    callback.data = f"admin:staff_perms:{target.id}"  # type: ignore[misc]
    await cb_admin_staff_perms(callback, session, db_user, owner_id)


@router.callback_query(F.data == "admin:staff_add")
async def cb_admin_staff_add(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    await state.set_state(AdminStaffStates.entering_add_admin)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        f"{emojis.render('admin')} Enter User ID or <code>@username</code> to promote to <b>ADMIN</b> (or prefix <code>mod:ID</code> for Moderator):",
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="admin:home", back_cb="admin:staff"),
    )
    await callback.answer()


@router.message(AdminStaffStates.entering_add_admin)
async def msg_admin_staff_add(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    raw = (message.text or "").strip()
    role = UserRole.MODERATOR if raw.startswith("mod:") else UserRole.ADMIN
    ident = raw.split(":", 1)[1].strip() if ":" in raw else raw
    repo = UserRepository(session)
    if ident.isdigit():
        target = await repo.get_by_id(int(ident))
    else:
        target = await repo.get_by_username(ident)
    if not target:
        await message.answer("❌ User not found. They must start the bot at least once first.")
        return
    target.role = role
    await AuditRepository(session).log(actor_id=db_user.id, action="staff_promoted", target_id=str(target.id), metadata={"role": role.value})
    await message.answer(f"✅ User <code>{target.id}</code> (@{escape_html(target.username or 'N/A')}) is now <b>{role.value.upper()}</b>.", parse_mode="HTML")


@router.callback_query(F.data == "admin:staff_rem")
async def cb_admin_staff_rem(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    await state.set_state(AdminStaffStates.entering_remove_admin)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        f"{emojis.render('admin')} Enter Staff User ID or <code>@username</code> to demote to regular USER:",
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="admin:home", back_cb="admin:staff"),
    )
    await callback.answer()


@router.message(AdminStaffStates.entering_remove_admin)
async def msg_admin_staff_rem(message: Message, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int) -> None:
    await state.clear()
    raw = (message.text or "").strip()
    repo = UserRepository(session)
    target = await repo.get_by_id(int(raw)) if raw.isdigit() else await repo.get_by_username(raw)
    if not target or target.id == owner_id:
        await message.answer("⚠️ User not found or protected Owner ID.")
        return
    target.role = UserRole.USER
    await AuditRepository(session).log(actor_id=db_user.id, action="staff_demoted", target_id=str(target.id))
    await message.answer(f"✅ User <code>{target.id}</code> demoted to USER.", parse_mode="HTML")


# ---------------------------------------------------------------------------
# Bot Configuration, Themes, Emojis, Analytics
# ---------------------------------------------------------------------------


@router.callback_query(F.data == "admin:config")
async def cb_admin_config(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    theme, _, configs = await load_ui_context(session)
    maint = bool(configs.get("maintenance_mode", False))
    body = (
        f"➤ <b>Admin Group ID:</b> <code>{configs.get('admin_group_id') or 'Not set'}</code>\n"
        f"➤ <b>Vouch Channel ID:</b> <code>{configs.get('vouch_channel_id') or 'Not set'}</code>\n"
        f"➤ <b>Support Username:</b> <code>{escape_html(configs.get('support_username') or 'Not set')}</code>\n"
        f"➤ <b>Bot Name:</b> <code>{escape_html(configs.get('bot_name') or 'Default')}</code>\n"
        f"➤ <b>Default Currency:</b> <code>{escape_html(configs.get('default_currency') or 'INR')}</code>\n"
        f"➤ <b>Maintenance Mode:</b> <code>{'ON' if maint else 'OFF'}</code>"
    )
    await edit_or_send(callback, format_section("⚙️ <b>Bot Configuration</b>", body), reply_markup=admin_config_keyboard(maint, theme))
    await callback.answer()


@router.callback_query(F.data == "admin:cfg:toggle_maintenance")
async def cb_cfg_toggle_maint(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    cfg = ConfigRepository(session)
    cur = bool(await cfg.get("maintenance_mode", False))
    await cfg.set("maintenance_mode", not cur, updated_by=db_user.id)
    await cb_admin_config(callback, session, db_user, owner_id)


@router.callback_query(F.data == "admin:cfg:main_groups")
async def cb_cfg_main_groups(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    theme, emojis, configs = await load_ui_context(session)
    groups = configs.get("main_groups") or []
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button("Add Main Group Link", callback_data="admin:cfg:add_main_group", purpose="accept", row_index=0, theme=theme, emoji_key="success", emojis=emojis)
    )
    for idx, grp in enumerate(groups):
        title = grp.get("title") or f"Main Group #{idx + 1}"
        builder.row(
            styled_button(
                f"Remove: {title}",
                callback_data=f"admin:cfg:del_main_group:{idx}",
                purpose="decline",
                row_index=idx + 1,
                theme=theme,
                emoji_key="failed",
                emojis=emojis,
            )
        )
    builder.row(styled_button("Back to Config", callback_data="admin:config", purpose="back", row_index=len(groups) + 1, theme=theme, emoji_key="refresh", emojis=emojis))
    lines = [f"➤ <b>{escape_html(g.get('title', 'Main Group'))}</b>: {escape_html(g.get('url', ''))}" for g in groups]
    await edit_or_send(
        callback,
        format_section(f"{emojis.render('plane')} <b>Main Groups (Start Menu)</b>", "\n".join(lines) or "No main group links added yet."),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:cfg:add_main_group")
async def cb_cfg_add_main_group(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    await state.set_state(AdminConfigStates.entering_main_group_link)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        f"{emojis.render('plane')} Send the Main Group link as <code>Title | https://t.me/...</code> (or just <code>https://t.me/...</code>):",
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="admin:cfg:main_groups"),
    )
    await callback.answer()


@router.message(AdminConfigStates.entering_main_group_link)
async def msg_cfg_add_main_group(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    raw = (message.text or "").strip()
    if "|" in raw:
        title, url = [p.strip() for p in raw.split("|", 1)]
    else:
        title, url = "Main Group", raw
    if not (url.startswith("https://t.me/") or url.startswith("http://t.me/")):
        await message.answer("⚠️ Please provide a valid Telegram link starting with <code>https://t.me/</code>.", parse_mode="HTML")
        return
    cfg = ConfigRepository(session)
    groups = list(await cfg.get("main_groups") or [])
    groups.append({"title": title[:64], "url": url})
    await cfg.set("main_groups", groups, updated_by=db_user.id)
    await message.answer(f"✅ Added Main Group link: <b>{escape_html(title)}</b> ({len(groups)} total).", parse_mode="HTML")


@router.callback_query(F.data.startswith("admin:cfg:del_main_group:"))
async def cb_cfg_del_main_group(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    idx = int(callback.data.split(":")[3])  # type: ignore[union-attr]
    cfg = ConfigRepository(session)
    groups = list(await cfg.get("main_groups") or [])
    if 0 <= idx < len(groups):
        groups.pop(idx)
        await cfg.set("main_groups", groups, updated_by=db_user.id)
    await cb_cfg_main_groups(callback, session, db_user, owner_id)


@router.callback_query(F.data == "admin:cfg:escrow_rooms")
async def cb_cfg_escrow_rooms(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    theme, emojis, configs = await load_ui_context(session)
    rooms = configs.get("escrow_room_chat_ids") or []
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button("Add Escrow Room GC (Chat ID)", callback_data="admin:cfg:add_escrow_room", purpose="accept", row_index=0, theme=theme, emoji_key="success", emojis=emojis)
    )
    for idx, r in enumerate(rooms):
        r_title = r.get("title") or str(r.get("chat_id"))
        builder.row(
            styled_button(
                f"Remove: {r_title}",
                callback_data=f"admin:cfg:del_escrow_room:{idx}",
                purpose="decline",
                row_index=idx + 1,
                theme=theme,
                emoji_key="failed",
                emojis=emojis,
            )
        )
    builder.row(styled_button("Back to Config", callback_data="admin:config", purpose="back", row_index=len(rooms) + 1, theme=theme, emoji_key="refresh", emojis=emojis))
    lines = [
        f"➤ <b>{escape_html(r.get('title', 'Room'))}</b> (<code>{r.get('chat_id')}</code>) — {'Busy' if r.get('busy_deal_id') else 'Free'}"
        for r in rooms
    ]
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('escrow')} <b>Automated Escrow Room GCs</b>",
            "\n".join(lines) or "No Escrow Room GCs added yet. Run <code>/addescrowgc</code> inside any group where the bot is Admin, or add its Chat ID here.",
        ),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:cfg:add_escrow_room")
async def cb_cfg_add_escrow_room(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    await state.set_state(AdminConfigStates.entering_escrow_room_chat_id)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        f"{emojis.render('escrow')} Send the Group Chat ID as <code>-1001234567890</code> or <code>Title | -1001234567890</code>:",
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="admin:cfg:escrow_rooms"),
    )
    await callback.answer()


@router.message(AdminConfigStates.entering_escrow_room_chat_id)
async def msg_cfg_add_escrow_room(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    raw = (message.text or "").strip()
    if "|" in raw:
        title, cid_str = [p.strip() for p in raw.split("|", 1)]
    else:
        title, cid_str = "Escrow Room", raw
    if not cid_str.lstrip("-").isdigit():
        await message.answer("Invalid Chat ID.")
        return
    chat_id = int(cid_str)

    # Validate that the bot is actually in the group and has Admin invite permissions
    if message.bot:
        try:
            chat_info = await message.bot.get_chat(chat_id)
            if title == "Escrow Room" and chat_info.title:
                title = chat_info.title
            bot_member = await message.bot.get_chat_member(chat_id, message.bot.id)
            if bot_member.status not in {"administrator", "creator"}:
                await message.answer(
                    f"Bot is in <b>{escape_html(title)}</b> (<code>{chat_id}</code>) but is NOT an Admin.\n"
                    "Promote the bot to Admin with <b>Invite Users</b> & <b>Ban Users</b> permissions first, then add it again.",
                    parse_mode="HTML",
                )
                return
        except Exception as exc:
            await message.answer(
                f"Could not access group <code>{chat_id}</code>: <code>{escape_html(str(exc))}</code>\n\n"
                "Make sure:\n"
                "1. The bot is added to that group\n"
                "2. The bot is an Admin with Invite Users & Ban Users\n"
                "3. Or simply run <code>/addescrowgc</code> directly inside that group.",
                parse_mode="HTML",
            )
            return

    cfg = ConfigRepository(session)
    rooms = list(await cfg.get("escrow_room_chat_ids") or [])
    if not any(int(r.get("chat_id", 0)) == chat_id for r in rooms):
        rooms.append({"chat_id": chat_id, "title": title[:64], "busy_deal_id": None})
        await cfg.set("escrow_room_chat_ids", rooms, updated_by=db_user.id)
    await message.answer(f"Added Escrow Room GC <b>{escape_html(title)}</b> (<code>{chat_id}</code>).", parse_mode="HTML")


@router.callback_query(F.data.startswith("admin:cfg:del_escrow_room:"))
async def cb_cfg_del_escrow_room(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    idx = int(callback.data.split(":")[3])  # type: ignore[union-attr]
    cfg = ConfigRepository(session)
    rooms = list(await cfg.get("escrow_room_chat_ids") or [])
    if 0 <= idx < len(rooms):
        rooms.pop(idx)
        await cfg.set("escrow_room_chat_ids", rooms, updated_by=db_user.id)
    await cb_cfg_escrow_rooms(callback, session, db_user, owner_id)


@router.callback_query(F.data == "admin:cfg:currencies")
async def cb_cfg_currencies(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    from escrow_bot.services.deal_service import (
        ALL_SUPPORTED_CURRENCIES,
        get_enabled_currencies,
        get_fee_for_currency,
    )

    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    theme, emojis, configs = await load_ui_context(session)
    enabled = set(get_enabled_currencies(configs))
    builder = InlineKeyboardBuilder()
    for idx, cur in enumerate(ALL_SUPPORTED_CURRENCIES):
        is_on = cur in enabled
        fee_val = get_fee_for_currency(configs, cur)
        builder.row(
            styled_button(
                f"{cur}: {'ON' if is_on else 'OFF'}",
                callback_data=f"admin:cfg:cur_toggle:{cur}",
                purpose="accept" if is_on else "decline",
                row_index=idx,
                theme=theme,
                emoji_key="success" if is_on else "failed",
                emojis=emojis,
            ),
            styled_button(
                f"Fee: {fee_val}%",
                callback_data=f"admin:cfg:cur_fee:{cur}",
                purpose="navigation",
                row_index=idx,
                theme=theme,
                emoji_key="coin",
                emojis=emojis,
            ),
        )
    builder.row(styled_button("Back to Config", callback_data="admin:config", purpose="back", row_index=len(ALL_SUPPORTED_CURRENCIES), theme=theme, emoji_key="refresh", emojis=emojis))
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('coin')} <b>Currencies & Fee Tiers</b>",
            "Toggle which currencies appear in Deal Creation and set per-currency escrow fee %:",
        ),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:cfg:cur_toggle:"))
async def cb_cfg_cur_toggle(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    from escrow_bot.services.deal_service import get_enabled_currencies

    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    cur = callback.data.split(":")[3].upper()  # type: ignore[union-attr]
    cfg = ConfigRepository(session)
    configs = await cfg.get_all()
    enabled = get_enabled_currencies(configs)
    if cur in enabled:
        if len(enabled) <= 1:
            await callback.answer("At least one currency must remain enabled.", show_alert=True)
            return
        enabled.remove(cur)
    else:
        enabled.append(cur)
    await cfg.set("enabled_currencies", enabled, updated_by=db_user.id)
    await cb_cfg_currencies(callback, session, db_user, owner_id)


@router.callback_query(F.data.startswith("admin:cfg:cur_fee:"))
async def cb_cfg_cur_fee(callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    cur = callback.data.split(":")[3].upper()  # type: ignore[union-attr]
    await state.set_state(AdminConfigStates.entering_currency_fee)
    await state.update_data(fee_currency=cur)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        f"{emojis.render('coin')} Enter Escrow Fee % for <b>{escape_html(cur)}</b> (e.g. <code>5</code> or <code>2.5</code>):",
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="admin:cfg:currencies"),
    )
    await callback.answer()


@router.message(AdminConfigStates.entering_currency_fee)
async def msg_cfg_cur_fee(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    data = await state.get_data()
    cur = data["fee_currency"]
    await state.clear()
    try:
        val = float((message.text or "").strip())
        if not (0.0 <= val <= 50.0):
            raise ValueError
    except ValueError:
        await message.answer("⚠️ Enter a valid percentage between 0 and 50.")
        return
    cfg = ConfigRepository(session)
    fees = dict(await cfg.get("currency_fees") or {})
    fees[cur] = val
    await cfg.set("currency_fees", fees, updated_by=db_user.id)
    await message.answer(f"✅ Fee for <b>{escape_html(cur)}</b> set to <code>{val}%</code>.", parse_mode="HTML")


@router.callback_query(F.data == "admin:cfg:escrow_groups")
async def cb_cfg_escrow_groups(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    theme, _, configs = await load_ui_context(session)
    groups = configs.get("escrow_groups") or []
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button("➕ Add Escrow Group Link", callback_data="admin:cfg:add_group_link", purpose="accept", row_index=0, theme=theme)
    )
    for idx, grp in enumerate(groups):
        title = grp.get("title") or f"Group #{idx + 1}"
        builder.row(
            styled_button(
                f"🗑️ Remove: {title}",
                callback_data=f"admin:cfg:del_group_link:{idx}",
                purpose="decline",
                row_index=idx + 1,
                theme=theme,
            )
        )
    builder.row(styled_button("⬅️ Back to Config", callback_data="admin:config", purpose="back", row_index=len(groups) + 1, theme=theme))
    lines = [f"• <b>{escape_html(g.get('title', 'Room'))}</b>: {escape_html(g.get('url', ''))}" for g in groups]
    await edit_or_send(
        callback,
        format_section("🏛️ <b>Escrow Group Links</b>", "\n".join(lines) or "No escrow group links added yet."),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:cfg:add_group_link")
async def cb_cfg_add_group_link(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    await state.set_state(AdminConfigStates.entering_escrow_group_link)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        f"{emojis.render('plane')} Send the Escrow Group link as <code>Title | https://t.me/...</code> (or just the <code>https://t.me/...</code> URL):",
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="admin:cfg:escrow_groups"),
    )
    await callback.answer()


@router.message(AdminConfigStates.entering_escrow_group_link)
async def msg_cfg_add_group_link(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    raw = (message.text or "").strip()
    if "|" in raw:
        title, url = [p.strip() for p in raw.split("|", 1)]
    else:
        title, url = "Escrow Room", raw
    if not (url.startswith("https://t.me/") or url.startswith("http://t.me/")):
        await message.answer("⚠️ Please provide a valid Telegram link starting with <code>https://t.me/</code>.", parse_mode="HTML")
        return
    cfg = ConfigRepository(session)
    groups = list(await cfg.get("escrow_groups") or [])
    groups.append({"title": title[:64], "url": url})
    await cfg.set("escrow_groups", groups, updated_by=db_user.id)
    await message.answer(f"✅ Added escrow group link: <b>{escape_html(title)}</b> ({len(groups)} total).", parse_mode="HTML")


@router.callback_query(F.data.startswith("admin:cfg:del_group_link:"))
async def cb_cfg_del_group_link(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    idx = int(callback.data.split(":")[3])  # type: ignore[union-attr]
    cfg = ConfigRepository(session)
    groups = list(await cfg.get("escrow_groups") or [])
    if 0 <= idx < len(groups):
        groups.pop(idx)
        await cfg.set("escrow_groups", groups, updated_by=db_user.id)
    await cb_cfg_escrow_groups(callback, session, db_user, owner_id)


@router.callback_query(F.data.startswith("admin:cfg:"))
async def cb_cfg_prompt(callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    key = callback.data.split(":")[2]  # type: ignore[union-attr]
    mapping = {
        "admin_group_id": (AdminConfigStates.entering_admin_group_id, "Enter the Admin Group Telegram Chat ID (e.g. <code>-1001234567890</code>):"),
        "vouch_channel": (AdminConfigStates.entering_vouch_channel_id, "Enter the Vouch Channel Chat ID (e.g. <code>-1001234567890</code>). Make sure the bot is an Admin in that channel:"),
        "fee_percent": (AdminConfigStates.entering_fee_percent, "Enter Escrow Fee percentage (e.g. <code>5</code> or <code>2.5</code>):"),
        "auto_cancel": (AdminConfigStates.entering_auto_cancel_minutes, "Enter Auto-Cancel timeout in minutes (e.g. <code>60</code> for 1 hour):"),
        "support_username": (AdminConfigStates.entering_support_username, "Enter Support @username:"),
        "bot_name": (AdminConfigStates.entering_bot_name, "Enter new Bot Display Name:"),
        "welcome_message": (AdminConfigStates.entering_welcome_message, "Enter custom Welcome Message:"),
        "categories": (AdminConfigStates.entering_categories, "Enter comma-separated Deal Categories:"),
        "currency": (AdminConfigStates.entering_currency, "Enter default currency code (e.g. <code>INR</code> or <code>USD</code>):"),
        "request_template": (AdminConfigStates.entering_request_template, "Enter custom Admin Request Template (placeholders: {deal_code}, {buyer}, {seller}, {amount}, {category}, {description}, {terms}, {status}):"),
    }
    if key not in mapping:
        return
    st, prompt = mapping[key]
    await state.set_state(st)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(callback, prompt, reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="admin:config"))
    await callback.answer()


@router.message(AdminConfigStates.entering_fee_percent)
async def msg_cfg_fee_percent(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    try:
        val = float((message.text or "").strip())
        if not (0.0 <= val <= 50.0):
            raise ValueError
    except ValueError:
        await message.answer("⚠️ Enter a valid percentage between 0 and 50.")
        return
    await ConfigRepository(session).set("escrow_fee_percent", val, updated_by=db_user.id)
    await message.answer(f"✅ Escrow fee set to <code>{val}%</code>.", parse_mode="HTML")


@router.message(AdminConfigStates.entering_auto_cancel_minutes)
async def msg_cfg_auto_cancel(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (5 <= int(raw) <= 10080):
        await message.answer("⚠️ Enter a valid number of minutes (5–10080).")
        return
    await ConfigRepository(session).set("auto_cancel_minutes", int(raw), updated_by=db_user.id)
    await message.answer(f"✅ Auto-cancel timeout set to <code>{raw}</code> minutes.", parse_mode="HTML")


@router.message(AdminConfigStates.entering_admin_group_id)
async def msg_cfg_group(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    raw = (message.text or "").strip()
    if not raw.lstrip("-").isdigit():
        await message.answer("Invalid Chat ID.")
        return
    await ConfigRepository(session).set("admin_group_id", int(raw), updated_by=db_user.id)
    await message.answer(f"Admin Group ID saved: <code>{raw}</code>", parse_mode="HTML")


@router.message(AdminConfigStates.entering_vouch_channel_id)
async def msg_cfg_vouch_channel(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    raw = (message.text or "").strip()
    if raw.lower() == "clear":
        await ConfigRepository(session).set("vouch_channel_id", None, updated_by=db_user.id)
        await message.answer("Vouch Channel cleared.")
        return
    if not raw.lstrip("-").isdigit():
        await message.answer("Invalid Channel Chat ID.")
        return
    cid = int(raw)
    if message.bot:
        try:
            chat_info = await message.bot.get_chat(cid)
            bot_member = await message.bot.get_chat_member(cid, message.bot.id)
            if bot_member.status not in {"administrator", "creator"}:
                await message.answer(
                    f"Bot is not an Admin in <b>{escape_html(chat_info.title or cid)}</b>. Promote the bot to Admin with Post Messages permission first.",
                    parse_mode="HTML",
                )
                return
        except Exception as exc:
            await message.answer(
                f"Could not access channel <code>{cid}</code>: <code>{escape_html(str(exc))}</code>\nMake sure the bot is added as Admin in that channel.",
                parse_mode="HTML",
            )
            return
    await ConfigRepository(session).set("vouch_channel_id", cid, updated_by=db_user.id)
    await message.answer(f"Vouch Channel ID saved: <code>{cid}</code>", parse_mode="HTML")


@router.message(AdminConfigStates.entering_support_username)
async def msg_cfg_support(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    val = (message.text or "").strip().lstrip("@")
    await ConfigRepository(session).set("support_username", val, updated_by=db_user.id)
    await message.answer(f"✅ Support username set to @{escape_html(val)}", parse_mode="HTML")


@router.message(AdminConfigStates.entering_bot_name)
async def msg_cfg_botname(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    val = validate_text_length(message.text or "", 2, 64)
    if val:
        await ConfigRepository(session).set("bot_name", val, updated_by=db_user.id)
        await message.answer(f"✅ Bot name updated to <b>{escape_html(val)}</b>.", parse_mode="HTML")


@router.message(AdminConfigStates.entering_welcome_message)
async def msg_cfg_welcome(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    val = validate_text_length(message.text or "", 5, 1000)
    if val:
        await ConfigRepository(session).set("welcome_message", val, updated_by=db_user.id)
        await message.answer("✅ Welcome message updated.")


@router.message(AdminConfigStates.entering_categories)
async def msg_cfg_categories(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    cats = [c.strip() for c in (message.text or "").split(",") if c.strip()]
    if cats:
        await ConfigRepository(session).set("deal_categories", cats[:12], updated_by=db_user.id)
        await message.answer(f"✅ Saved {len(cats[:12])} categories.")


@router.message(AdminConfigStates.entering_currency)
async def msg_cfg_currency(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    cur = (message.text or "").strip().upper()[:10]
    if cur:
        await ConfigRepository(session).set("default_currency", cur, updated_by=db_user.id)
        await message.answer(f"✅ Default currency set to <code>{escape_html(cur)}</code>.", parse_mode="HTML")


@router.message(AdminConfigStates.entering_request_template)
async def msg_cfg_template(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    val = (message.text or "").strip()
    await ConfigRepository(session).set("admin_request_template", val if val.lower() != "reset" else None, updated_by=db_user.id)
    await message.answer("✅ Admin request template updated.")


# Button Themes
@router.callback_query(F.data == "admin:themes")
async def cb_admin_themes(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    theme = await ThemeService(session).get_theme()
    await edit_or_send(
        callback,
        format_section("🎨 <b>Button Theme Studio</b>", f"Active Preset: <b>{theme.preset}</b>"),
        reply_markup=admin_theme_keyboard(theme),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:theme_preset:"))
async def cb_theme_preset(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    preset = callback.data.split(":")[2]  # type: ignore[union-attr]
    await ThemeService(session).set_preset(preset, db_user.id)
    await cb_admin_themes(callback, session, db_user, owner_id)


@router.callback_query(F.data == "admin:theme_custom")
async def cb_theme_custom(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    theme = await ThemeService(session).get_theme()
    await edit_or_send(
        callback,
        format_section("🎛️ <b>Customize Individual Buttons</b>", "Select a button purpose to override its style:"),
        reply_markup=admin_theme_purposes_keyboard(theme),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:theme_purpose:"))
async def cb_theme_purpose(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    purpose = callback.data.split(":")[2]  # type: ignore[union-attr]
    theme = await ThemeService(session).get_theme()
    await edit_or_send(
        callback,
        f"Select native Telegram style for <b>{escape_html(purpose)}</b>:",
        reply_markup=admin_theme_style_pick_keyboard(purpose, theme),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:theme_set:"))
async def cb_theme_set(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    _, _, purpose, style_str = callback.data.split(":")  # type: ignore[union-attr]
    style = None if style_str == "none" else style_str
    await ThemeService(session).set_button_override(purpose, style, db_user.id)
    await cb_theme_custom(callback, session, db_user, owner_id)


@router.callback_query(F.data == "admin:theme_preview")
async def cb_theme_preview(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    theme = await ThemeService(session).get_theme()
    builder = InlineKeyboardBuilder()
    builder.row(
        styled_button("➕ Create Deal (primary)", callback_data="noop", purpose="create_deal", row_index=0, theme=theme),
    )
    builder.row(
        styled_button("✅ Accept (success)", callback_data="noop", purpose="accept", row_index=1, theme=theme),
        styled_button("❌ Decline (danger)", callback_data="noop", purpose="decline", row_index=1, theme=theme),
    )
    builder.row(
        styled_button("⬅️ Back to Themes", callback_data="admin:themes", purpose="back", row_index=2, theme=theme),
    )
    await edit_or_send(
        callback,
        format_section("👁️ <b>Theme Keyboard Preview</b>", f"Previewing preset: <b>{theme.preset}</b>"),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:theme_reset")
async def cb_theme_reset(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    await ThemeService(session).reset_theme(db_user.id)
    await cb_admin_themes(callback, session, db_user, owner_id)


# Custom Emojis
@router.callback_query(F.data == "admin:emojis")
async def cb_admin_emojis(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    theme = await ThemeService(session).get_theme()
    custom_ids = await EmojiService(session).get_custom_ids()
    await edit_or_send(
        callback,
        format_section("✨ <b>Premium Custom Emoji Manager</b>", "Select an emoji slot to configure its Telegram Custom Emoji ID:"),
        reply_markup=admin_emoji_list_keyboard(custom_ids, theme),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:emoji_edit:"))
async def cb_emoji_edit(callback: CallbackQuery, state: FSMContext, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    key = callback.data.split(":")[2]  # type: ignore[union-attr]
    await state.set_state(AdminConfigStates.entering_emoji_id)
    await state.update_data(emoji_key=key)
    await edit_or_send(
        callback,
        f"✨ Send the numeric Telegram <code>custom_emoji_id</code> for <b>{escape_html(key)}</b> (or send <code>clear</code> to use Unicode fallback):",
    )
    await callback.answer()


@router.message(AdminConfigStates.entering_emoji_id)
async def msg_emoji_id(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    data = await state.get_data()
    key = data["emoji_key"]
    await state.clear()
    raw = (message.text or "").strip()
    if raw.lower() == "clear":
        await EmojiService(session).set_emoji_id(key, None, db_user.id)
        await message.answer(f"✅ Cleared custom emoji for <b>{escape_html(key)}</b>.", parse_mode="HTML")
        return
    eid = validate_custom_emoji_id(raw)
    if not eid:
        await message.answer("⚠️ Invalid custom_emoji_id (must be 15–22 digits).")
        return
    await EmojiService(session).set_emoji_id(key, eid, db_user.id)
    await message.answer(f"✅ Updated <b>{escape_html(key)}</b> → <tg-emoji emoji-id=\"{eid}\">✨</tg-emoji>", parse_mode="HTML")


@router.callback_query(F.data == "admin:emoji_test")
async def cb_emoji_test(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    em = await EmojiService(session).get_map()
    lines = [f"• <b>{k}:</b> {em.render(k)}" for k in EMOJI_KEYS]
    theme = await ThemeService(session).get_theme()
    builder = InlineKeyboardBuilder()
    builder.row(styled_button("⬅️ Back", callback_data="admin:emojis", purpose="back", theme=theme))
    await edit_or_send(
        callback,
        format_section("🧪 <b>Custom Emoji Render Test</b>", "\n".join(lines)),
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:emoji_reset")
async def cb_emoji_reset(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_owner(db_user, owner_id):
        await callback.answer("Owner only.", show_alert=True)
        return
    await EmojiService(session).reset_all(db_user.id)
    await cb_admin_emojis(callback, session, db_user, owner_id)


# Analytics & CSV
@router.callback_query(F.data == "admin:analytics")
async def cb_admin_analytics(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    stats_svc = StatisticsService(session)
    d1 = await stats_svc.get_period_analytics(1)
    d7 = await stats_svc.get_period_analytics(7)
    d30 = await stats_svc.get_period_analytics(30)
    perf = await stats_svc.get_admin_performance()
    perf_lines = [
        f"• @{escape_html(p['username'] or str(p['user_id']))}: {p['completed']}/{p['assigned']} completed"
        for p in perf[:8]
    ]
    body = (
        f"<b>24 Hours:</b> {d1['new_users']} users | {d1['new_deals']} deals | Vol: {d1['volume']}\n"
        f"<b>7 Days:</b> {d7['new_users']} users | {d7['new_deals']} deals | Vol: {d7['volume']}\n"
        f"<b>30 Days:</b> {d30['new_users']} users | {d30['new_deals']} deals | Vol: {d30['volume']}\n\n"
        f"<b>Admin Performance:</b>\n" + ("\n".join(perf_lines) or "No staff activity yet.")
    )
    theme, _, _ = await load_ui_context(session)
    builder = InlineKeyboardBuilder()
    builder.row(styled_button("📥 Export Deals CSV", callback_data="admin:analytics_csv", purpose="create_deal", theme=theme))
    builder.row(styled_button("⬅️ Back", callback_data="admin:home", purpose="back", theme=theme))
    await edit_or_send(callback, format_section("📊 <b>Platform Analytics</b>", body), reply_markup=builder.as_markup())
    await callback.answer()


@router.callback_query(F.data == "admin:analytics_csv")
async def cb_admin_analytics_csv(callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int) -> None:
    if not is_staff(db_user, owner_id=owner_id):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    csv_bytes = await StatisticsService(session).export_deals_csv()
    doc = BufferedInputFile(csv_bytes, filename="escrow_deals_report.csv")
    if callback.message:
        await callback.message.answer_document(doc, caption="📊 Exported Escrow Deals Report (CSV)")
    await callback.answer("CSV exported!")


@router.callback_query(F.data == "noop")
async def cb_noop(callback: CallbackQuery) -> None:
    await callback.answer("Preview button")
