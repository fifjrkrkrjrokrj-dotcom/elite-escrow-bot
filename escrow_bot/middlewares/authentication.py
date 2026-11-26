from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from escrow_bot.database.models import UserRole
from escrow_bot.database.repositories.config_repo import ConfigRepository
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.database.repositories.user_repo import UserRepository
from escrow_bot.utils.permissions import is_staff


class AuthAndSessionMiddleware(BaseMiddleware):
    """Provides an async DB session, upserts the Telegram user, and enforces ban/maintenance checks."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], owner_id: int) -> None:
        self.session_factory = session_factory
        self.owner_id = owner_id

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        async with self.session_factory() as session:
            data["session"] = session
            data["owner_id"] = self.owner_id

            if tg_user is not None:
                user_repo = UserRepository(session)
                deal_repo = DealRepository(session)
                config_repo = ConfigRepository(session)

                default_role = UserRole.OWNER if tg_user.id == self.owner_id else UserRole.USER
                referrer_id = None
                if isinstance(event, Message) and event.text and event.text.startswith("/start "):
                    arg = event.text.split(maxsplit=1)[1].strip()
                    if arg.startswith("ref_") and arg[4:].isdigit():
                        referrer_id = int(arg[4:])

                db_user, _ = await user_repo.upsert_user(
                    user_id=tg_user.id,
                    username=tg_user.username,
                    full_name=tg_user.full_name,
                    default_role=default_role,
                    referrer_id=referrer_id,
                )
                await deal_repo.link_pending_username_deals(tg_user.id, tg_user.username)
                data["db_user"] = db_user

                if db_user.is_banned:
                    if isinstance(event, CallbackQuery):
                        await event.answer("Your account is banned.", show_alert=True)
                    elif isinstance(event, Message):
                        await event.answer("🚫 Your account has been banned from using this bot.")
                    await session.commit()
                    return None

                maintenance = await config_repo.get("maintenance_mode", False)
                if maintenance and not is_staff(db_user, owner_id=self.owner_id):
                    msg_text = (
                        "🛠️ <b>Maintenance Mode</b>\n"
                        "The platform is currently undergoing scheduled maintenance. Please try again shortly."
                    )
                    if isinstance(event, CallbackQuery):
                        await event.answer("Platform is in maintenance mode.", show_alert=True)
                    elif isinstance(event, Message):
                        await event.answer(msg_text, parse_mode="HTML")
                    await session.commit()
                    return None

            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise
