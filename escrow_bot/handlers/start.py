from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.config import get_settings
from escrow_bot.database.models import DealStatus, User
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.handlers.common import edit_or_send, load_ui_context
from escrow_bot.keyboards.deal import deal_detail_keyboard
from escrow_bot.keyboards.user import back_home_keyboard, main_menu_keyboard
from escrow_bot.utils.formatting import escape_html, format_deal_card, format_section, format_welcome_banner
from escrow_bot.utils.permissions import can_manage_deal, can_open_admin_panel, is_deal_party, is_staff

router = Router(name="start")


async def render_home(
    event: Message | CallbackQuery,
    session: AsyncSession,
    db_user: User,
    owner_id: int,
) -> None:
    theme, emojis, configs = await load_ui_context(session)
    bot_name = configs.get("bot_name") or get_settings().default_bot_name
    custom_welcome = configs.get("welcome_message")
    text = format_welcome_banner(bot_name, db_user, emojis, custom_welcome=custom_welcome)
    kb = main_menu_keyboard(
        theme, emojis, is_staff_member=can_open_admin_panel(db_user, owner_id=owner_id)
    )
    await edit_or_send(event, text, reply_markup=kb)


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
    owner_id: int,
) -> None:
    await state.clear()
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 2 and parts[1].strip().startswith("deal_"):
        deal_code = parts[1].strip()[5:]
        deal = await DealRepository(session).get_by_code(deal_code)
        if deal:
            if deal.initiator_id != db_user.id:
                if deal.buyer_id is None and deal.status == DealStatus.WAITING_FOR_BUYER:
                    deal.buyer_id = db_user.id
                    deal.buyer_username = db_user.username
                elif deal.seller_id is None and deal.status == DealStatus.WAITING_FOR_SELLER:
                    deal.seller_id = db_user.id
                    deal.seller_username = db_user.username
                await session.flush()
            if is_deal_party(db_user.id, deal) or can_manage_deal(db_user, deal, owner_id):
                theme, emojis, _ = await load_ui_context(session)
                await message.answer(
                    format_section(
                        f"{emojis.render('escrow')} <b>Escrow Deal Invitation</b>",
                        format_deal_card(deal, emojis),
                    ),
                    reply_markup=deal_detail_keyboard(
                        deal,
                        db_user,
                        theme,
                        emojis,
                        is_assigned_admin_or_owner=can_manage_deal(db_user, deal, owner_id),
                    ),
                    parse_mode="HTML",
                )
                return
    await render_home(message, session, db_user, owner_id)


@router.callback_query(F.data == "nav:home")
async def cb_home(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
    owner_id: int,
) -> None:
    await state.clear()
    await render_home(callback, session, db_user, owner_id)
    await callback.answer()


@router.message(Command("id"))
async def cmd_id(message: Message) -> None:
    chat_id = message.chat.id
    user_id = message.from_user.id if message.from_user else "N/A"
    text = format_section(
        "🆔 <b>Telegram Identifiers</b>",
        f"<b>Your User ID:</b> <code>{user_id}</code>\n"
        f"<b>Current Chat ID:</b> <code>{chat_id}</code>\n"
        f"<b>Chat Type:</b> <code>{escape_html(message.chat.type)}</code>",
    )
    await message.answer(text, parse_mode="HTML")


@router.message(Command("help"))
async def cmd_help(
    message: Message,
    session: AsyncSession,
    db_user: User,
    owner_id: int,
) -> None:
    theme, emojis, _ = await load_ui_context(session)
    staff_cmds = ""
    if is_staff(db_user, owner_id=owner_id):
        staff_cmds = (
            "\n\n<b>Staff & Admin Commands:</b>\n"
            "• <code>/admin</code> — Open Admin Dashboard\n"
            "• <code>/stats</code> — Platform statistics\n"
            "• <code>/users</code> — Browse users\n"
            "• <code>/deals</code> — Browse deals\n"
            "• <code>/userinfo &lt;id|@user&gt;</code> — Inspect user\n"
            "• <code>/dealinfo &lt;deal_code&gt;</code> — Inspect deal\n"
            "• <code>/broadcast</code> — Launch broadcast manager\n"
            "• <code>/ban &lt;id&gt;</code> / <code>/unban &lt;id&gt;</code>\n"
            "• <code>/addadmin &lt;id&gt;</code> / <code>/removeadmin &lt;id&gt;</code>\n"
            "• <code>/setgroup [chat_id]</code> — Set admin group\n"
            "• <code>/maintenance</code> — Toggle maintenance mode"
        )
    body = (
        "<b>User Commands:</b>\n"
        "• <code>/start</code> — Open Main Dashboard\n"
        "• <code>/settings</code> — Notification & currency preferences\n"
        "• <code>/id</code> — View your User ID & Chat ID\n"
        "• <code>/help</code> — Show this help guide"
        f"{staff_cmds}"
    )
    text = format_section(f"{emojis.render('support')} <b>Help & Commands</b>", body)
    await message.answer(text, reply_markup=back_home_keyboard(theme, emojis), parse_mode="HTML")
