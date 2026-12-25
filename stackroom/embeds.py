from __future__ import annotations

import discord

from .constants import EMBED_COLOR, FOOTER_TEXT


def make_embed(
    title: str,
    description: str | None = None,
    *,
    color: int = EMBED_COLOR,
) -> discord.Embed:
    embed = discord.Embed(title=title, description=description, color=color)
    embed.set_footer(text=FOOTER_TEXT)
    return embed


def clean_display_name(value: str, limit: int = 80) -> str:
    return discord.utils.escape_markdown(value).replace("@", "@\u200b")[:limit]
