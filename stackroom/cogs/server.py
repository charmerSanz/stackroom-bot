from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from ..constants import (
    LEVEL_TIERS,
    PROJECT_CONTRIBUTOR_ROLE,
    PROJECT_REVIEWER_ROLE,
    PROJECT_SHOWCASE_CHANNEL,
    PROJECT_SUBMISSION_CHANNEL,
    PROJECTS_CATEGORY,
    SERVER_LAYOUT,
    SERVER_ROLE_COLORS,
)
from ..embeds import make_embed

log = logging.getLogger("stackroom.server")


def _bot_member(guild: discord.Guild) -> discord.Member | None:
    return guild.me


def _require_bot_permissions(
    member: discord.Member,
    *,
    channels: bool = False,
    roles: bool = False,
) -> None:
    permissions = member.guild_permissions
    missing = []
    if channels and not permissions.manage_channels:
        missing.append("Manage Channels")
    if roles and not permissions.manage_roles:
        missing.append("Manage Roles")
    for attribute, label in (
        ("view_channel", "View Channels"),
        ("send_messages", "Send Messages"),
        ("embed_links", "Embed Links"),
        ("read_message_history", "Read Message History"),
    ):
        if not getattr(permissions, attribute):
            missing.append(label)
    if missing:
        raise RuntimeError("I need these permissions: " + ", ".join(missing) + ".")


async def _load_member_snapshot(
    guild: discord.Guild,
    role_names: tuple[str, ...],
    members_intent: bool,
) -> list[discord.Member] | None:
    duplicate_names = [
        name for name in role_names
        if sum(1 for role in guild.roles if role.name == name) > 1
    ]
    if not duplicate_names:
        return None
    if not members_intent:
        raise RuntimeError(
            "Duplicate managed roles were found. Enable Server Members Intent in the "
            "Discord Developer Portal, restart the bot, and rerun setup. No roles were deleted."
        )
    try:
        return [member async for member in guild.fetch_members(limit=None)]
    except discord.Forbidden as exc:
        raise RuntimeError(
            "Discord did not allow me to read the member list needed to merge duplicate roles."
        ) from exc


async def _upsert_role(
    guild: discord.Guild,
    name: str,
    color: int,
    permissions: discord.Permissions,
    *,
    hoist: bool = False,
    preferred_id: int | None = None,
    members_intent: bool = False,
    member_snapshot: list[discord.Member] | None = None,
) -> discord.Role:
    matches = [role for role in guild.roles if role.name == name]
    if not matches:
        return await guild.create_role(
            name=name,
            colour=discord.Colour(color),
            permissions=permissions,
            hoist=hoist,
            mentionable=False,
            reason="Stackroom server configuration",
        )

    preferred = next((role for role in matches if role.id == preferred_id), None)
    role = preferred or matches[0]
    duplicates = [item for item in matches if item.id != role.id]

    if duplicates:
        if any(item.managed for item in matches):
            raise RuntimeError(
                f"Discord manages one of the duplicate {name!r} roles, so I cannot safely merge or delete it."
            )
        if member_snapshot is None:
            if not members_intent:
                raise RuntimeError(
                    f"Duplicate roles named {name!r} were found. Enable Server Members Intent "
                    "in the Discord Developer Portal, restart the bot, and rerun setup. "
                    "No duplicate roles were deleted."
                )
            member_snapshot = [member async for member in guild.fetch_members(limit=None)]

        me = guild.me
        if me is None or any(me.top_role <= item for item in matches):
            raise RuntimeError(
                f"My highest role must be above every duplicate {name!r} role before I can merge and delete them."
            )

        # Load the complete member list before deleting duplicate roles so role
        # assignments can be transferred instead of silently lost.
        duplicate_ids = {item.id for item in duplicates}
        affected = [
            member for member in member_snapshot
            if any(member_role.id in duplicate_ids for member_role in member.roles)
        ]
        if any(member.top_role >= me.top_role for member in affected):
            raise RuntimeError(
                f"At least one member holding a duplicate {name!r} role is above my role. "
                "Move my highest role above that member, then rerun setup."
            )

        for member in affected:
            held_duplicates = [
                member_role for member_role in member.roles
                if member_role.id in duplicate_ids
            ]
            if role not in member.roles:
                await member.add_roles(
                    role, reason=f"Merge duplicate Stackroom role: {name}"
                )
            await member.remove_roles(
                *held_duplicates, reason=f"Remove duplicate Stackroom role: {name}"
            )

        for duplicate in duplicates:
            await duplicate.delete(reason=f"Remove duplicate Stackroom role: {name}")
        log.info("Merged and removed %s duplicate role(s) named %s in guild %s", len(duplicates), name, guild.id)

    await role.edit(
        colour=discord.Colour(color),
        permissions=permissions,
        hoist=hoist,
        mentionable=False,
        reason="Stackroom server configuration",
    )
    return role


