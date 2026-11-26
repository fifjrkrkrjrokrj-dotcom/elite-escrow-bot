from datetime import datetime, timezone
from typing import Optional, Sequence

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.models import User, UserRole


class UserRepository:
    """Data access layer for User entities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, user_id: int) -> Optional[User]:
        return await self.session.get(User, user_id)

    async def get_by_username(self, username: str) -> Optional[User]:
        clean = username.lstrip("@").lower()
        stmt = select(User).where(func.lower(User.username) == clean)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert_user(
        self,
        user_id: int,
        username: Optional[str],
        full_name: str,
        default_role: UserRole = UserRole.USER,
        referrer_id: Optional[int] = None,
    ) -> tuple[User, bool]:
        user = await self.get_by_id(user_id)
        now = datetime.now(timezone.utc)
        clean_username = username.lstrip("@").lower() if username else None
        if user:
            user.username = clean_username
            user.full_name = full_name or user.full_name
            user.last_active_at = now
            if default_role == UserRole.OWNER and user.role != UserRole.OWNER:
                user.role = UserRole.OWNER
            await self.session.flush()
            return user, False

        user = User(
            id=user_id,
            username=clean_username,
            full_name=full_name or "User",
            role=default_role,
            referrer_id=referrer_id,
            created_at=now,
            last_active_at=now,
        )
        self.session.add(user)
        if referrer_id and referrer_id != user_id:
            await self.session.execute(
                update(User)
                .where(User.id == referrer_id)
                .values(referral_count=User.referral_count + 1)
            )
        await self.session.flush()
        return user, True

    async def search(self, query: str, limit: int = 20) -> Sequence[User]:
        clean = query.strip().lstrip("@").lower()
        conditions = [
            func.lower(User.username).contains(clean),
            func.lower(User.full_name).contains(clean),
        ]
        if clean.isdigit():
            conditions.append(User.id == int(clean))
        stmt = select(User).where(or_(*conditions)).order_by(User.created_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def list_users(self, offset: int = 0, limit: int = 10) -> Sequence[User]:
        stmt = select(User).order_by(User.created_at.desc()).offset(offset).limit(limit)
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def list_staff(self) -> Sequence[User]:
        stmt = (
            select(User)
            .where(User.role.in_([UserRole.MODERATOR, UserRole.ADMIN, UserRole.OWNER]))
            .order_by(User.role.desc(), User.created_at.asc())
        )
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def count_all(self) -> int:
        stmt = select(func.count(User.id))
        result = await self.session.execute(stmt)
        return int(result.scalar_one())

    async def get_broadcast_targets(
        self, segment: str, selected_ids: Optional[list[int]] = None
    ) -> Sequence[User]:
        stmt = select(User).where(User.is_banned.is_(False), User.notify_broadcasts.is_(True))
        if segment == "admins":
            stmt = select(User).where(
                User.role.in_([UserRole.MODERATOR, UserRole.ADMIN, UserRole.OWNER])
            )
        elif segment == "selected" and selected_ids:
            stmt = stmt.where(User.id.in_(selected_ids))
        elif segment == "active":
            from datetime import timedelta

            cutoff = datetime.now(timezone.utc) - timedelta(days=30)
            stmt = stmt.where(User.last_active_at >= cutoff)
        result = await self.session.execute(stmt)
        return result.scalars().all()
