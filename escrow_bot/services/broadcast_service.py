import asyncio
import logging
from typing import Optional

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import Broadcast, User
from escrow_bot.database.repositories.audit_repo import AuditRepository
from escrow_bot.database.repositories.broadcast_repo import BroadcastRepository
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.database.repositories.user_repo import UserRepository

logger = logging.getLogger(__name__)


class BroadcastService:
    """Rate-limited multi-media broadcast manager with delivery statistics."""

    def __init__(self, bot: Optional[Bot], session: AsyncSession, batch_delay: float = 0.05) -> None:
        self.bot = bot
        self.session = session
        self.batch_delay = batch_delay
        self.users = UserRepository(session)
        self.deals = DealRepository(session)
        self.broadcasts = BroadcastRepository(session)
        self.audits = AuditRepository(session)

    async def resolve_targets(
        self, segment: str, selected_ids: Optional[list[int]] = None
    ) -> list[User]:
        if segment in {"buyers", "sellers"}:
            all_users = await self.users.get_broadcast_targets("all")
            deals = await self.deals.list_deals(limit=10000)
            role_ids = {
                d.buyer_id if segment == "buyers" else d.seller_id
                for d in deals
                if (d.buyer_id if segment == "buyers" else d.seller_id) is not None
            }
            return [u for u in all_users if u.id in role_ids]
        return list(await self.users.get_broadcast_targets(segment, selected_ids=selected_ids))

    async def send_broadcast(
        self,
        sender_id: int,
        segment: str,
        content_type: str,
        text: Optional[str] = None,
        media_file_id: Optional[str] = None,
        selected_ids: Optional[list[int]] = None,
    ) -> Broadcast:
        if self.bot is None:
            raise RuntimeError("Bot instance is required to send broadcasts.")

        targets = await self.resolve_targets(segment, selected_ids=selected_ids)
        record = Broadcast(
            sender_id=sender_id,
            target_segment=segment,
            content_type=content_type,
            text=text,
            media_file_id=media_file_id,
            total_targets=len(targets),
            status="sending",
        )
        await self.broadcasts.create(record)
        await self.session.flush()

        sent = 0
        failed = 0
        blocked = 0

        for user in targets:
            try:
                await self._deliver_one(
                    chat_id=user.id,
                    content_type=content_type,
                    text=text,
                    media_file_id=media_file_id,
                )
                sent += 1
            except TelegramRetryAfter as retry:
                await asyncio.sleep(retry.retry_after + 0.5)
                try:
                    await self._deliver_one(
                        chat_id=user.id,
                        content_type=content_type,
                        text=text,
                        media_file_id=media_file_id,
                    )
                    sent += 1
                except Exception:
                    failed += 1
            except TelegramForbiddenError:
                blocked += 1
            except TelegramBadRequest as exc:
                logger.warning("Broadcast bad request for %s: %s", user.id, exc)
                failed += 1
            except Exception as exc:
                logger.warning("Broadcast error for %s: %s", user.id, exc)
                failed += 1

            if self.batch_delay > 0:
                await asyncio.sleep(self.batch_delay)

        await self.broadcasts.mark_completed(
            broadcast_id=record.id,
            sent_count=sent,
            failed_count=failed,
            blocked_count=blocked,
        )
        await self.audits.log(
            actor_id=sender_id,
            action="broadcast_sent",
            target_type="broadcast",
            target_id=str(record.id),
            metadata={
                "segment": segment,
                "total": len(targets),
                "sent": sent,
                "failed": failed,
                "blocked": blocked,
            },
        )
        await self.session.flush()
        return record

    async def _deliver_one(
        self,
        chat_id: int,
        content_type: str,
        text: Optional[str],
        media_file_id: Optional[str],
    ) -> None:
        assert self.bot is not None
        if content_type == "photo" and media_file_id:
            await self.bot.send_photo(chat_id=chat_id, photo=media_file_id, caption=text, parse_mode="HTML")
        elif content_type == "video" and media_file_id:
            await self.bot.send_video(chat_id=chat_id, video=media_file_id, caption=text, parse_mode="HTML")
        elif content_type == "document" and media_file_id:
            await self.bot.send_document(chat_id=chat_id, document=media_file_id, caption=text, parse_mode="HTML")
        elif content_type == "animation" and media_file_id:
            await self.bot.send_animation(chat_id=chat_id, animation=media_file_id, caption=text, parse_mode="HTML")
        else:
            await self.bot.send_message(chat_id=chat_id, text=text or "", parse_mode="HTML")
