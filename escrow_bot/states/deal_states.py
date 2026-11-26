from aiogram.fsm.state import State, StatesGroup


class DealCreateStates(StatesGroup):
    choosing_role = State()
    entering_counterparty = State()
    entering_description = State()
    choosing_category = State()
    choosing_currency = State()
    entering_amount = State()
    entering_deadline = State()
    entering_terms = State()
    reviewing = State()


class DealDeliveryStates(StatesGroup):
    entering_note = State()


class DisputeStates(StatesGroup):
    entering_reason = State()
    adding_evidence = State()
    resolving_note = State()