async def _upsert_category(
    guild: discord.Guild,
    name: str,
    position: int,
    overwrites: dict,
    *,
    managed_channel_names: tuple[str, ...] = (),
) -> discord.CategoryChannel:
    matches = [category for category in guild.categories if category.name == name]
    if matches:
        category = max(
            matches,
            key=lambda item: sum(
                1 for child in item.channels if child.name in managed_channel_names
            ),
        )
    else:
        category = await guild.create_category(
            name,
            overwrites=overwrites,
            reason="Stackroom server configuration",
        )
    await category.edit(
        overwrites=overwrites,
        position=position,
        reason="Stackroom server configuration",
    )
    return category


async def _cleanup_duplicate_categories(
    guild: discord.Guild,
    name: str,
    canonical: discord.CategoryChannel,
) -> int:
    removed = 0
    for duplicate in [item for item in guild.categories if item.name == name and item.id != canonical.id]:
        if duplicate.channels:
            log.warning(
                "Keeping duplicate category %s (%s) because it still contains non-managed channels: %s",
                name, duplicate.id, [channel.name for channel in duplicate.channels],
            )
            continue
        await duplicate.delete(reason=f"Remove empty duplicate Stackroom category: {name}")
        removed += 1
    return removed


async def _upsert_text_channel(
    guild: discord.Guild,
    category: discord.CategoryChannel,
    name: str,
    topic: str,
    overwrites: dict,
    *,
    preferred_id: int | None = None,
) -> tuple[discord.TextChannel, bool]:
    all_named_channels = [
        item for item in guild.channels
        if item.name == name and not isinstance(item, discord.CategoryChannel)
    ]
    matches = [item for item in all_named_channels if isinstance(item, discord.TextChannel)]
    channel = next((item for item in matches if item.id == preferred_id), None)
    if channel is None:
        channel = next((item for item in matches if item.category_id == category.id), None)
    created = channel is None
    if channel is None:
        channel = await guild.create_text_channel(
            name,
            category=category,
            topic=topic,
            overwrites=overwrites,
            reason="Stackroom server configuration",
        )
    else:
        await channel.edit(
            category=category,
            topic=topic,
            overwrites=overwrites,
            reason="Stackroom server configuration",
        )

    for duplicate in all_named_channels:
        if duplicate.id != channel.id:
            await duplicate.delete(reason=f"Remove duplicate Stackroom channel: {name}")
            log.info("Removed duplicate or wrong-type managed channel %s (%s) in guild %s", name, duplicate.id, guild.id)
    return channel, created


async def _upsert_voice_channel(
    guild: discord.Guild,
    category: discord.CategoryChannel,
    name: str,
    overwrites: dict,
    *,
    preferred_id: int | None = None,
) -> tuple[discord.VoiceChannel, bool]:
    all_named_channels = [
        item for item in guild.channels
        if item.name == name and not isinstance(item, discord.CategoryChannel)
    ]
    matches = [item for item in all_named_channels if isinstance(item, discord.VoiceChannel)]
    channel = next((item for item in matches if item.id == preferred_id), None)
    if channel is None:
        channel = next((item for item in matches if item.category_id == category.id), None)
    created = channel is None
    if channel is None:
        channel = await guild.create_voice_channel(
            name,
            category=category,
            overwrites=overwrites,
            reason="Stackroom server configuration",
        )
    else:
        await channel.edit(
            category=category,
            overwrites=overwrites,
            reason="Stackroom server configuration",
        )

    for duplicate in all_named_channels:
        if duplicate.id != channel.id:
            await duplicate.delete(reason=f"Remove duplicate Stackroom voice channel: {name}")
            log.info("Removed duplicate or wrong-type managed voice channel %s (%s) in guild %s", name, duplicate.id, guild.id)
    return channel, created


