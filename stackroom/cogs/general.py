from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from ..constants import MANAGED_TEXT_CHANNEL_COUNT, MANAGED_VOICE_CHANNEL_COUNT
from ..embeds import make_embed


class General(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="help", description="Show Stackroom bot commands.")
    async def help_command(self, interaction: discord.Interaction) -> None:
        embed = make_embed(
            "Stackroom commands",
            "Tools for project submissions, server configuration, and member progression.",
        )
        embed.add_field(
            name="Projects",
            value="/submit — submit a Git repository for review.\n/setup — configure project review channels and roles.",
            inline=False,
        )
        embed.add_field(
            name="Server",
            value=(
                f"/svst — create or repair the main layout "
                f"({MANAGED_TEXT_CHANNEL_COUNT} text channels and {MANAGED_VOICE_CHANNEL_COUNT} voice channels)."
            ),
            inline=False,
        )
        embed.add_field(
            name="Leveling",
            value=(
                "/lvlsetup — enable XP and rank roles.\n"
                "/rank — view a member's progress.\n"
                "/leaderboard — show the top ten members."
            ),
            inline=False,
        )
        embed.add_field(name="Utility", value="/ping — check bot latency.", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="ping", description="Check bot latency.")
    async def ping(self, interaction: discord.Interaction) -> None:
        latency_ms = round(self.bot.latency * 1000)
        embed = make_embed("Connection status", f"Gateway latency: **{latency_ms} ms**")
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(General(bot))
