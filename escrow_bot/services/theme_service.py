from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from escrow_bot.database.repositories.config_repo import ConfigRepository

# Actual Telegram Bot API native button style values
NATIVE_STYLES: tuple[Optional[str], ...] = ("primary", "success", "danger", None)

THEME_PRESETS = ("PRIMARY", "SUCCESS", "DANGER", "NONE", "MIX", "PATTERN")

BUTTON_PURPOSES = (
    "create_deal",
    "accept",
    "decline",
    "cancel",
    "back",
    "refresh",
    "view_details",
    "confirm",
    "admin",
    "navigation",
)

SEMANTIC_MIX_DEFAULTS: dict[str, Optional[str]] = {
    "create_deal": "primary",
    "accept": "success",
    "decline": "danger",
    "cancel": "danger",
    "back": None,
    "refresh": "primary",
    "view_details": None,
    "confirm": "success",
    "admin": "primary",
    "navigation": None,
}

DEFAULT_PATTERN_SEQUENCE: list[Optional[str]] = ["primary", "success", None, "danger"]


@dataclass
class ThemeConfig:
    preset: str = "MIX"
    overrides: dict[str, Optional[str]] = field(default_factory=dict)
    pattern: list[Optional[str]] = field(default_factory=lambda: list(DEFAULT_PATTERN_SEQUENCE))

    def resolve_style(self, purpose: str = "navigation", row_index: int = 0) -> Optional[str]:
        """Resolve a button's native Telegram style ('primary', 'success', 'danger', or None)."""
        if purpose in self.overrides and self.preset == "MIX":
            val = self.overrides[purpose]
            return val if val in NATIVE_STYLES else None

        preset = self.preset.upper()
        if preset == "PRIMARY":
            return "primary"
        if preset == "SUCCESS":
            return "success"
        if preset == "DANGER":
            return "danger"
        if preset == "NONE":
            return None
        if preset == "PATTERN":
            seq = self.pattern or DEFAULT_PATTERN_SEQUENCE
            val = seq[row_index % len(seq)]
            return val if val in NATIVE_STYLES else None
        # MIX preset (with overrides applied on top of semantic defaults)
        val = self.overrides.get(purpose, SEMANTIC_MIX_DEFAULTS.get(purpose))
        return val if val in NATIVE_STYLES else None


class ThemeService:
    """Manages configurable Telegram button styling presets and overrides."""

    CONFIG_KEY = "button_theme"

    def __init__(self, session: AsyncSession) -> None:
        self.configs = ConfigRepository(session)

    async def get_theme(self) -> ThemeConfig:
        raw = await self.configs.get(self.CONFIG_KEY, {}) or {}
        preset = str(raw.get("preset", "MIX")).upper()
        if preset not in THEME_PRESETS:
            preset = "MIX"
        overrides = dict(raw.get("overrides", {}))
        pattern = list(raw.get("pattern", DEFAULT_PATTERN_SEQUENCE))
        return ThemeConfig(preset=preset, overrides=overrides, pattern=pattern)

    async def set_preset(self, preset: str, actor_id: int) -> ThemeConfig:
        preset_upper = preset.upper()
        if preset_upper not in THEME_PRESETS:
            raise ValueError(f"Unsupported theme preset: {preset}")
        current = await self.get_theme()
        current.preset = preset_upper
        await self._save(current, actor_id)
        return current

    async def set_button_override(
        self, purpose: str, style: Optional[str], actor_id: int
    ) -> ThemeConfig:
        if purpose not in BUTTON_PURPOSES:
            raise ValueError(f"Unsupported button purpose: {purpose}")
        if style not in NATIVE_STYLES:
            raise ValueError(f"Unsupported native style: {style}")
        current = await self.get_theme()
        current.overrides[purpose] = style
        current.preset = "MIX"
        await self._save(current, actor_id)
        return current

    async def reset_theme(self, actor_id: int) -> ThemeConfig:
        default_theme = ThemeConfig(
            preset="MIX",
            overrides={},
            pattern=list(DEFAULT_PATTERN_SEQUENCE),
        )
        await self._save(default_theme, actor_id)
        return default_theme

    async def _save(self, theme: ThemeConfig, actor_id: int) -> None:
        await self.configs.set(
            self.CONFIG_KEY,
            {
                "preset": theme.preset,
                "overrides": theme.overrides,
                "pattern": theme.pattern,
            },
            updated_by=actor_id,
        )