class ServerSetup(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="svst",
        description="Create or repair Stackroom's main server layout.",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def server_setup(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Use this command in a server.", ephemeral=True
            )

        guild = interaction.guild
        me = _bot_member(guild)
        if me is None:
            return await interaction.response.send_message(
                "I couldn't resolve my server member.", ephemeral=True
            )
        try:
            _require_bot_permissions(me, channels=True, roles=True)
        except RuntimeError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            role_specs = (
                ("Server Admin", 0xC2CAD4, discord.Permissions.none(), True),
                (
                    "Moderator",
                    0x758BA4,
                    discord.Permissions(
                        manage_messages=True,
                        moderate_members=True,
                        manage_threads=True,
                        view_audit_log=True,
                    ),
                    True,
                ),
                ("Developer", 0x567A9B, discord.Permissions.none(), True),
                ("Member", 0x9299A5, discord.Permissions.none(), False),
                ("Muted", 0x555B64, discord.Permissions.none(), False),
            )

            member_snapshot = await _load_member_snapshot(
                guild, tuple(spec[0] for spec in role_specs), self.bot.intents.members
            )
            roles: dict[str, discord.Role] = {}
            for name, color, permissions, hoist in role_specs:
                roles[name] = await _upsert_role(
                    guild, name, color, permissions, hoist=hoist,
                    members_intent=self.bot.intents.members,
                    member_snapshot=member_snapshot,
                )

            if any(me.top_role <= role for role in roles.values()):
                raise RuntimeError(
                    "Move my highest role above the Stackroom roles, then run /svst again."
                )

            everyone = guild.default_role
            moderator = roles["Moderator"]
            server_admin = roles["Server Admin"]
            muted = roles["Muted"]

            bot_text = discord.PermissionOverwrite(
                view_channel=True,
                read_message_history=True,
                send_messages=True,
                send_messages_in_threads=True,
                embed_links=True,
                attach_files=True,
                manage_messages=True,
            )
            bot_voice = discord.PermissionOverwrite(
                view_channel=True, connect=True, speak=True,
                mute_members=True, move_members=True,
            )
            read_only = discord.PermissionOverwrite(
                view_channel=True,
                read_message_history=True,
                send_messages=False,
                send_messages_in_threads=False,
                add_reactions=False,
                create_public_threads=False,
                create_private_threads=False,
            )
            chat = discord.PermissionOverwrite(
                view_channel=True,
                read_message_history=True,
                send_messages=True,
                send_messages_in_threads=True,
                add_reactions=True,
                create_public_threads=True,
            )
            mod_chat = discord.PermissionOverwrite(
                view_channel=True,
                read_message_history=True,
                send_messages=True,
                send_messages_in_threads=True,
                manage_messages=True,
                manage_threads=True,
            )
            muted_chat = discord.PermissionOverwrite(
                send_messages=False,
                send_messages_in_threads=False,
                add_reactions=False,
                create_public_threads=False,
                create_private_threads=False,
            )

            created = 0
            reused = 0
            categories: dict[str, discord.CategoryChannel] = {}
            for position, (category_name, channel_specs) in enumerate(SERVER_LAYOUT):
                if category_name == "START HERE":
                    category_overwrites = {
                        everyone: read_only,
                        moderator: discord.PermissionOverwrite(
                            view_channel=True, send_messages=True, read_message_history=True
                        ),
                        server_admin: discord.PermissionOverwrite(
                            view_channel=True, send_messages=True, read_message_history=True
                        ),
                        muted: muted_chat,
                        me: bot_text,
                    }
                elif category_name == "VOICE":
                    category_overwrites = {
                        everyone: discord.PermissionOverwrite(
                            view_channel=True, connect=True, speak=True
                        ),
                        muted: discord.PermissionOverwrite(
                            view_channel=True, connect=False, speak=False
                        ),
                        moderator: discord.PermissionOverwrite(
                            view_channel=True, connect=True, speak=True,
                            mute_members=True, move_members=True,
                        ),
                        me: bot_voice,
                    }
                else:
                    category_overwrites = {
                        everyone: chat,
                        moderator: mod_chat,
                        server_admin: discord.PermissionOverwrite(
                            view_channel=True, send_messages=True, read_message_history=True
                        ),
                        muted: muted_chat,
                        me: bot_text,
                    }

                category = await _upsert_category(
                    guild,
                    category_name,
                    position,
                    category_overwrites,
                    managed_channel_names=tuple(channel_name for channel_name, _, _ in channel_specs),
                )
                categories[category_name] = category

                for channel_name, topic, kind in channel_specs:
                    channel_overwrites = dict(category_overwrites)
                    if kind == "readonly":
                        channel_overwrites[everyone] = read_only
                        channel_overwrites[moderator] = discord.PermissionOverwrite(
                            view_channel=True, send_messages=True,
                            read_message_history=True, manage_messages=True,
                            embed_links=True,
                        )
                        channel_overwrites[server_admin] = discord.PermissionOverwrite(
                            view_channel=True, send_messages=True,
                            read_message_history=True, embed_links=True,
                        )
                        channel_overwrites[me] = bot_text

                    if kind == "voice":
                        _, was_created = await _upsert_voice_channel(
                            guild, category, channel_name, channel_overwrites
                        )
                    else:
                        _, was_created = await _upsert_text_channel(
                            guild, category, channel_name, topic, channel_overwrites
                        )
                    created += int(was_created)
                    reused += int(not was_created)

            deleted_categories = 0
            for category_name, category in categories.items():
                deleted_categories += await _cleanup_duplicate_categories(
                    guild, category_name, category
                )

            total = sum(len(channel_specs) for _, channel_specs in SERVER_LAYOUT)
            embed = make_embed(
                "Server layout ready",
                "The managed categories and channels are in place. Project review and leveling resources were left alone.",
            )
            embed.add_field(name="Categories", value=str(len(SERVER_LAYOUT)), inline=True)
            embed.add_field(name="Channels", value=str(total), inline=True)
            embed.add_field(name="Created / reused", value=f"{created} / {reused}", inline=True)
            embed.add_field(name="Duplicate categories removed", value=str(deleted_categories), inline=True)
            embed.add_field(
                name="Roles",
                value="Server Admin · Moderator · Developer · Member · Muted",
                inline=False,
            )
            embed.add_field(
                name="Permissions",
                value="Read-only information channels, moderated discussion, and restricted muted access.",
                inline=False,
            )
            await interaction.followup.send(
                embed=embed, ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.Forbidden:
            log.exception("Discord rejected server setup permissions")
            await interaction.followup.send(
                "Discord denied a setup action. Check my role position and permissions.",
                ephemeral=True,
            )
        except discord.HTTPException:
            log.exception("Discord API error during server setup")
            await interaction.followup.send(
                "Discord returned an API error. Review the bot logs and run /svst again.",
                ephemeral=True,
            )
        except Exception:
            log.exception("Unexpected server setup failure")
            await interaction.followup.send(
                "Server setup did not finish. Review the bot logs before retrying.",
                ephemeral=True,
            )

    @app_commands.command(
        name="setup",
        description="Create or repair project review channels and roles.",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def project_setup(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Use this command in a server.", ephemeral=True
            )

        guild = interaction.guild
        me = _bot_member(guild)
        if me is None:
            return await interaction.response.send_message(
                "I couldn't resolve my server member.", ephemeral=True
            )
        try:
            _require_bot_permissions(me, channels=True, roles=True)
        except RuntimeError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            existing_project_settings = await self.bot.database.get_project_settings(guild.id)
            member_snapshot = await _load_member_snapshot(
                guild,
                (PROJECT_REVIEWER_ROLE, PROJECT_CONTRIBUTOR_ROLE),
                self.bot.intents.members,
            )
            reviewer = await _upsert_role(
                guild, PROJECT_REVIEWER_ROLE,
                SERVER_ROLE_COLORS[PROJECT_REVIEWER_ROLE],
                discord.Permissions.none(),
                preferred_id=existing_project_settings["reviewer_id"] if existing_project_settings else None,
                members_intent=self.bot.intents.members,
                member_snapshot=member_snapshot,
            )
            contributor = await _upsert_role(
                guild, PROJECT_CONTRIBUTOR_ROLE,
                SERVER_ROLE_COLORS[PROJECT_CONTRIBUTOR_ROLE],
                discord.Permissions.none(),
                preferred_id=existing_project_settings["contributor_id"] if existing_project_settings else None,
                members_intent=self.bot.intents.members,
                member_snapshot=member_snapshot,
            )
            if me.top_role <= reviewer or me.top_role <= contributor:
                raise RuntimeError(
                    "Move my highest role above Project Reviewer and Project Contributor, then run /setup again."
                )

            category_overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                reviewer: discord.PermissionOverwrite(
                    view_channel=True, send_messages=True,
                    read_message_history=True, embed_links=True,
                ),
                me: discord.PermissionOverwrite(
                    view_channel=True, send_messages=True,
                    read_message_history=True, embed_links=True,
                ),
            }
            category = await _upsert_category(
                guild,
                PROJECTS_CATEGORY,
                len(SERVER_LAYOUT),
                category_overwrites,
                managed_channel_names=(PROJECT_SUBMISSION_CHANNEL, PROJECT_SHOWCASE_CHANNEL),
            )

            review_overwrites = dict(category_overwrites)
            showcase_overwrites = {
                guild.default_role: discord.PermissionOverwrite(
                    view_channel=True, send_messages=False,
                    read_message_history=True, add_reactions=False,
                ),
                reviewer: discord.PermissionOverwrite(
                    view_channel=True, send_messages=False, read_message_history=True,
                ),
                contributor: discord.PermissionOverwrite(
                    view_channel=True, send_messages=False, read_message_history=True,
                ),
                me: discord.PermissionOverwrite(
                    view_channel=True, send_messages=True,
                    read_message_history=True, embed_links=True,
                ),
            }

            review, review_created = await _upsert_text_channel(
                guild,
                category,
                PROJECT_SUBMISSION_CHANNEL,
                "Private project review queue.",
                review_overwrites,
                preferred_id=existing_project_settings["submission_id"] if existing_project_settings else None,
            )
            showcase, showcase_created = await _upsert_text_channel(
                guild,
                category,
                PROJECT_SHOWCASE_CHANNEL,
                "Approved community projects.",
                showcase_overwrites,
                preferred_id=existing_project_settings["showcase_id"] if existing_project_settings else None,
            )
            category_duplicates_removed = await _cleanup_duplicate_categories(
                guild, PROJECTS_CATEGORY, category
            )

            await self.bot.database.save_project_settings(
                guild.id, review.id, showcase.id, reviewer.id, contributor.id,
            )
            await self.bot.database.repoint_pending_submissions(
                guild.id, review.id, showcase.id,
            )
            projects = self.bot.get_cog("Projects")
            if projects is not None:
                await projects.restore_views(force=True)
            embed = make_embed(
                "Project review ready",
                "Members can submit Git repositories. Reviewers can approve or reject them.",
            )
            embed.add_field(name="Review queue", value=review.mention, inline=True)
            embed.add_field(name="Showcase", value=showcase.mention, inline=True)
            embed.add_field(name="Reviewer", value=reviewer.mention, inline=True)
            embed.add_field(name="Contributor", value=contributor.mention, inline=True)
            embed.add_field(
                name="Channels reused",
                value=f"{int(not review_created) + int(not showcase_created)} / 2",
                inline=True,
            )
            embed.add_field(
                name="Duplicate categories removed",
                value=str(category_duplicates_removed),
                inline=True,
            )
            await interaction.followup.send(
                embed=embed, ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.Forbidden:
            log.exception("Discord rejected project setup permissions")
            await interaction.followup.send(
                "Discord denied a setup action. Check my role position and permissions.",
                ephemeral=True,
            )
        except discord.HTTPException:
            log.exception("Discord API error during project setup")
            await interaction.followup.send(
                "Discord returned an API error. Review the bot logs and run /setup again.",
                ephemeral=True,
            )
        except Exception:
            log.exception("Unexpected project setup failure")
            await interaction.followup.send(
                "Project setup did not finish. Review the bot logs before retrying.",
                ephemeral=True,
            )

    @app_commands.command(
        name="lvlsetup",
        description="Create the levels channel and member progression roles.",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def leveling_setup(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Use this command in a server.", ephemeral=True
            )

        guild = interaction.guild
        me = _bot_member(guild)
        if me is None:
            return await interaction.response.send_message(
                "I couldn't resolve my server member.", ephemeral=True
            )
        try:
            _require_bot_permissions(me, channels=True, roles=True)
        except RuntimeError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            existing_level_settings = await self.bot.database.get_level_settings(guild.id)
            member_snapshot = await _load_member_snapshot(
                guild, tuple(tier.name for tier in LEVEL_TIERS), self.bot.intents.members
            )
            role_ids: dict[str, int] = {}
            tier_roles: dict[str, discord.Role] = {}
            for tier in LEVEL_TIERS:
                role = await _upsert_role(
                    guild, tier.name, tier.color,
                    discord.Permissions.none(), hoist=True,
                    preferred_id=existing_level_settings[tier.setting_key] if existing_level_settings else None,
                    members_intent=self.bot.intents.members,
                    member_snapshot=member_snapshot,
                )
                tier_roles[tier.setting_key] = role
                role_ids[tier.setting_key] = role.id

            if any(me.top_role <= role for role in tier_roles.values()):
                raise RuntimeError(
                    "Move my highest role above all four leveling roles, then run /lvlsetup again."
                )

            community_matches = [item for item in guild.categories if item.name == "COMMUNITY"]
            selected_community = max(
                community_matches,
                key=lambda item: sum(
                    1 for child in item.channels
                    if child.name in {"general", "introductions", "media", "levels"}
                ),
            ) if community_matches else None
            community_position = selected_community.position if selected_community else 3
            community_overwrites = selected_community.overwrites if selected_community else {}

            overwrites = {
                guild.default_role: discord.PermissionOverwrite(
                    view_channel=True, read_message_history=True,
                    send_messages=False, add_reactions=False,
                ),
                me: discord.PermissionOverwrite(
                    view_channel=True, read_message_history=True,
                    send_messages=True, embed_links=True,
                ),
            }
            moderator = discord.utils.get(guild.roles, name="Moderator")
            server_admin = discord.utils.get(guild.roles, name="Server Admin")
            for role in (moderator, server_admin):
                if role:
                    overwrites[role] = discord.PermissionOverwrite(
                        view_channel=True, read_message_history=True,
                        send_messages=True, embed_links=True,
                    )

            community = await _upsert_category(
                guild,
                "COMMUNITY",
                community_position,
                community_overwrites,
                managed_channel_names=("general", "introductions", "media", "levels"),
            )
            channel, channel_created = await _upsert_text_channel(
                guild,
                community,
                "levels",
                "Stackroom member level-ups and rank progression.",
                overwrites,
                preferred_id=existing_level_settings["channel_id"] if existing_level_settings else None,
            )
            category_duplicates_removed = await _cleanup_duplicate_categories(
                guild, "COMMUNITY", community
            )

            await self.bot.database.save_level_settings(guild.id, channel.id, role_ids)
            embed = make_embed(
                "Member leveling enabled",
                f"XP is tracked and level-ups will be announced in {channel.mention}.",
            )
            embed.add_field(
                name="Rank progression",
                value=(
                    "Newbie · Level 1\n"
                    "Intermediate · Level 5\n"
                    "Advanced · Level 10\n"
                    "Full Stacker · Level 20"
                ),
                inline=False,
            )
            embed.add_field(
                name="Channel reused",
                value="Yes" if not channel_created else "No",
                inline=True,
            )
            embed.add_field(
                name="Duplicate categories removed",
                value=str(category_duplicates_removed),
                inline=True,
            )
            embed.add_field(
                name="XP rules",
                value="15–25 XP per eligible message, with a 60-second member cooldown.",
                inline=False,
            )
            embed.add_field(
                name="Member commands",
                value="/rank — view progress\n/leaderboard — view the top ten",
                inline=False,
            )
            await interaction.followup.send(
                embed=embed, ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.Forbidden:
            log.exception("Discord rejected leveling setup permissions")
            await interaction.followup.send(
                "Discord denied a setup action. Check my role position and permissions.",
                ephemeral=True,
            )
        except discord.HTTPException:
            log.exception("Discord API error during leveling setup")
            await interaction.followup.send(
                "Discord returned an API error. Review the bot logs and run /lvlsetup again.",
                ephemeral=True,
            )
        except Exception:
            log.exception("Unexpected leveling setup failure")
            await interaction.followup.send(
                "Leveling setup did not finish. Review the bot logs before retrying.",
                ephemeral=True,
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ServerSetup(bot))
