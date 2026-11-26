from dataclasses import dataclass
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.repositories.config_repo import ConfigRepository

EMOJI_KEYS = [
    "welcome",
    "home",
    "buyer",
    "seller",
    "escrow",
    "success",
    "failed",
    "pending",
    "warning",
    "statistics",
    "admin",
    "support",
    "security",
    "completed",
    "disputed",
    "notifications",
    "lightning",
    "coin",
    "phone",
    "settings",
    "plane",
    "attachment",
    "refresh",
    "heart",
]

DEFAULT_UNICODE_EMOJIS: dict[str, str] = {
    "welcome": "✨",
    "home": "👤",
    "buyer": "👛",
    "seller": "💰",
    "escrow": "🚀",
    "success": "✅",
    "failed": "🚪",
    "pending": "💤",
    "warning": "🔥",
    "statistics": "📈",
    "admin": "🤖",
    "support": "💬",
    "security": "🔒",
    "completed": "🤑",
    "disputed": "❓",
    "notifications": "📣",
    "lightning": "⚡",
    "coin": "🪙",
    "phone": "📱",
    "settings": "⚙️",
    "plane": "✈️",
    "attachment": "📎",
    "refresh": "🔁",
    "heart": "❤️",
}

# User-supplied Telegram custom_emoji_id defaults (editable & clearable via Admin Panel)
DEFAULT_CUSTOM_EMOJI_IDS: dict[str, Optional[str]] = {
    "welcome": "5890925363067886150",
    "home": "5258362837411045098",
    "buyer": "5769126056262898415",
    "seller": "5893473283696759404",
    "escrow": "6041705726206808304",
    "success": "5895514131896733546",
    "failed": "6035130900075777681",
    "pending": "5774138454896022007",
    "warning": "5420315771991497307",
    "statistics": "5938539885907415367",
    "admin": "5258093637450866522",
    "support": "5260535596941582167",
    "security": "6037249452824072506",
    "completed": "6152069549442208798",
    "disputed": "6030848053177486888",
    "notifications": "6039422865189638057",
    "lightning": "5323761960829862762",
    "coin": "6039802097916974085",
    "phone": "5895266423952904371",
    "settings": "5904258298764334001",
    "plane": "6028346797368283073",
    "attachment": "6039451237743595514",
    "refresh": "6030657343744644592",
    "heart": "5258179403652801593",
}


@dataclass
class EmojiMap:
    """Resolved emoji map supporting custom Telegram emoji IDs with Unicode fallbacks."""

    custom_ids: dict[str, Optional[str]]

    def render(self, key: str) -> str:
        fallback = DEFAULT_UNICODE_EMOJIS.get(key, "➤")
        custom_id = self.custom_ids.get(key)
        if custom_id:
            return f'<tg-emoji emoji-id="{custom_id}">{fallback}</tg-emoji>'
        return fallback

    def button_icon(self, key: str) -> Optional[str]:
        """Return custom emoji ID for InlineKeyboardButton.icon_custom_emoji_id if configured."""
        return self.custom_ids.get(key) or None


class EmojiService:
    """Centralized custom emoji configuration manager backed by BotConfig."""

    CONFIG_KEY = "custom_emojis"

    def __init__(self, session: AsyncSession) -> None:
        self.configs = ConfigRepository(session)

    async def get_custom_ids(self) -> dict[str, Optional[str]]:
        stored = await self.configs.get(self.CONFIG_KEY)
        if stored is None:
            return {key: DEFAULT_CUSTOM_EMOJI_IDS.get(key) for key in EMOJI_KEYS}
        return {key: stored.get(key) for key in EMOJI_KEYS}

    async def get_map(self) -> EmojiMap:
        return EmojiMap(custom_ids=await self.get_custom_ids())

    async def set_emoji_id(self, key: str, custom_emoji_id: Optional[str], actor_id: int) -> None:
        if key not in EMOJI_KEYS:
            raise ValueError(f"Unknown emoji key: {key}")
        current = await self.get_custom_ids()
        current[key] = custom_emoji_id
        await self.configs.set(self.CONFIG_KEY, current, updated_by=actor_id)

    async def reset_all(self, actor_id: int) -> None:
        await self.configs.set(self.CONFIG_KEY, {}, updated_by=actor_id)
