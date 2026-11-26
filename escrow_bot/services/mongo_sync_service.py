import asyncio
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from escrow_bot.database.models import (
    AuditLog,
    BotConfig,
    Broadcast,
    Deal,
    DealLog,
    DealStatus,
    Dispute,
    DisputeStatus,
    User,
    UserRole,
)

logger = logging.getLogger(__name__)


def _dt_to_iso(val: Optional[datetime]) -> Optional[str]:
    return val.isoformat() if val else None


def _iso_to_dt(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    dt = datetime.fromisoformat(val)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class MongoSyncService:
    """Backs up SQLAlchemy state to MongoDB Atlas and restores on fresh container startup."""

    def __init__(
        self,
        mongo_uri: str,
        session_factory: async_sessionmaker[AsyncSession],
        db_name: str = "elite_escrow_bot",
        client: Optional[Any] = None,
    ) -> None:
        self.mongo_uri = mongo_uri
        self.session_factory = session_factory
        self.db_name = db_name
        self._client = client

    def _get_db(self) -> Any:
        if self._client is None:
            from pymongo import MongoClient

            self._client = MongoClient(self.mongo_uri, serverSelectionTimeoutMS=10000)
        return self._client[self.db_name]

    def close(self) -> None:
        if self._client is not None and hasattr(self._client, "close"):
            self._client.close()

    async def restore_if_empty(self) -> bool:
        """Restore all collections from MongoDB into SQLAlchemy if local DB is empty."""
        async with self.session_factory() as session:
            user_count = int((await session.execute(select(func.count(User.id)))).scalar_one())
            cfg_count = int((await session.execute(select(func.count(BotConfig.key)))).scalar_one())
            if user_count > 0 or cfg_count > 0:
                return False

            db = await asyncio.to_thread(self._get_db)

            def _fetch_all() -> dict[str, list[dict[str, Any]]]:
                return {
                    "bot_configs": list(db["bot_configs"].find({}, {"_id": 0})),
                    "users": list(db["users"].find({}, {"_id": 0})),
                    "deals": list(db["deals"].find({}, {"_id": 0})),
                    "deal_logs": list(db["deal_logs"].find({}, {"_id": 0})),
                    "disputes": list(db["disputes"].find({}, {"_id": 0})),
                    "broadcasts": list(db["broadcasts"].find({}, {"_id": 0})),
                    "audit_logs": list(db["audit_logs"].find({}, {"_id": 0})),
                }

            snapshot = await asyncio.to_thread(_fetch_all)
            if not any(snapshot.values()):
                return False

            for row in snapshot["bot_configs"]:
                session.add(
                    BotConfig(
                        key=row["key"],
                        value=row["value"],
                        updated_at=_iso_to_dt(row.get("updated_at")) or datetime.now(timezone.utc),
                        updated_by=row.get("updated_by"),
                    )
                )

            for row in snapshot["users"]:
                session.add(
                    User(
                        id=int(row["id"]),
                        username=row.get("username"),
                        full_name=row.get("full_name", "User"),
                        role=UserRole(row.get("role", "user")),
                        is_banned=bool(row.get("is_banned", False)),
                        is_restricted=bool(row.get("is_restricted", False)),
                        ban_reason=row.get("ban_reason"),
                        admin_notes=row.get("admin_notes"),
                        permissions=row.get("permissions") or {},
                        reputation_score=Decimal(str(row.get("reputation_score", "5.00"))),
                        referrer_id=row.get("referrer_id"),
                        referral_count=int(row.get("referral_count", 0)),
                        notify_deals=bool(row.get("notify_deals", True)),
                        notify_disputes=bool(row.get("notify_disputes", True)),
                        notify_broadcasts=bool(row.get("notify_broadcasts", True)),
                        preferred_currency=row.get("preferred_currency", "INR"),
                        created_at=_iso_to_dt(row.get("created_at")) or datetime.now(timezone.utc),
                        last_active_at=_iso_to_dt(row.get("last_active_at")) or datetime.now(timezone.utc),
                    )
                )
            await session.flush()

            for row in snapshot["deals"]:
                session.add(
                    Deal(
                        id=int(row["id"]),
                        deal_code=row["deal_code"],
                        initiator_id=int(row["initiator_id"]),
                        initiator_role=row["initiator_role"],
                        buyer_id=row.get("buyer_id"),
                        buyer_username=row.get("buyer_username"),
                        seller_id=row.get("seller_id"),
                        seller_username=row.get("seller_username"),
                        assigned_admin_id=row.get("assigned_admin_id"),
                        category=row["category"],
                        description=row["description"],
                        amount=Decimal(str(row["amount"])),
                        currency=row.get("currency", "INR"),
                        deadline=row["deadline"],
                        terms=row.get("terms"),
                        status=DealStatus(row.get("status", "DRAFT")),
                        buyer_approved=bool(row.get("buyer_approved", False)),
                        seller_approved=bool(row.get("seller_approved", False)),
                        buyer_approved_at=_iso_to_dt(row.get("buyer_approved_at")),
                        seller_approved_at=_iso_to_dt(row.get("seller_approved_at")),
                        assigned_at=_iso_to_dt(row.get("assigned_at")),
                        completed_at=_iso_to_dt(row.get("completed_at")),
                        admin_group_message_id=row.get("admin_group_message_id"),
                        admin_group_chat_id=row.get("admin_group_chat_id"),
                        escrow_room_chat_id=row.get("escrow_room_chat_id"),
                        escrow_invite_link=row.get("escrow_invite_link"),
                        room_buyer_confirmed=bool(row.get("room_buyer_confirmed", False)),
                        room_seller_confirmed=bool(row.get("room_seller_confirmed", False)),
                        delivery_note=row.get("delivery_note"),
                        cancellation_reason=row.get("cancellation_reason"),
                        version=int(row.get("version", 1)),
                        created_at=_iso_to_dt(row.get("created_at")) or datetime.now(timezone.utc),
                        updated_at=_iso_to_dt(row.get("updated_at")) or datetime.now(timezone.utc),
                    )
                )
            await session.flush()

            for row in snapshot["deal_logs"]:
                session.add(
                    DealLog(
                        id=int(row["id"]),
                        deal_id=int(row["deal_id"]),
                        actor_id=row.get("actor_id"),
                        action=row["action"],
                        from_status=row.get("from_status"),
                        to_status=row.get("to_status"),
                        details=row.get("details"),
                        created_at=_iso_to_dt(row.get("created_at")) or datetime.now(timezone.utc),
                    )
                )

            for row in snapshot["disputes"]:
                session.add(
                    Dispute(
                        id=int(row["id"]),
                        deal_id=int(row["deal_id"]),
                        opened_by_id=int(row["opened_by_id"]),
                        reason=row["reason"],
                        evidence_items=row.get("evidence_items") or [],
                        status=DisputeStatus(row.get("status", "OPEN")),
                        assigned_admin_id=row.get("assigned_admin_id"),
                        resolution_note=row.get("resolution_note"),
                        resolved_by_id=row.get("resolved_by_id"),
                        created_at=_iso_to_dt(row.get("created_at")) or datetime.now(timezone.utc),
                        resolved_at=_iso_to_dt(row.get("resolved_at")),
                    )
                )

            for row in snapshot["broadcasts"]:
                session.add(
                    Broadcast(
                        id=int(row["id"]),
                        sender_id=int(row["sender_id"]),
                        target_segment=row["target_segment"],
                        content_type=row["content_type"],
                        text=row.get("text"),
                        media_file_id=row.get("media_file_id"),
                        total_targets=int(row.get("total_targets", 0)),
                        sent_count=int(row.get("sent_count", 0)),
                        failed_count=int(row.get("failed_count", 0)),
                        blocked_count=int(row.get("blocked_count", 0)),
                        status=row.get("status", "pending"),
                        created_at=_iso_to_dt(row.get("created_at")) or datetime.now(timezone.utc),
                        completed_at=_iso_to_dt(row.get("completed_at")),
                    )
                )

            for row in snapshot["audit_logs"]:
                session.add(
                    AuditLog(
                        id=int(row["id"]),
                        actor_id=row.get("actor_id"),
                        action=row["action"],
                        target_type=row.get("target_type"),
                        target_id=row.get("target_id"),
                        metadata_json=row.get("metadata_json"),
                        created_at=_iso_to_dt(row.get("created_at")) or datetime.now(timezone.utc),
                    )
                )

            await session.commit()
            logger.info(
                "Restored %d users, %d deals, %d configs from MongoDB.",
                len(snapshot["users"]),
                len(snapshot["deals"]),
                len(snapshot["bot_configs"]),
            )
            return True

    async def sync_all(self) -> dict[str, int]:
        """Upsert all local tables into MongoDB Atlas."""
        async with self.session_factory() as session:
            configs = (await session.execute(select(BotConfig))).scalars().all()
            users = (await session.execute(select(User))).scalars().all()
            deals = (await session.execute(select(Deal))).scalars().all()
            deal_logs = (await session.execute(select(DealLog))).scalars().all()
            disputes = (await session.execute(select(Dispute))).scalars().all()
            broadcasts = (await session.execute(select(Broadcast))).scalars().all()
            audit_logs = (await session.execute(select(AuditLog))).scalars().all()

        payload = {
            "bot_configs": [
                {
                    "key": c.key,
                    "value": c.value,
                    "updated_at": _dt_to_iso(c.updated_at),
                    "updated_by": c.updated_by,
                }
                for c in configs
            ],
            "users": [
                {
                    "id": u.id,
                    "username": u.username,
                    "full_name": u.full_name,
                    "role": u.role.value,
                    "is_banned": u.is_banned,
                    "is_restricted": u.is_restricted,
                    "ban_reason": u.ban_reason,
                    "admin_notes": u.admin_notes,
                    "permissions": u.permissions,
                    "reputation_score": str(u.reputation_score),
                    "referrer_id": u.referrer_id,
                    "referral_count": u.referral_count,
                    "notify_deals": u.notify_deals,
                    "notify_disputes": u.notify_disputes,
                    "notify_broadcasts": u.notify_broadcasts,
                    "preferred_currency": u.preferred_currency,
                    "created_at": _dt_to_iso(u.created_at),
                    "last_active_at": _dt_to_iso(u.last_active_at),
                }
                for u in users
            ],
            "deals": [
                {
                    "id": d.id,
                    "deal_code": d.deal_code,
                    "initiator_id": d.initiator_id,
                    "initiator_role": d.initiator_role,
                    "buyer_id": d.buyer_id,
                    "buyer_username": d.buyer_username,
                    "seller_id": d.seller_id,
                    "seller_username": d.seller_username,
                    "assigned_admin_id": d.assigned_admin_id,
                    "category": d.category,
                    "description": d.description,
                    "amount": str(d.amount),
                    "currency": d.currency,
                    "deadline": d.deadline,
                    "terms": d.terms,
                    "status": d.status.value,
                    "buyer_approved": d.buyer_approved,
                    "seller_approved": d.seller_approved,
                    "buyer_approved_at": _dt_to_iso(d.buyer_approved_at),
                    "seller_approved_at": _dt_to_iso(d.seller_approved_at),
                    "assigned_at": _dt_to_iso(d.assigned_at),
                    "completed_at": _dt_to_iso(d.completed_at),
                    "admin_group_message_id": d.admin_group_message_id,
                    "admin_group_chat_id": d.admin_group_chat_id,
                    "escrow_room_chat_id": d.escrow_room_chat_id,
                    "escrow_invite_link": d.escrow_invite_link,
                    "room_buyer_confirmed": d.room_buyer_confirmed,
                    "room_seller_confirmed": d.room_seller_confirmed,
                    "delivery_note": d.delivery_note,
                    "cancellation_reason": d.cancellation_reason,
                    "version": d.version,
                    "created_at": _dt_to_iso(d.created_at),
                    "updated_at": _dt_to_iso(d.updated_at),
                }
                for d in deals
            ],
            "deal_logs": [
                {
                    "id": l.id,
                    "deal_id": l.deal_id,
                    "actor_id": l.actor_id,
                    "action": l.action,
                    "from_status": l.from_status,
                    "to_status": l.to_status,
                    "details": l.details,
                    "created_at": _dt_to_iso(l.created_at),
                }
                for l in deal_logs
            ],
            "disputes": [
                {
                    "id": dp.id,
                    "deal_id": dp.deal_id,
                    "opened_by_id": dp.opened_by_id,
                    "reason": dp.reason,
                    "evidence_items": dp.evidence_items,
                    "status": dp.status.value,
                    "assigned_admin_id": dp.assigned_admin_id,
                    "resolution_note": dp.resolution_note,
                    "resolved_by_id": dp.resolved_by_id,
                    "created_at": _dt_to_iso(dp.created_at),
                    "resolved_at": _dt_to_iso(dp.resolved_at),
                }
                for dp in disputes
            ],
            "broadcasts": [
                {
                    "id": b.id,
                    "sender_id": b.sender_id,
                    "target_segment": b.target_segment,
                    "content_type": b.content_type,
                    "text": b.text,
                    "media_file_id": b.media_file_id,
                    "total_targets": b.total_targets,
                    "sent_count": b.sent_count,
                    "failed_count": b.failed_count,
                    "blocked_count": b.blocked_count,
                    "status": b.status,
                    "created_at": _dt_to_iso(b.created_at),
                    "completed_at": _dt_to_iso(b.completed_at),
                }
                for b in broadcasts
            ],
            "audit_logs": [
                {
                    "id": a.id,
                    "actor_id": a.actor_id,
                    "action": a.action,
                    "target_type": a.target_type,
                    "target_id": a.target_id,
                    "metadata_json": a.metadata_json,
                    "created_at": _dt_to_iso(a.created_at),
                }
                for a in audit_logs
            ],
        }

        def _push() -> None:
            db = self._get_db()
            for col_name, docs in payload.items():
                key_field = "key" if col_name == "bot_configs" else "id"
                col = db[col_name]
                for doc in docs:
                    col.replace_one({key_field: doc[key_field]}, doc, upsert=True)

        await asyncio.to_thread(_push)
        return {k: len(v) for k, v in payload.items()}


async def mongo_sync_worker(
    mongo_service: MongoSyncService, interval_seconds: int = 30
) -> None:
    """Periodically sync local database state to MongoDB Atlas."""
    logger.info("MongoDB Atlas auto-sync worker started (interval=%ss).", interval_seconds)
    while True:
        try:
            await asyncio.sleep(interval_seconds)
            await mongo_service.sync_all()
        except asyncio.CancelledError:
            logger.info("MongoDB sync worker stopped.")
            raise
        except Exception as exc:
            logger.warning("MongoDB sync error: %s", exc)
