import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from aiogram import Bot
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from escrow_bot.database.models import Deal, DealStatus
from escrow_bot.database.repositories.config_repo import ConfigRepository
from escrow_bot.services.deal_service import DealService
from escrow_bot.services.notification_service import NotificationService

logger = logging.getLogger(__name__)

AUTO_CANCEL_TARGET_STATUSES = [
    DealStatus.WAITING_FOR_BUYER,
    DealStatus.WAITING_FOR_SELLER,
    DealStatus.WAITING_FOR_ADMIN,
]


async def cancel_stale_deals(
    session: AsyncSession,
    bot: Optional[Bot],
    owner_id: int,
    default_timeout_minutes: int = 60,
) -> list[Deal]:
    """Cancel deals with no response after the configured timeout (default 1 hour)."""
    cfg = ConfigRepository(session)
    timeout_mins = int(await cfg.get("auto_cancel_minutes") or default_timeout_minutes)
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=timeout_mins)

    stmt = select(Deal).where(
        Deal.status.in_(AUTO_CANCEL_TARGET_STATUSES),
        Deal.updated_at <= cutoff,
    )
    stale_deals = list((await session.execute(stmt)).scalars().all())
    if not stale_deals:
        return []

    deal_svc = DealService(session)
    cancelled: list[Deal] = []
    for deal in stale_deals:
        try:
            await deal_svc.cancel_deal(
                deal,
                actor_id=owner_id,
                reason=f"Auto-cancelled after {timeout_mins} minutes of inactivity",
            )
            cancelled.append(deal)
            if bot is not None:
                notifier = NotificationService(bot, session, owner_id)
                await notifier.notify_deal_event(
                    deal,
                    title="Deal Auto-Cancelled (Timeout)",
                    subtitle=f"No response within {timeout_mins} minutes. Deal was automatically cancelled.",
                )
                await notifier.send_admin_log(
                    f"⏰ <b>AUTO-CANCELLED</b> | <code>{deal.deal_code}</code>\n"
                    f"Reason: No response for {timeout_mins} min."
                )
        except Exception as exc:
            logger.warning("Failed to auto-cancel deal %s: %s", deal.deal_code, exc)

    await session.flush()
    return cancelled


async def auto_cancel_worker(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    owner_id: int,
    default_timeout_minutes: int = 60,
    poll_interval_seconds: int = 60,
) -> None:
    """Periodic background task checking for unresponsive deals."""
    logger.info("Auto-cancel background worker started (timeout=%sm).", default_timeout_minutes)
    while True:
        try:
            async with session_factory() as session:
                cancelled = await cancel_stale_deals(
                    session=session,
                    bot=bot,
                    owner_id=owner_id,
                    default_timeout_minutes=default_timeout_minutes,
                )
                await session.commit()
                if cancelled:
                    logger.info("Auto-cancelled %d stale deal(s).", len(cancelled))
        except asyncio.CancelledError:
            logger.info("Auto-cancel background worker stopped.")
            raise
        except Exception as exc:
            logger.exception("Error in auto-cancel worker: %s", exc)
        await asyncio.sleep(poll_interval_seconds)
