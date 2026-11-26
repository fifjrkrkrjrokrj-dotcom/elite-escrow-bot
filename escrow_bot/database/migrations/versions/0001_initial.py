"""Initial schema for Elite Escrow Bot.

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    user_role_enum = sa.Enum("user", "moderator", "admin", "owner", name="user_role_enum")
    deal_status_enum = sa.Enum(
        "DRAFT",
        "REQUESTED",
        "WAITING_FOR_BUYER",
        "WAITING_FOR_SELLER",
        "WAITING_FOR_ADMIN",
        "ASSIGNED",
        "ACTIVE",
        "DELIVERY_PENDING",
        "UNDER_REVIEW",
        "COMPLETED",
        "CANCELLED",
        "DISPUTED",
        "RESOLVED",
        name="deal_status_enum",
    )
    dispute_status_enum = sa.Enum(
        "OPEN", "UNDER_REVIEW", "ESCALATED", "RESOLVED", name="dispute_status_enum"
    )

    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("username", sa.String(64), nullable=True),
        sa.Column("full_name", sa.String(256), nullable=False, server_default="User"),
        sa.Column("role", user_role_enum, nullable=False, server_default="user"),
        sa.Column("is_banned", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_restricted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ban_reason", sa.Text(), nullable=True),
        sa.Column("admin_notes", sa.Text(), nullable=True),
        sa.Column("permissions", sa.JSON(), nullable=False),
        sa.Column("reputation_score", sa.Numeric(5, 2), nullable=False, server_default="5.00"),
        sa.Column("referrer_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("referral_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("notify_deals", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notify_disputes", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notify_broadcasts", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("preferred_currency", sa.String(10), nullable=False, server_default="USD"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_username", "users", ["username"])

    op.create_table(
        "deals",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("deal_code", sa.String(32), nullable=False, unique=True),
        sa.Column("initiator_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("initiator_role", sa.String(16), nullable=False),
        sa.Column("buyer_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("buyer_username", sa.String(64), nullable=True),
        sa.Column("seller_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("seller_username", sa.String(64), nullable=True),
        sa.Column("assigned_admin_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("currency", sa.String(10), nullable=False, server_default="USD"),
        sa.Column("deadline", sa.String(128), nullable=False),
        sa.Column("terms", sa.Text(), nullable=True),
        sa.Column("status", deal_status_enum, nullable=False, server_default="DRAFT"),
        sa.Column("buyer_approved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("seller_approved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("buyer_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("seller_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("admin_group_message_id", sa.BigInteger(), nullable=True),
        sa.Column("admin_group_chat_id", sa.BigInteger(), nullable=True),
        sa.Column("escrow_room_chat_id", sa.BigInteger(), nullable=True),
        sa.Column("escrow_invite_link", sa.String(256), nullable=True),
        sa.Column("room_buyer_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("room_seller_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("delivery_note", sa.Text(), nullable=True),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_deals_deal_code", "deals", ["deal_code"])
    op.create_index("ix_deals_buyer_id", "deals", ["buyer_id"])
    op.create_index("ix_deals_seller_id", "deals", ["seller_id"])
    op.create_index("ix_deals_assigned_admin_id", "deals", ["assigned_admin_id"])
    op.create_index("ix_deals_status", "deals", ["status"])

    op.create_table(
        "deal_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("deal_id", sa.Integer(), sa.ForeignKey("deals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.BigInteger(), nullable=True),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("from_status", sa.String(32), nullable=True),
        sa.Column("to_status", sa.String(32), nullable=True),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_deal_logs_deal_id", "deal_logs", ["deal_id"])

    op.create_table(
        "disputes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("deal_id", sa.Integer(), sa.ForeignKey("deals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("opened_by_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence_items", sa.JSON(), nullable=False),
        sa.Column("status", dispute_status_enum, nullable=False, server_default="OPEN"),
        sa.Column("assigned_admin_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_by_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_disputes_deal_id", "disputes", ["deal_id"])

    op.create_table(
        "bot_configs",
        sa.Column("key", sa.String(128), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.BigInteger(), nullable=True),
    )

    op.create_table(
        "broadcasts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("sender_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("target_segment", sa.String(64), nullable=False),
        sa.Column("content_type", sa.String(32), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("media_file_id", sa.String(256), nullable=True),
        sa.Column("total_targets", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sent_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("blocked_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("actor_id", sa.BigInteger(), nullable=True),
        sa.Column("action", sa.String(128), nullable=False),
        sa.Column("target_type", sa.String(64), nullable=True),
        sa.Column("target_id", sa.String(64), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_logs_actor_id", "audit_logs", ["actor_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("broadcasts")
    op.drop_table("bot_configs")
    op.drop_table("disputes")
    op.drop_table("deal_logs")
    op.drop_table("deals")
    op.drop_table("users")
