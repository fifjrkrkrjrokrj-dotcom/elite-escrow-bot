from aiogram.fsm.state import State, StatesGroup


class AdminUserSearchStates(StatesGroup):
    entering_query = State()
    entering_note = State()


class AdminDealSearchStates(StatesGroup):
    entering_code = State()
    entering_reassign_admin = State()


class AdminStaffStates(StatesGroup):
    entering_add_admin = State()
    entering_remove_admin = State()


class AdminConfigStates(StatesGroup):
    entering_admin_group_id = State()
    entering_vouch_channel_id = State()
    entering_support_username = State()
    entering_bot_name = State()
    entering_welcome_message = State()
    entering_categories = State()
    entering_currency = State()
    entering_request_template = State()
    entering_emoji_id = State()
    entering_main_group_link = State()
    entering_escrow_group_link = State()
    entering_escrow_room_chat_id = State()
    entering_currency_fee = State()
    entering_fee_percent = State()
    entering_auto_cancel_minutes = State()


class BroadcastStates(StatesGroup):
    choosing_segment = State()
    entering_selected_ids = State()
    entering_content = State()
    confirming = State()
