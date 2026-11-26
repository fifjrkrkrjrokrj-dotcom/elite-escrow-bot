from decimal import Decimal

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import DealStatus, User
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.handlers.common import DEFAULT_CATEGORIES, edit_or_send, load_ui_context
from escrow_bot.keyboards.deal import (
    confirm_action_keyboard,
    counterparty_invite_keyboard,
    deal_categories_keyboard,
    deal_currency_keyboard,
    deal_detail_keyboard,
    deal_list_keyboard,
    deal_review_keyboard,
    deal_role_keyboard,
    deal_terms_skip_keyboard,
)
from escrow_bot.keyboards.user import cancel_back_keyboard, main_menu_keyboard
from escrow_bot.services.deal_service import DealService, DealTransitionError, get_enabled_currencies
from escrow_bot.services.notification_service import NotificationService
from escrow_bot.services.statistics_service import ACTIVE_STATUSES, PENDING_STATUSES
from escrow_bot.states.deal_states import DealCreateStates
from escrow_bot.utils.formatting import escape_html, format_deal_card, format_section
from escrow_bot.utils.permissions import can_manage_deal, is_deal_party, is_staff
from escrow_bot.utils.validators import (
    parse_amount_and_currency,
    parse_counterparty_input,
    validate_text_length,
)

router = Router(name="deals")
PAGE_SIZE = 6


@router.callback_query(F.data == "deal:create")
async def cb_deal_create_start(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User
) -> None:
    if db_user.is_restricted:
        await callback.answer("Your account is restricted from creating deals.", show_alert=True)
        return
    theme, emojis, _ = await load_ui_context(session)
    await state.clear()
    await state.set_state(DealCreateStates.choosing_role)
    text = format_section(
        f"{emojis.render('escrow')} <b>Create New Escrow — Step 1/7</b>",
        "Select your role in this transaction:",
    )
    await edit_or_send(callback, text, reply_markup=deal_role_keyboard(theme, emojis))
    await callback.answer()


@router.callback_query(DealCreateStates.choosing_role, F.data.startswith("deal:role:"))
async def cb_deal_role(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    role = callback.data.split(":")[2]  # type: ignore[union-attr]
    await state.update_data(initiator_role=role)
    await state.set_state(DealCreateStates.entering_counterparty)
    theme, emojis, _ = await load_ui_context(session)
    other = "Seller" if role == "buyer" else "Buyer"
    text = format_section(
        f"{emojis.render('escrow')} <b>Create Escrow — Step 2/7</b>",
        f"Enter the <b>{other}'s</b> Telegram <code>@username</code> or numeric <code>User ID</code>:",
    )
    await edit_or_send(
        callback,
        text,
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="deal:create:cancel", back_cb="deal:create"),
    )
    await callback.answer()


@router.message(DealCreateStates.entering_counterparty)
async def msg_deal_counterparty(
    message: Message, state: FSMContext, session: AsyncSession, db_user: User
) -> None:
    theme, emojis, _ = await load_ui_context(session)
    kb = cancel_back_keyboard(theme, emojis, cancel_cb="deal:create:cancel", back_cb="deal:create")
    uid, uname = parse_counterparty_input(message.text or "")
    if not uid and not uname:
        await message.answer(
            f"{emojis.render('warning')} Please enter a valid Telegram @username (min 5 chars) or numeric User ID.",
            reply_markup=kb,
            parse_mode="HTML",
        )
        return
    if uid == db_user.id or (uname and db_user.username and uname == db_user.username.lower()):
        await message.answer(
            f"{emojis.render('warning')} You cannot create an escrow deal with yourself.",
            reply_markup=kb,
            parse_mode="HTML",
        )
        return

    await state.update_data(counterparty_id=uid, counterparty_username=uname)
    await state.set_state(DealCreateStates.entering_description)
    await message.answer(
        format_section(
            f"{emojis.render('escrow')} <b>Create Escrow — Step 3/7</b>",
            "Enter a clear <b>description</b> of the goods or services:",
        ),
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="deal:create:cancel"),
        parse_mode="HTML",
    )


@router.message(DealCreateStates.entering_description)
async def msg_deal_description(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    theme, emojis, configs = await load_ui_context(session)
    desc = validate_text_length(message.text or "", min_len=5, max_len=2000)
    if not desc:
        await message.answer(
            f"{emojis.render('warning')} Description must be between 5 and 2000 characters.",
            reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="deal:create:cancel"),
            parse_mode="HTML",
        )
        return
    await state.update_data(description=desc)
    await state.set_state(DealCreateStates.choosing_category)
    categories = configs.get("deal_categories") or DEFAULT_CATEGORIES
    await message.answer(
        format_section(
            f"{emojis.render('escrow')} <b>Create Escrow — Step 4/7</b>",
            "Select the <b>deal category</b>:",
        ),
        reply_markup=deal_categories_keyboard(categories, theme, emojis),
        parse_mode="HTML",
    )


