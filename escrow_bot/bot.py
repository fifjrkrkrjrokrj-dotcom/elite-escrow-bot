import asyncio
import logging
from typing import Optional

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.types import BotCommand

from escrow_bot.config import get_settings
from escrow_bot.database.engine import create_db_engine, create_session_factory, init_db
from escrow_bot.database.repositories.config_repo import ConfigRepository
from escrow_bot.handlers import get_main_router
from escrow_bot.middlewares.authentication import AuthAndSessionMiddleware
from escrow_bot.middlewares.throttling import ThrottlingMiddleware
from escrow_bot.services.mongo_sync_service import MongoSyncService, mongo_sync_worker
from escrow_bot.services.scheduler_service import auto_cancel_worker
from escrow_bot.utils.logging import setup_logging

logger = logging.getLogger(__name__)


async def register_commands(bot: Bot) -> None:
    commands = [
        BotCommand(command="start", description="Open Main Dashboard"),
        BotCommand(command="settings", description="Notification & Currency Settings"),
        BotCommand(command="id", description="Show Your Telegram User & Chat ID"),
        BotCommand(command="help", description="Help & Available Commands"),
        BotCommand(command="admin", description="Admin Control Panel (Staff)"),
        BotCommand(command="stats", description="Platform Statistics (Staff)"),
        BotCommand(command="broadcast", description="Broadcast Manager (Admin)"),
    ]
    await bot.set_my_commands(commands)


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    logger.info("Starting Elite Escrow Bot...")

    engine = create_db_engine(settings.database_url, echo=settings.db_echo)
    await init_db(engine)
    session_factory = create_session_factory(engine)

    mongo_sync: Optional[MongoSyncService] = None
    if settings.mongo_uri:
        try:
            mongo_sync = MongoSyncService(settings.mongo_uri, session_factory)
            restored = await mongo_sync.restore_if_empty()
            if restored:
                logger.info("Restored database state from MongoDB Atlas.")
        except Exception as exc:
            logger.warning("MongoDB Atlas restore skipped/failed: %s", exc)

    # Seed initial defaults from environment if not yet set in DB
    async with session_factory() as seed_session:
        cfg_repo = ConfigRepository(seed_session)
        if settings.default_admin_group_id and await cfg_repo.get("admin_group_id") is None:
            await cfg_repo.set("admin_group_id", settings.default_admin_group_id, updated_by=settings.owner_id)
        if await cfg_repo.get("default_currency") is None:
            await cfg_repo.set("default_currency", settings.default_currency, updated_by=settings.owner_id)
        if await cfg_repo.get("escrow_fee_percent") is None:
            await cfg_repo.set("escrow_fee_percent", settings.default_fee_percent, updated_by=settings.owner_id)
        if await cfg_repo.get("auto_cancel_minutes") is None:
            await cfg_repo.set("auto_cancel_minutes", settings.auto_cancel_minutes, updated_by=settings.owner_id)
        await seed_session.commit()

    redis_client: Optional[object] = None
    storage = MemoryStorage()
    if settings.redis_url:
        try:
            from redis.asyncio import Redis

            redis_client = Redis.from_url(settings.redis_url)
            await redis_client.ping()  # type: ignore[attr-defined]
            storage = RedisStorage(redis=redis_client)  # type: ignore[arg-type]
            logger.info("Connected to Redis for FSM storage and throttling.")
        except Exception as exc:
            logger.warning("Redis unavailable (%s); falling back to MemoryStorage.", exc)
            redis_client = None

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=storage)

    auth_mw = AuthAndSessionMiddleware(session_factory=session_factory, owner_id=settings.owner_id)
    throttle_mw = ThrottlingMiddleware(
        rate_seconds=settings.throttle_rate_seconds, redis_client=redis_client
    )

    dp.message.outer_middleware(throttle_mw)
    dp.callback_query.outer_middleware(throttle_mw)
    dp.message.middleware(auth_mw)
    dp.callback_query.middleware(auth_mw)
    dp.chat_join_request.middleware(auth_mw)

    dp.include_router(get_main_router())

    await register_commands(bot)
    scheduler_task = asyncio.create_task(
        auto_cancel_worker(
            bot=bot,
            session_factory=session_factory,
            owner_id=settings.owner_id,
            default_timeout_minutes=settings.auto_cancel_minutes,
        )
    )
    mongo_task: Optional[asyncio.Task] = None
    if mongo_sync is not None:
        mongo_task = asyncio.create_task(mongo_sync_worker(mongo_sync, interval_seconds=30))
    try:
        logger.info("Bot polling started.")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        logger.info("Shutting down Elite Escrow Bot...")
        scheduler_task.cancel()
        if mongo_task is not None:
            mongo_task.cancel()
        for t in (scheduler_task, mongo_task):
            if t is not None:
                try:
                    await t
                except asyncio.CancelledError:
                    pass
        if mongo_sync is not None:
            try:
                await mongo_sync.sync_all()
                logger.info("Final MongoDB Atlas sync completed.")
            except Exception as exc:
                logger.warning("Final MongoDB sync failed: %s", exc)
            mongo_sync.close()
        await bot.session.close()
        if redis_client is not None and hasattr(redis_client, "aclose"):
            await redis_client.aclose()  # type: ignore[attr-defined]
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
