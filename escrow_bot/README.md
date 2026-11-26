# Elite Escrow Bot

A modular, asynchronous Telegram Escrow Management Platform built with **Python 3.12+**, **Aiogram 3.x**, **SQLAlchemy 2.x (Async)**, **PostgreSQL**, **Redis**, and **Alembic**.

> **Note:** This platform is a transparent deal-management, approval, moderation, and audit system. It does not custody funds, collect private keys, or perform automated financial transfers.

---

## Key Features

- **Buyer & Seller Deal Creation Wizard**: 7-step guided flow with counterparty resolution (`@username` or numeric ID), duplicate request prevention, and dual-party approval before admin queuing.
- **Admin Group Escrow Request System**: Automatically posts formatted deal requests to a configured Admin Group with `[Accept Deal]`, `[Decline Deal]`, `[View Full Details]`, and `[Report]` buttons.
- **Atomic Deal Assignment**: Database-level atomic `UPDATE ... WHERE assigned_admin_id IS NULL` prevents simultaneous claims; the accepting admin receives a private deal-management panel.
- **Strict Deal State Machine**: 13 validated lifecycle states (`DRAFT` → `REQUESTED` → `WAITING_FOR_BUYER` / `WAITING_FOR_SELLER` → `WAITING_FOR_ADMIN` → `ASSIGNED` → `ACTIVE` → `DELIVERY_PENDING` → `UNDER_REVIEW` → `COMPLETED` / `CANCELLED` / `DISPUTED` / `RESOLVED`).
- **Dispute & Evidence Management**: Either party can open a dispute, attach text/photo/video/document evidence, and receive admin/owner resolution with an immutable audit trail.
- **Advanced Admin Panel**: User management (search, ban/unban, restrict, notes), deal management (filters, search, logs, owner reassignment), analytics & CSV export, and staff role management.
- **Multi-Media Broadcast Manager**: Target All Users, Active Users (30d), Selected IDs, Buyers, Sellers, or Admins with preview, confirmation, rate-limiting, and delivery statistics.
- **Button Theme Studio & Custom Emoji Manager**: Configure native Telegram button styles (`primary`, `success`, `danger`, `None`) via presets (`PRIMARY`, `SUCCESS`, `DANGER`, `NONE`, `MIX`, `PATTERN`) and manage Telegram `custom_emoji_id` slots with Unicode fallbacks.

---

## Local Development Setup

```bash
# 1. Create and activate virtual environment
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

# 2. Install dependencies
pip install -r escrow_bot/requirements.txt

# 3. Configure environment
cp escrow_bot/.env.example .env
# Edit .env and set BOT_TOKEN, OWNER_ID, and DATABASE_URL
# For quick local testing without PostgreSQL:
# DATABASE_URL=sqlite+aiosqlite:///escrow.db
# REDIS_URL=

# 4. Run database migrations
cd escrow_bot && alembic upgrade head && cd ..

# 5. Start the bot
python -m escrow_bot.bot
```

---

## VPS Deployment (Docker Compose)

```bash
# 1. Copy environment file and set BOT_TOKEN & OWNER_ID
cd escrow_bot
cp .env.example .env
nano .env

# 2. Build and start PostgreSQL, Redis, and the Bot
docker compose up -d --build

# 3. Check logs
docker compose logs -f bot
```

### Database Backup (PostgreSQL)

```bash
docker exec escrow_postgres pg_dump -U escrow escrow_bot > backup_$(date +%F).sql
```

---

## Owner Setup Guide

1. Start your bot with `/start` using the Telegram account matching `OWNER_ID`.
2. Add the bot to your private **Admin Group** and grant it permission to send/edit messages.
3. Run `/id` inside the Admin Group to copy its negative Chat ID (e.g., `-1001234567890`), or run `/setgroup` directly inside that group.
4. Open `/admin` in DM:
   - **Bot Configuration**: Set Support Username, Bot Name, Welcome Message, Deal Categories, and Default Currency.
   - **Button Themes**: Choose `MIX`, `PATTERN`, `PRIMARY`, `SUCCESS`, `DANGER`, or `NONE`, or customize individual button purposes.
   - **Custom Emoji Manager**: Paste your Telegram `custom_emoji_id` values for each slot and test rendering.
   - **Admin Staff**: Promote moderators or admins via `/addadmin <user_id>` or the inline staff panel.

---

## Running Tests

```bash
pytest escrow_bot/tests -v
```