@router.callback_query(DealCreateStates.choosing_category, F.data.startswith("deal:cat:"))
async def cb_deal_category(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    cat = callback.data.split(":", 2)[2]  # type: ignore[union-attr]
    await state.update_data(category=cat)
    await state.set_state(DealCreateStates.choosing_currency)
    theme, emojis, configs = await load_ui_context(session)
    enabled = get_enabled_currencies(configs)
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('coin')} <b>Create Escrow — Select Currency Mode</b>",
            f"Choose from enabled currencies (<b>{escape_html(', '.join(enabled))}</b>):",
        ),
        reply_markup=deal_currency_keyboard(theme, emojis, enabled_currencies=enabled),
    )
    await callback.answer()


@router.callback_query(DealCreateStates.choosing_currency, F.data.startswith("deal:cur:"))
async def cb_deal_currency(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    cur = callback.data.split(":")[2]  # type: ignore[union-attr]
    await state.update_data(selected_currency=cur)
    await state.set_state(DealCreateStates.entering_amount)
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('coin')} <b>Create Escrow — Enter Amount ({escape_html(cur)})</b>",
            f"Enter the agreed amount in <b>{escape_html(cur)}</b> (e.g. <code>500</code> or <code>500 {escape_html(cur)}</code>):",
        ),
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="deal:create:cancel"),
    )
    await callback.answer()


