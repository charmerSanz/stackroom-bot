from __future__ import annotations

from .constants import LEVEL_TIERS, LevelTier


def xp_required_for_level(level: int) -> int:
    """Total XP required to reach a level. Level zero requires no XP."""
    if level <= 0:
        return 0
    return 50 * level * (level + 1)


def level_from_xp(total_xp: int) -> int:
    """Return the highest level reached for a non-negative XP total."""
    if total_xp < 0:
        raise ValueError("XP cannot be negative.")

    low, high = 0, 1
    while xp_required_for_level(high) <= total_xp:
        high *= 2

    while low + 1 < high:
        middle = (low + high) // 2
        if xp_required_for_level(middle) <= total_xp:
            low = middle
        else:
            high = middle
    return low


def progress_for_xp(total_xp: int) -> dict[str, int | float]:
    level = level_from_xp(total_xp)
    current_floor = xp_required_for_level(level)
    next_floor = xp_required_for_level(level + 1)
    earned = total_xp - current_floor
    required = next_floor - current_floor
    return {
        "level": level,
        "total_xp": total_xp,
        "earned": earned,
        "required": required,
        "remaining": next_floor - total_xp,
        "percentage": earned / required if required else 0.0,
    }


def tier_for_level(level: int) -> LevelTier | None:
    result = None
    for tier in LEVEL_TIERS:
        if level >= tier.minimum_level:
            result = tier
    return result
