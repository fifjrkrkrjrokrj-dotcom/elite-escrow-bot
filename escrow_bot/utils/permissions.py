from typing import Optional

from escrow_bot.database.models import Deal, User, UserRole

ROLE_HIERARCHY = {
    UserRole.USER: 0,
    UserRole.MODERATOR: 1,
    UserRole.ADMIN: 2,
    UserRole.OWNER: 3,
}

DEFAULT_STAFF_PERMISSIONS = {
    UserRole.MODERATOR: {
        "can_accept_deals": True,
        "can_access_admin_panel": False,
        "can_resolve_disputes": False,
        "can_broadcast": False,
        "can_manage_users": False,
        "can_view_analytics": False,
        "can_configure_bot": False,
        "can_full_owner_access": False,
    },
    UserRole.ADMIN: {
        "can_accept_deals": True,
        "can_access_admin_panel": True,
        "can_resolve_disputes": True,
        "can_broadcast": True,
        "can_manage_users": True,
        "can_view_analytics": True,
        "can_configure_bot": False,
        "can_full_owner_access": False,
    },
    UserRole.OWNER: {
        "can_accept_deals": True,
        "can_access_admin_panel": True,
        "can_resolve_disputes": True,
        "can_broadcast": True,
        "can_manage_users": True,
        "can_view_analytics": True,
        "can_configure_bot": True,
        "can_full_owner_access": True,
    },
}


def has_role(user: Optional[User], minimum_role: UserRole, owner_id: Optional[int] = None) -> bool:
    """Return True if user has at least minimum_role (or matches configured owner_id)."""
    if user is None or user.is_banned:
        return False
    if owner_id is not None and user.id == owner_id:
        return True
    return ROLE_HIERARCHY.get(user.role, 0) >= ROLE_HIERARCHY[minimum_role]


def is_owner(user: Optional[User], owner_id: Optional[int] = None) -> bool:
    if has_role(user, UserRole.OWNER, owner_id=owner_id):
        return True
    if user and not user.is_banned and user.role == UserRole.ADMIN:
        return bool((user.permissions or {}).get("can_full_owner_access", False))
    return False


def is_admin(user: Optional[User], owner_id: Optional[int] = None) -> bool:
    return has_role(user, UserRole.ADMIN, owner_id=owner_id)


def is_staff(user: Optional[User], owner_id: Optional[int] = None) -> bool:
    return has_role(user, UserRole.MODERATOR, owner_id=owner_id)


def has_permission(user: Optional[User], perm: str, owner_id: Optional[int] = None) -> bool:
    """Check granular staff permission with owner override."""
    if is_owner(user, owner_id=owner_id):
        return True
    if not is_staff(user, owner_id=owner_id) or user is None:
        return False
    defaults = DEFAULT_STAFF_PERMISSIONS.get(user.role, {})
    custom = user.permissions or {}
    return bool(custom.get(perm, defaults.get(perm, False)))


def can_open_admin_panel(user: Optional[User], owner_id: Optional[int] = None) -> bool:
    """Return True if user is Owner or has explicit can_access_admin_panel permission."""
    return has_permission(user, "can_access_admin_panel", owner_id=owner_id)


def can_manage_deal(user: Optional[User], deal: Deal, owner_id: Optional[int] = None) -> bool:
    """Only the assigned admin or the owner may manage an assigned deal."""
    if is_owner(user, owner_id=owner_id):
        return True
    if user is None or not is_staff(user, owner_id=owner_id):
        return False
    return deal.assigned_admin_id == user.id


def is_deal_party(user_id: int, deal: Deal) -> bool:
    """Return True if user_id is the buyer, seller, or initiator of the deal."""
    return user_id in {deal.buyer_id, deal.seller_id, deal.initiator_id}