@router.message(DealCreateStates.entering_amount)
async def msg_deal_amount(
    message: Message, state: FSMContext, session: AsyncSession, db_user: User
) -> None:
    theme, emojis, configs = await load_ui_context(session)
    kb = cancel_back_keyboard(theme, emojis, cancel_cb="deal:create:cancel")
    data = await state.get_data()
    default_cur = data.get("selected_currency") or configs.get("default_currency") or db_user.preferred_currency or "INR"
    amount, currency = parse_amount_and_currency(message.text or "", default_currency=default_cur)
    if amount is None or currency is None:
        await message.answer(
            f"{emojis.render('warning')} Invalid amount. Example: <code>500</code> or <code>500 {escape_html(default_cur)}</code>",
            reply_markup=kb,
            parse_mode="HTML",
        )
        return
    await state.update_data(amount=str(amount), currency=currency)
    await state.set_state(DealCreateStates.entering_deadline)
    await message.answer(
        format_section(
            f"{emojis.render('escrow')} <b>Create Escrow — Step 6/7</b>",
            "Enter the <b>delivery deadline</b> (e.g. <code>48 hours</code> or <code>2026-12-05</code>):",
        ),
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.message(DealCreateStates.entering_deadline)
async def msg_deal_deadline(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    theme, emojis, _ = await load_ui_context(session)
    deadline = validate_text_length(message.text or "", min_len=2, max_len=120)
    if not deadline:
        await message.answer(
            f"{emojis.render('warning')} Please enter a valid deadline (2–120 characters).",
            reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="deal:create:cancel"),
            parse_mode="HTML",
        )
        return
    await state.update_data(deadline=deadline)
    await state.set_state(DealCreateStates.entering_terms)
    await message.answer(
        format_section(
            f"{emojis.render('escrow')} <b>Create Escrow — Step 7/7</b>",
            "Enter optional <b>terms & conditions</b>, or click Skip:",
        ),
        reply_markup=deal_terms_skip_keyboard(theme, emojis),
        parse_mode="HTML",
    )


async def _show_deal_summary(
    event: Message | CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    data = await state.get_data()
    await state.set_state(DealCreateStates.reviewing)
    theme, emojis, _ = await load_ui_context(session)
    cp = (
        f"@{escape_html(data['counterparty_username'])}"
        if data.get("counterparty_username")
        else f"<code>{data.get('counterparty_id')}</code>"
    )
    body = (
        f"<b>Your Role:</b> {escape_html(data['initiator_role'].title())}\n"
        f"<b>Counterparty:</b> {cp}\n"
        f"<b>Category:</b> {escape_html(data['category'])}\n"
        f"<b>Amount:</b> <code>{escape_html(data['amount'])} {escape_html(data['currency'])}</code>\n"
        f"<b>Deadline:</b> {escape_html(data['deadline'])}\n"
        f"<b>Description:</b>\n<blockquote>{escape_html(data['description'])}</blockquote>\n"
        f"<b>Terms:</b> {escape_html(data.get('terms') or 'Standard platform terms')}"
    )
    text = format_section(
        f"{emojis.render('escrow')} <b>Review Deal Summary</b>",
        body,
        "Submit to notify the counterparty for agreement approval.",
    )
    await edit_or_send(event, text, reply_markup=deal_review_keyboard(theme, emojis))


@router.callback_query(DealCreateStates.entering_terms, F.data == "deal:terms:skip")
async def cb_deal_terms_skip(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    await state.update_data(terms=None)
    await _show_deal_summary(callback, state, session)
    await callback.answer()


@router.message(DealCreateStates.entering_terms)
async def msg_deal_terms(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    terms = validate_text_length(message.text or "", min_len=2, max_len=1500)
    if not terms:
        await message.answer("⚠️ Terms must be 2–1500 characters, or click Skip.")
        return
    await state.update_data(terms=terms)
    await _show_deal_summary(message, state, session)


@router.callback_query(DealCreateStates.reviewing, F.data == "deal:submit")
async def cb_deal_submit(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
    owner_id: int,
) -> None:
    data = await state.get_data()
    await state.clear()
    try:
        deal = await DealService(session).create_deal_request(
            initiator=db_user,
            initiator_role=data["initiator_role"],
            counterparty_id=data.get("counterparty_id"),
            counterparty_username=data.get("counterparty_username"),
            category=data["category"],
            description=data["description"],
            amount=Decimal(data["amount"]),
            currency=data["currency"],
            deadline=data["deadline"],
            terms=data.get("terms"),
        )
    except DealTransitionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    theme, emojis, _ = await load_ui_context(session)
    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    cp_kb = counterparty_invite_keyboard(deal.id, theme, emojis)
    await notifier.notify_counterparty_invitation(deal, reply_markup=cp_kb)

    bot_me = await callback.bot.get_me()  # type: ignore[union-attr]
    invite_link = f"https://t.me/{bot_me.username}?start=deal_{deal.deal_code}"
    text = format_section(
        f"{emojis.render('success')} <b>Escrow Request Submitted</b>",
        format_deal_card(deal, emojis)
        + f"\n\n{emojis.render('plane')} <b>Counterparty Invite Link:</b>\n<code>{escape_html(invite_link)}</code>",
        "Share this invite link with your Buyer/Seller so they can open and approve the deal in the bot.",
    )
    await edit_or_send(callback, text, reply_markup=deal_detail_keyboard(deal, db_user, theme, emojis))
    await callback.answer("Deal request created!")


@router.callback_query(F.data == "deal:create:cancel")
async def cb_deal_create_cancel(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
    owner_id: int,
) -> None:
    await state.clear()
    theme, emojis, _ = await load_ui_context(session)
    kb = main_menu_keyboard(theme, emojis, is_staff_member=is_staff(db_user, owner_id))
    await edit_or_send(
        callback,
        format_section(f"{emojis.render('failed')} <b>Deal Creation Cancelled</b>", "Returned to main menu."),
        reply_markup=kb,
    )
    await callback.answer("Cancelled.")


@router.callback_query(F.data.startswith("deals:list:"))
async def cb_deals_list(
    callback: CallbackQuery, session: AsyncSession, db_user: User
) -> None:
    _, _, category_key, page_str = callback.data.split(":")  # type: ignore[union-attr]
    page = max(0, int(page_str))
    repo = DealRepository(session)
    theme, emojis, _ = await load_ui_context(session)

    if category_key == "active":
        statuses = ACTIVE_STATUSES
        title = f"{emojis.render('lightning')} <b>My Active Deals</b>"
    elif category_key == "pending":
        statuses = PENDING_STATUSES
        title = f"{emojis.render('pending')} <b>Pending Deals</b>"
    else:
        statuses = [DealStatus.COMPLETED, DealStatus.CANCELLED, DealStatus.RESOLVED, DealStatus.DISPUTED]
        title = f"{emojis.render('attachment')} <b>Deal History</b>"

    total = await repo.count_user_deals(db_user.id, statuses=statuses)
    deals = await repo.list_user_deals(
        db_user.id, statuses=statuses, offset=page * PAGE_SIZE, limit=PAGE_SIZE
    )
    body = f"Showing <b>{len(deals)}</b> of <b>{total}</b> deal(s)." if deals else "No deals found in this section."
    kb = deal_list_keyboard(deals, category_key, page, total, PAGE_SIZE, theme, emojis)
    await edit_or_send(callback, format_section(title, body), reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("deal:repeat:"))
async def cb_deal_repeat(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User
) -> None:
    """Pre-fill a new deal from a previous completed/cancelled deal."""
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal or not is_deal_party(db_user.id, deal):
        await callback.answer("Deal not found or unauthorized.", show_alert=True)
        return

    initiator_role = "buyer" if deal.buyer_id == db_user.id else "seller"
    cp_id = deal.seller_id if initiator_role == "buyer" else deal.buyer_id
    cp_uname = deal.seller_username if initiator_role == "buyer" else deal.buyer_username

    theme, emojis, configs = await load_ui_context(session)
    enabled = get_enabled_currencies(configs)
    cur = deal.currency if deal.currency in enabled else enabled[0]

    await state.clear()
    await state.update_data(
        initiator_role=initiator_role,
        counterparty_id=cp_id,
        counterparty_username=cp_uname,
        description=deal.description,
        category=deal.category,
        selected_currency=cur,
        terms=deal.terms,
    )
    await state.set_state(DealCreateStates.entering_amount)
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('refresh')} <b>Repeat Deal — {escape_html(deal.deal_code)}</b>",
            f"Pre-filled counterparty, category (<b>{escape_html(deal.category)}</b>), and terms.\n"
            f"Enter the new amount in <b>{escape_html(cur)}</b>:",
        ),
        reply_markup=cancel_back_keyboard(theme, emojis, cancel_cb="deal:create:cancel"),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("deal:view:"))
async def cb_deal_view(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal:
        await callback.answer("Deal not found.", show_alert=True)
        return
    if not is_deal_party(db_user.id, deal) and not can_manage_deal(db_user, deal, owner_id):
        await callback.answer("You are not authorized to view this deal.", show_alert=True)
        return

    theme, emojis, _ = await load_ui_context(session)
    extra_invite = ""
    if deal.status in {DealStatus.WAITING_FOR_BUYER, DealStatus.WAITING_FOR_SELLER}:
        bot_me = await callback.bot.get_me()  # type: ignore[union-attr]
        invite_link = f"https://t.me/{bot_me.username}?start=deal_{deal.deal_code}"
        extra_invite = f"\n\n{emojis.render('plane')} <b>Invite Link:</b>\n<code>{escape_html(invite_link)}</code>"
    text = format_section(
        f"{emojis.render('escrow')} <b>Escrow Deal Details</b>",
        format_deal_card(deal, emojis) + extra_invite,
    )
    kb = deal_detail_keyboard(
        deal, db_user, theme, emojis, is_assigned_admin_or_owner=can_manage_deal(db_user, deal, owner_id)
    )
    await edit_or_send(callback, text, reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("deal:cancel_confirm:"))
async def cb_deal_cancel_confirm(
    callback: CallbackQuery, session: AsyncSession, db_user: User
) -> None:
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal or not is_deal_party(db_user.id, deal):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    theme, emojis, _ = await load_ui_context(session)
    kb = confirm_action_keyboard(
        confirm_cb=f"deal:cancel_exec:{deal.id}",
        cancel_cb=f"deal:view:{deal.id}",
        theme=theme,
        emojis=emojis,
    )
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('warning')} <b>Confirm Cancellation</b>",
            f"Cancel deal <code>{escape_html(deal.deal_code)}</code>?",
        ),
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("deal:cancel_exec:"))
async def cb_deal_cancel_exec(
    callback: CallbackQuery, session: AsyncSession, db_user: User, owner_id: int
) -> None:
    deal_id = int(callback.data.split(":")[2])  # type: ignore[union-attr]
    deal = await DealRepository(session).get_by_id(deal_id)
    if not deal or not is_deal_party(db_user.id, deal):
        await callback.answer("Unauthorized.", show_alert=True)
        return
    try:
        deal = await DealService(session).cancel_deal(
            deal, actor_id=db_user.id, reason=f"Cancelled by user {db_user.id}"
        )
    except DealTransitionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    notifier = NotificationService(callback.bot, session, owner_id)  # type: ignore[arg-type]
    await notifier.notify_deal_event(
        deal, title="Deal Cancelled", subtitle=f"Cancelled by user {db_user.id}."
    )
    theme, emojis, _ = await load_ui_context(session)
    await edit_or_send(
        callback,
        format_section(
            f"{emojis.render('failed')} <b>Deal Cancelled</b>",
            format_deal_card(deal, emojis),
        ),
        reply_markup=deal_detail_keyboard(deal, db_user, theme, emojis),
    )
    await callback.answer("Deal cancelled.")
