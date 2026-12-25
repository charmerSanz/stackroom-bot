from __future__ import annotations

import logging
import random
import time

import discord
from discord import app_commands
from discord.ext import commands

from ..constants import (
    LEVEL_TIERS,
    XP_CHANNEL_CATEGORIES,
    XP_COOLDOWN_SECONDS,
    XP_EXCLUDED_CHANNELS,
    XP_MAX,
    XP_MIN,
)
from ..embeds import make_embed
from ..levels import progress_for_xp, tier_for_level

log = logging.getLogger("stackroom.leveling")


def _eligible_channel(channel: discord.abc.GuildChannel | discord.Thread) -> bool:
    if isinstance(channel, discord.Thread):
        parent = channel.parent
        if parent is None:
            return False
        resolved = parent
    else:
        resolved = channel

    if not isinstance(resolved, discord.TextChannel):
        return False
    if resolved.name.lower() in XP_EXCLUDED_CHANNELS:
        return False
    return bool(resolved.category and resolved.category.name in XP_CHANNEL_CATEGORIES)


class Leveling(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _sync_rank_role(
        self,
        member: discord.Member,
        settings: dict,
        level: int,
    ) -> discord.Role | None:
        tier = tier_for_level(level)
        if tier is None:
            return None

        target = member.guild.get_role(settings[tier.setting_key])
        if target is None:
            log.warning(
                "Level role %s is missing in guild %s; an admin should run /lvlsetup",
                tier.name,
                member.guild.id,
            )
            return None

        tier_role_ids = {settings[item.setting_key] for item in LEVEL_TIERS}
        old_roles = [
            role for role in member.roles
            if role.id in tier_role_ids and role.id != target.id
        ]

        try:
            if target not in member.roles:
                await member.add_roles(
                    target, reason=f"Stackroom level {level} reached"
                )
            if old_roles:
                await member.remove_roles(
                    *old_roles, reason="Stackroom rank tier updated"
                )
            return target
        except discord.Forbidden:
            log.exception("Role hierarchy prevented rank update for member %s", member.id)
        except discord.HTTPException:
            log.exception("Discord rejected rank update for member %s", member.id)
        return None

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if (
            message.guild is None
            or message.author.bot
            or message.webhook_id is not None
            or not _eligible_channel(message.channel)
        ):
            return

        settings = await self.bot.database.get_level_settings(message.guild.id)
        if settings is None:
            return

        gained = random.randint(XP_MIN, XP_MAX)
        result = await self.bot.database.award_xp(
            message.guild.id,
            message.author.id,
            gained,
            time.time(),
            XP_COOLDOWN_SECONDS,
        )
        if result is None:
            return

        new_level = result["new_level"]
        member = message.author if isinstance(message.author, discord.Member) else None

        # Gateway message payloads may not contain a cached Member object when
        # the privileged members intent is disabled. Only fetch on a level-up.
        if member is None and new_level > result["old_level"]:
            try:
                member = await message.guild.fetch_member(message.author.id)
            except discord.HTTPException:
                log.exception("Could not fetch levelled member %s", message.author.id)

        current_role = (
            await self._sync_rank_role(member, settings, new_level)
            if member is not None else None
        )

        if new_level <= result["old_level"]:
            return

        channel = message.guild.get_channel(settings["channel_id"])
        if not isinstance(channel, discord.TextChannel):
            try:
                channel = await message.guild.fetch_channel(settings["channel_id"])
            except discord.HTTPException:
                log.exception("Level announcement channel is unavailable in guild %s", message.guild.id)
                return
        if not isinstance(channel, discord.TextChannel):
            return

        next_progress = progress_for_xp(result["new_xp"])
        embed = make_embed(
            "Level up",
            f"{message.author.mention} reached **Level {new_level}**.",
        )
        embed.set_thumbnail(url=message.author.display_avatar.url)
        embed.add_field(name="Total XP", value=f"{result['new_xp']:,}", inline=True)
        embed.add_field(
            name="Rank",
            value=current_role.name if current_role else (tier_for_level(new_level).name if tier_for_level(new_level) else "Unranked"),
            inline=True,
        )
        embed.add_field(
            name="Next level",
            value=f"{next_progress['remaining']:,} XP remaining",
            inline=True,
        )
        try:
            await channel.send(
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            log.exception("Could not announce level-up in guild %s", message.guild.id)

    @app_commands.command(
        name="rank",
        description="View your Stackroom level or check another member.",
    )
    @app_commands.describe(member="Member whose rank you want to view.")
    async def rank(
        self,
        interaction: discord.Interaction,
        member: discord.Member | None = None,
    ) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Use this command in the server.", ephemeral=True
            )
        settings = await self.bot.database.get_level_settings(interaction.guild.id)
        if settings is None:
            return await interaction.response.send_message(
                "Member leveling is not enabled. Ask an admin to run /lvlsetup.",
                ephemeral=True,
            )

        target = member or interaction.user
        if not isinstance(target, discord.Member):
            return await interaction.response.send_message(
                "I couldn't resolve that server member.", ephemeral=True
            )

        data = await self.bot.database.get_member_level(
            interaction.guild.id, target.id
        )
        progress = progress_for_xp(data["xp"])
        filled = round(progress["percentage"] * 14)
        bar = "■" * filled + "·" * (14 - filled)

        tier = tier_for_level(data["level"])
        role = (
            interaction.guild.get_role(settings[tier.setting_key])
            if tier is not None else None
        )
        embed = make_embed(
            f"{target.display_name}'s Stackroom rank",
            f"**Level {data['level']}**" + (f" · {role.name}" if role else ""),
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="Total XP", value=f"{data['xp']:,}", inline=True)
        embed.add_field(
            name="Next level",
            value=f"{progress['remaining']:,} XP",
            inline=True,
        )
        embed.add_field(
            name="Progress",
            value=f"{bar}\n{progress['earned']:,} / {progress['required']:,} XP",
            inline=False,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="leaderboard",
        description="Show the ten highest-ranked Stackroom members.",
    )
    async def leaderboard(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Use this command in the server.", ephemeral=True
            )
        if await self.bot.database.get_level_settings(interaction.guild.id) is None:
            return await interaction.response.send_message(
                "Member leveling is not enabled. Ask an admin to run /lvlsetup.",
                ephemeral=True,
            )

        rows = await self.bot.database.get_leaderboard(interaction.guild.id, limit=10)
        if not rows:
            return await interaction.response.send_message(
                "No members have earned XP yet.", ephemeral=True
            )

        lines = []
        for position, row in enumerate(rows, start=1):
            member = interaction.guild.get_member(row["user_id"])
            label = member.mention if member else f"<@{row['user_id']}>"
            lines.append(
                f"**{position:02}.** {label} — Level {row['level']} · {row['xp']:,} XP"
            )

        embed = make_embed("Stackroom leaderboard", "\n".join(lines))
        await interaction.response.send_message(
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none(),
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Leveling(bot))
