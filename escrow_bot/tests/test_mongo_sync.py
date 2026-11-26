from decimal import Decimal
import pytest

from escrow_bot.database.engine import create_db_engine, create_session_factory, init_db
from escrow_bot.database.models import UserRole
from escrow_bot.database.repositories.config_repo import ConfigRepository
from escrow_bot.database.repositories.deal_repo import DealRepository
from escrow_bot.database.repositories.user_repo import UserRepository
from escrow_bot.services.deal_service import DealService
from escrow_bot.services.mongo_sync_service import MongoSyncService


class _FakeCollection:
    def __init__(self) -> None:
        self.docs: dict[str, dict] = {}

    def replace_one(self, flt: dict, doc: dict, upsert: bool = False) -> None:
        key = str(next(iter(flt.values())))
        self.docs[key] = dict(doc)

    def find(self, flt: dict, proj: dict | None = None):
        return [dict(v) for v in self.docs.values()]


class _FakeMongoDB:
    def __init__(self) -> None:
        self.cols: dict[str, _FakeCollection] = {}

    def __getitem__(self, name: str) -> _FakeCollection:
        return self.cols.setdefault(name, _FakeCollection())


class _FakeMongoClient:
    def __init__(self) -> None:
        self.dbs: dict[str, _FakeMongoDB] = {}

    def __getitem__(self, name: str) -> _FakeMongoDB:
        return self.dbs.setdefault(name, _FakeMongoDB())

    def close(self) -> None:
        pass


@pytest.mark.asyncio
async def test_mongo_sync_and_restore_roundtrip():
    src_engine = create_db_engine("sqlite+aiosqlite:///:memory:")
    await init_db(src_engine)
    src_factory = create_session_factory(src_engine)

    async with src_factory() as s:
        users = UserRepository(s)
        buyer, _ = await users.upsert_user(101, "b_user", "Buyer", default_role=UserRole.USER)
        seller, _ = await users.upsert_user(102, "s_user", "Seller", default_role=UserRole.USER)
        await ConfigRepository(s).set("vouch_channel_id", -100999888777, updated_by=101)
        await DealService(s).create_deal_request(
            initiator=buyer,
            initiator_role="buyer",
            counterparty_id=seller.id,
            counterparty_username=seller.username,
            category="Other",
            description="Mongo persistence test",
            amount=Decimal("500.00"),
            currency="INR",
            deadline="24h",
        )
        await s.commit()

    fake_client = _FakeMongoClient()
    sync_src = MongoSyncService("mongodb://fake", src_factory, client=fake_client)
    counts = await sync_src.sync_all()
    assert counts["users"] == 2
    assert counts["deals"] == 1
    assert counts["bot_configs"] == 1

    # Fresh empty DB simulating Railway redeploy/rehost
    dst_engine = create_db_engine("sqlite+aiosqlite:///:memory:")
    await init_db(dst_engine)
    dst_factory = create_session_factory(dst_engine)

    sync_dst = MongoSyncService("mongodb://fake", dst_factory, client=fake_client)
    restored = await sync_dst.restore_if_empty()
    assert restored is True

    async with dst_factory() as s2:
        assert await UserRepository(s2).count_all() == 2
        assert await DealRepository(s2).count_deals() == 1
        assert await ConfigRepository(s2).get("vouch_channel_id") == -100999888777

    await src_engine.dispose()
    await dst_engine.dispose()
