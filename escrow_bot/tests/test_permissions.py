import pytest

from escrow_bot.database.models import UserRole
from escrow_bot.database.repositories.user_repo import UserRepository
from escrow_bot.services.emoji_service import EmojiService
from escrow_bot.services.theme_service import ThemeService
from escrow_bot.utils.permissions import has_permission, is_admin, is_owner, is_staff


@pytest.mark.asyncio
async def test_role_permissions_and_theme_emoji_services(session):
    users = UserRepository(session)
    reg, _ = await users.upsert_user(4001, "reg", "Regular")
    mod, _ = await users.upsert_user(4002, "mod", "Moderator", default_role=UserRole.MODERATOR)
    adm, _ = await users.upsert_user(4003, "adm", "Admin", default_role=UserRole.ADMIN)
    own, _ = await users.upsert_user(9999, "own", "Owner", default_role=UserRole.OWNER)

    assert not is_staff(reg, owner_id=9999)
    assert is_staff(mod, owner_id=9999)
    assert not is_admin(mod, owner_id=9999)
    assert has_permission(mod, "can_accept_deals", owner_id=9999)
    assert not has_permission(mod, "can_resolve_disputes", owner_id=9999)
    assert has_permission(adm, "can_resolve_disputes", owner_id=9999)
    assert not has_permission(adm, "can_configure_bot", owner_id=9999)
    assert is_owner(own, owner_id=9999)
    assert has_permission(own, "can_configure_bot", owner_id=9999)

    # Owner restricts an admin to Deal Claim only (no admin panel or broadcast)
    from escrow_bot.utils.permissions import can_open_admin_panel

    assert can_open_admin_panel(adm, owner_id=9999)
    adm.permissions = {
        "can_accept_deals": True,
        "can_access_admin_panel": False,
        "can_broadcast": False,
    }
    assert has_permission(adm, "can_accept_deals", owner_id=9999)
    assert not can_open_admin_panel(adm, owner_id=9999)
    assert not has_permission(adm, "can_broadcast", owner_id=9999)

    # Granting Full Owner Power gives is_owner() access
    adm.permissions = {"can_full_owner_access": True}
    assert is_owner(adm, owner_id=9999)
    assert has_permission(adm, "can_configure_bot", owner_id=9999)

    # Theme service presets & overrides
    theme_svc = ThemeService(session)
    theme = await theme_svc.set_preset("PRIMARY", actor_id=own.id)
    assert theme.resolve_style("back") == "primary"

    theme = await theme_svc.set_button_override("cancel", "danger", actor_id=own.id)
    assert theme.preset == "MIX"
    assert theme.resolve_style("cancel") == "danger"
    assert theme.resolve_style("accept") == "success"

    # Emoji service custom ID & fallback
    emoji_svc = EmojiService(session)
    await emoji_svc.set_emoji_id("welcome", "5368324170671202286", actor_id=own.id)
    em_map = await emoji_svc.get_map()
    assert '<tg-emoji emoji-id="5368324170671202286">' in em_map.render("welcome")
    assert '<tg-emoji emoji-id="5258362837411045098">' in em_map.render("home")
    await emoji_svc.reset_all(actor_id=own.id)
    cleared_map = await emoji_svc.get_map()
    assert cleared_map.render("home") == "👤"
