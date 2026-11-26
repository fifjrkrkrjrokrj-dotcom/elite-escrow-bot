from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage

from escrow_bot.database.models import UserRole
from escrow_bot.database.repositories.broadcast_repo import BroadcastRepository
from escrow_bot.database.repositories.user_repo import UserRepository
from escrow_bot.services.broadcast_service import BroadcastService


@pytest.mark.asyncio
async def test_broadcast_targeting_and_stats(session):
    users = UserRepository(session)
    u1, _ = await users.upsert_user(5001, "u1", "User 1")
    u2, _ = await users.upsert_user(5002, "u2", "User 2")
    u3, _ = await users.upsert_user(5003, "u3", "User 3", default_role=UserRole.ADMIN)

    mock_bot = MagicMock()

    async def fake_send_message(chat_id, text, parse_mode=None):
        if chat_id == 5002:
            raise TelegramForbiddenError(
                method=SendMessage(chat_id=chat_id, text=text),
                message="Forbidden: bot was blocked by the user",
            )
        return MagicMock(message_id=1)

    mock_bot.send_message = AsyncMock(side_effect=fake_send_message)

    svc = BroadcastService(mock_bot, session, batch_delay=0.0)
    record = await svc.send_broadcast(
        sender_id=u3.id,
        segment="all",
        content_type="text",
        text="Platform announcement!",
    )

    assert record.total_targets == 3
    assert record.sent_count == 2
    assert record.blocked_count == 1
    assert record.failed_count == 0
    assert record.status == "completed"

    history = await BroadcastRepository(session).list_recent()
    assert len(history) == 1
    assert history[0].id == record.id
