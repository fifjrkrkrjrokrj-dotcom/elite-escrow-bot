import time
from typing import Any, Awaitable, Callable, Dict, Optional

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject


class ThrottlingMiddleware(BaseMiddleware):
    """Anti-spam rate limiter and duplicate callback guard using Redis or in-memory fallback."""

    def __init__(self, rate_seconds: float = 0.6, redis_client: Optional[Any] = None) -> None:
        self.rate_seconds = rate_seconds
        self.redis = redis_client
        self._last_seen: dict[int, float] = {}
        self._recent_callbacks: dict[tuple[int, str], float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        if tg_user is None:
            return await handler(event, data)

        uid = tg_user.id
        now = time.monotonic()

        if isinstance(event, CallbackQuery) and event.data:
            cb_key = (uid, event.data)
            last_cb = self._recent_callbacks.get(cb_key)
            if last_cb is not None and (now - last_cb) < 0.8:
                await event.answer("Processing...", show_alert=False)
                return None
            self._recent_callbacks[cb_key] = now
            if len(self._recent_callbacks) > 5000:
                cutoff = now - 5.0
                self._recent_callbacks = {
                    k: v for k, v in self._recent_callbacks.items() if v > cutoff
                }
            return await handler(event, data)

        if isinstance(event, Message):
            if self.redis is not None:
                rkey = f"throttle:{uid}"
                allowed = await self.redis.set(rkey, "1", px=int(self.rate_seconds * 1000), nx=True)
                if not allowed:
                    return None
            else:
                last = self._last_seen.get(uid)
                if last is not None and (now - last) < self.rate_seconds:
                    return None
                self._last_seen[uid] = now

        return await handler(event, data)
