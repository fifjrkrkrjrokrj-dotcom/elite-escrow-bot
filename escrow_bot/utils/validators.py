import re
from decimal import Decimal, InvalidOperation
from typing import Optional, Tuple

USERNAME_RE = re.compile(r"^@?[a-zA-Z0-9_]{5,32}$")
NUMERIC_ID_RE = re.compile(r"^-?\d{5,20}$")
CUSTOM_EMOJI_ID_RE = re.compile(r"^\d{15,22}$")
CURRENCY_RE = re.compile(r"^[A-Z]{2,10}$")


def parse_counterparty_input(raw: str) -> Tuple[Optional[int], Optional[str]]:
    """Parse a user-provided counterparty identifier into (telegram_id, username)."""
    cleaned = raw.strip()
    if NUMERIC_ID_RE.match(cleaned):
        uid = int(cleaned)
        if uid > 0:
            return uid, None
    if USERNAME_RE.match(cleaned):
        return None, cleaned.lstrip("@").lower()
    return None, None


def parse_amount_and_currency(raw: str, default_currency: str = "USD") -> Tuple[Optional[Decimal], Optional[str]]:
    """Parse amount and optional currency (e.g. '250 USD', '100.50 EUR', '500')."""
    parts = raw.strip().split()
    if not parts or len(parts) > 2:
        return None, None
    try:
        amount = Decimal(parts[0].replace(",", ""))
    except InvalidOperation:
        return None, None
    if amount <= 0 or amount > Decimal("1000000000"):
        return None, None
    currency = parts[1].upper() if len(parts) == 2 else default_currency.upper()
    if not CURRENCY_RE.match(currency):
        return None, None
    return amount.quantize(Decimal("0.01")), currency


def validate_custom_emoji_id(raw: str) -> Optional[str]:
    """Validate a Telegram custom emoji ID string."""
    cleaned = raw.strip()
    if CUSTOM_EMOJI_ID_RE.match(cleaned):
        return cleaned
    return None


def validate_text_length(raw: str, min_len: int = 3, max_len: int = 2000) -> Optional[str]:
    """Validate and strip text length."""
    cleaned = raw.strip()
    if min_len <= len(cleaned) <= max_len:
        return cleaned
    return None
