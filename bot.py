from __future__ import annotations

import logging
import os
import random
import re
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
GUILD_ID = int(os.getenv("GUILD_ID", "0"))
DB_PATH = os.getenv("DATABASE_PATH", "stackroom.sqlite3")

CATEGORY = "PROJECTS"
SUBMISSION_CHANNEL = "project-submission"
SHOWCASE_CHANNEL = "project-showcase"
REVIEWER_ROLE = "Project Reviewer"
CONTRIBUTOR_ROLE = "Project Contributor"
DARK = discord.Color.from_rgb(24, 24, 27)
FOOTER = "cps's pet"
XP_COOLDOWN_SECONDS = 60
XP_MIN_PER_MESSAGE = 15
XP_MAX_PER_MESSAGE = 25
LEVEL_TIERS = (
    ("Newbie", 1, discord.Colour.from_rgb(148, 148, 158), "newbie_role_id"),
    ("Intermediate", 5, discord.Colour.from_rgb(104, 125, 149), "intermediate_role_id"),
    ("Advanced", 10, discord.Colour.from_rgb(91, 126, 158), "advanced_role_id"),
    ("Full Stacker", 20, discord.Colour.from_rgb(196, 204, 216), "full_stacker_role_id"),
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
log = logging.getLogger("stackroom")


def db():
    return sqlite3.connect(DB_PATH)


def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS settings (
            guild_id INTEGER PRIMARY KEY, submission_id INTEGER NOT NULL,
            showcase_id INTEGER NOT NULL, reviewer_id INTEGER NOT NULL,
            contributor_id INTEGER NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS project_submissions (
            id TEXT PRIMARY KEY, guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            url TEXT NOT NULL, repo TEXT NOT NULL, status TEXT NOT NULL,
            review_channel_id INTEGER NOT NULL, review_message_id INTEGER,
            showcase_channel_id INTEGER NOT NULL, reviewer_id INTEGER,
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE UNIQUE INDEX IF NOT EXISTS active_project_submission
            ON project_submissions(guild_id, user_id, url)
            WHERE status IN ('pending', 'processing', 'accepted')""")
        con.execute("""CREATE TABLE IF NOT EXISTS leveling_settings (
            guild_id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL,
            newbie_role_id INTEGER NOT NULL, intermediate_role_id INTEGER NOT NULL,
            advanced_role_id INTEGER NOT NULL, full_stacker_role_id INTEGER NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS member_levels (
            guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            xp INTEGER NOT NULL DEFAULT 0, level INTEGER NOT NULL DEFAULT 0,
            last_xp_at REAL NOT NULL DEFAULT 0,
            PRIMARY KEY(guild_id, user_id))""")


def settings(guild_id):
    with db() as con:
        row = con.execute("SELECT * FROM settings WHERE guild_id=?", (guild_id,)).fetchone()
    if not row:
        return None
    return dict(zip(("guild_id", "submission_id", "showcase_id", "reviewer_id", "contributor_id"), row))


def level_config(guild_id):
    with db() as con:
        row = con.execute("SELECT * FROM leveling_settings WHERE guild_id=?", (guild_id,)).fetchone()
    if not row:
        return None
    return dict(zip(("guild_id", "channel_id", "newbie_role_id", "intermediate_role_id",
                     "advanced_role_id", "full_stacker_role_id"), row))


def xp_required(level):
    if level <= 0:
        return 0
    return 100 * level + 50 * level * (level - 1)


def level_from_xp(total_xp):
    level = 0
    while level < 1000 and total_xp >= xp_required(level + 1):
        level += 1
    return level


def tier_role_for_level(guild, config, level):
    chosen = None
    for name, threshold, colour, key in LEVEL_TIERS:
        if level >= threshold:
            chosen = guild.get_role(config[key])
    return chosen


async def sync_level_role(member, config, level):
    target = tier_role_for_level(member.guild, config, level)
    if target is None:
        return None
    tier_ids = {config[key] for name, threshold, colour, key in LEVEL_TIERS}
    remove = [role for role in member.roles if role.id in tier_ids and role.id != target.id]
    try:
        if target not in member.roles:
            await member.add_roles(target, reason=f"Reached Stackroom level {level}")
        if remove:
            await member.remove_roles(*remove, reason="Stackroom level role updated")
    except discord.HTTPException:
        log.exception("Could not update level roles for member %s", member.id)
        return None
    return target


def get_member_level(guild_id, user_id):
    with db() as con:
        row = con.execute(
            "SELECT xp, level FROM member_levels WHERE guild_id=? AND user_id=?",
            (guild_id, user_id)
        ).fetchone()
    return row if row else (0, 0)


def get_submission(submission_id):
    with db() as con:
        row = con.execute("SELECT * FROM project_submissions WHERE id=?", (submission_id,)).fetchone()
    if not row:
        return None
    return dict(zip(("id", "guild_id", "user_id", "url", "repo", "status",
                     "review_channel_id", "review_message_id", "showcase_channel_id",
                     "reviewer_id", "created_at"), row))


def pending():
    with db() as con:
        rows = con.execute("SELECT id, review_message_id FROM project_submissions WHERE status='pending' AND review_message_id IS NOT NULL").fetchall()
    return rows


def parse_repo_url(raw):
    value = raw.strip()
    if not value or len(value) > 500 or re.search(r"\s", value):
        return None
    try:
        p = urlsplit(value)
        if p.scheme.lower() != "https" or not p.hostname or p.username or p.password or p.query or p.fragment or p.port not in (None, 443):
            return None
    except ValueError:
        return None
    parts = [x for x in p.path.split("/") if x]
    if len(parts) < 2:
        return None
    repo = parts[-1][:-4] if parts[-1].endswith(".git") else parts[-1]
    if not repo or repo in {".", ".."}:
        return None
    return urlunsplit(("https", p.hostname.lower(), "/" + "/".join(parts), "", "")), repo[:100]


def footer(embed):
    embed.set_footer(text=FOOTER)
    return embed


def review_embed(row):
    embed = discord.Embed(
        title="Project submission",
        description=f"**[{discord.utils.escape_markdown(row['repo'])}]({row['url']})**",
        color=DARK,
        timestamp=datetime.fromisoformat(row["created_at"]),
    )
    embed.add_field(name="Submitted by", value=f"<@{row['user_id']}>", inline=True)
    embed.add_field(name="Status", value=row["status"].title(), inline=True)
    if row.get("reviewer_id"):
        embed.add_field(name="Reviewed by", value=f"<@{row['reviewer_id']}>", inline=True)
    return footer(embed)


def showcase_embed(row, reviewer_id):
    embed = discord.Embed(
        title=discord.utils.escape_markdown(row["repo"])[:256],
        url=row["url"],
        description=f"[Open repository]({row['url']})",
        color=DARK,
        timestamp=datetime.fromisoformat(row["created_at"]),
    )
    embed.add_field(name="Submitted by", value=f"<@{row['user_id']}>", inline=True)
    embed.add_field(name="Reviewed by", value=f"<@{reviewer_id}>", inline=True)
    return footer(embed)


def can_review(member, config):
    perms = member.guild_permissions
    return perms.administrator or perms.manage_guild or perms.manage_messages or any(
        role.id == config["reviewer_id"] for role in member.roles
    )


class ReviewView(discord.ui.View):
    def __init__(self, bot, submission_id):
        super().__init__(timeout=None)
        self.bot = bot
        self.submission_id = submission_id
        for label, action in (("Accept", "accept"), ("Reject", "reject")):
            button = discord.ui.Button(
                label=label, style=discord.ButtonStyle.secondary,
                custom_id=f"stackroom:{action}:{submission_id}"
            )
            button.callback = self.accept if action == "accept" else self.reject
            self.add_item(button)

    async def accept(self, interaction):
        await self.review(interaction, True)

    async def reject(self, interaction):
        await self.review(interaction, False)

    async def review(self, interaction, accept):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message("Use this in the server.", ephemeral=True)
        config = settings(interaction.guild.id)
        if not config or not can_review(interaction.user, config):
            return await interaction.response.send_message("You can't review project submissions.", ephemeral=True)
        row = get_submission(self.submission_id)
        if not row or row["status"] != "pending":
            return await interaction.response.send_message("This submission was already reviewed.", ephemeral=True)

        await interaction.response.defer(ephemeral=True, thinking=True)
        if accept:
            with db() as con:
                cur = con.execute("UPDATE project_submissions SET status='processing' WHERE id=? AND status='pending'", (self.submission_id,))
                if cur.rowcount != 1:
                    return await interaction.followup.send("Already reviewed.", ephemeral=True)
            try:
                channel = interaction.guild.get_channel(row["showcase_channel_id"]) or await interaction.guild.fetch_channel(row["showcase_channel_id"])
                if not isinstance(channel, discord.TextChannel):
                    raise RuntimeError("Showcase channel is unavailable.")
                post = await channel.send(
                    embed=showcase_embed(row, interaction.user.id),
                    allowed_mentions=discord.AllowedMentions.none()
                )
                with db() as con:
                    con.execute("UPDATE project_submissions SET status='accepted', reviewer_id=? WHERE id=?", (interaction.user.id, self.submission_id))
                role = interaction.guild.get_role(config["contributor_id"])
                member = interaction.guild.get_member(row["user_id"])
                if role and member:
                    try:
                        await member.add_roles(role, reason="Project accepted in Stackroom")
                    except discord.HTTPException:
                        log.exception("Could not assign contributor role")
                updated = get_submission(self.submission_id)
                if interaction.message:
                    await interaction.message.edit(embed=review_embed(updated), view=None)
                await interaction.followup.send(f"Accepted. Posted in <#{channel.id}>.", ephemeral=True)
            except Exception:
                with db() as con:
                    con.execute("UPDATE project_submissions SET status='pending' WHERE id=? AND status='processing'", (self.submission_id,))
                log.exception("Could not publish submission")
                await interaction.followup.send("Couldn't publish this project. It is still pending.", ephemeral=True)
        else:
            with db() as con:
                cur = con.execute("UPDATE project_submissions SET status='rejected', reviewer_id=? WHERE id=? AND status='pending'", (interaction.user.id, self.submission_id))
                if cur.rowcount != 1:
                    return await interaction.followup.send("Already reviewed.", ephemeral=True)
            updated = get_submission(self.submission_id)
            if interaction.message:
                await interaction.message.edit(embed=review_embed(updated), view=None)
            await interaction.followup.send("Rejected.", ephemeral=True)


class StackroomBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=discord.Intents.default())

    async def setup_hook(self):
        init_db()
        for submission_id, message_id in pending():
            self.add_view(ReviewView(self, submission_id), message_id=message_id)
        if GUILD_ID:
            guild = discord.Object(id=GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()


bot = StackroomBot()


async def get_or_create_role(guild, name, color):
    role = discord.utils.get(guild.roles, name=name)
    if role:
        await role.edit(colour=color, hoist=False, mentionable=False, reason="Stackroom role styling")
        return role
    return await guild.create_role(name=name, colour=color, hoist=False, mentionable=False, reason="Stackroom setup")


async def get_or_create_category(guild):
    return discord.utils.get(guild.categories, name=CATEGORY) or await guild.create_category(CATEGORY, reason="Stackroom setup")


async def get_or_create_channel(guild, category, name, overwrites, topic):
    channel = discord.utils.get(guild.text_channels, name=name)
    if channel:
        await channel.edit(category=category, overwrites=overwrites, topic=topic, reason="Stackroom setup")
        return channel
    return await guild.create_text_channel(name, category=category, overwrites=overwrites, topic=topic, reason="Stackroom setup")


@bot.tree.command(name="help", description="Show Stackroom bot commands.")
async def help_command(interaction: discord.Interaction):
    embed = discord.Embed(title="Stackroom | Help", description="Project submissions, community tools, and member progression.", color=DARK)
    embed.add_field(name="/submit", value="Submit a Git repository for review.", inline=False)
    embed.add_field(name="/setup", value="Create or repair the bot review channels and roles. Admin only.", inline=False)
    embed.add_field(name="/svst", value="Set up the main server layout. Admin only.", inline=False)
    embed.add_field(name="/lvlsetup", value="Set up chat leveling and level roles. Admin only.", inline=False)
    embed.add_field(name="/rank", value="View your level and XP progress.", inline=False)
    embed.add_field(name="/leaderboard", value="Show the top members by XP.", inline=False)
    embed.add_field(name="/help", value="Show this command list.", inline=False)
    await interaction.response.send_message(embed=footer(embed), ephemeral=True)


@bot.tree.command(name="setup", description="Create or repair Stackroom project channels and roles.")
async def setup(interaction: discord.Interaction):
    if not interaction.guild or not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
        return await interaction.response.send_message("Admins only.", ephemeral=True)
    guild = interaction.guild
    me = guild.me
    if not me or not me.guild_permissions.manage_channels or not me.guild_permissions.manage_roles:
        return await interaction.response.send_message("I need Manage Channels and Manage Roles.", ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        reviewer = await get_or_create_role(guild, REVIEWER_ROLE, discord.Colour.from_rgb(112, 126, 146))
        contributor = await get_or_create_role(guild, CONTRIBUTOR_ROLE, discord.Colour.from_rgb(145, 163, 185))
        if me.top_role <= reviewer or me.top_role <= contributor:
            raise RuntimeError("Move my highest role above the Stackroom roles, then run /setup again.")
        category = await get_or_create_category(guild)
        review_overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            reviewer: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, embed_links=True),
            me: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, embed_links=True),
        }
        showcase_overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=True, send_messages=False, read_message_history=True, add_reactions=False),
            reviewer: discord.PermissionOverwrite(view_channel=True, send_messages=False, read_message_history=True),
            contributor: discord.PermissionOverwrite(view_channel=True, send_messages=False, read_message_history=True),
            me: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, embed_links=True),
        }
        review_channel = await get_or_create_channel(guild, category, SUBMISSION_CHANNEL, review_overwrites, "Private project review queue.")
        showcase_channel = await get_or_create_channel(guild, category, SHOWCASE_CHANNEL, showcase_overwrites, "Approved community projects.")
        with db() as con:
            con.execute("""INSERT INTO settings VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET submission_id=excluded.submission_id,
                showcase_id=excluded.showcase_id, reviewer_id=excluded.reviewer_id,
                contributor_id=excluded.contributor_id""",
                (guild.id, review_channel.id, showcase_channel.id, reviewer.id, contributor.id))
        embed = discord.Embed(title="Setup complete", description="Project review is ready.", color=DARK)
        embed.add_field(name="Review queue", value=review_channel.mention, inline=True)
        embed.add_field(name="Showcase", value=showcase_channel.mention, inline=True)
        embed.add_field(name="Reviewer role", value=reviewer.mention, inline=True)
        embed.add_field(name="Contributor role", value=contributor.mention, inline=True)
        await interaction.followup.send(embed=footer(embed), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    except Exception as exc:
        log.exception("Setup failed")
        await interaction.followup.send(f"Setup couldn't finish: {str(exc)[:700]}", ephemeral=True)


# General server layout managed by /svst. The PROJECTS category and the
# Project Reviewer / Project Contributor roles belong exclusively to /setup.
SERVER_LAYOUT = {
    "START HERE": [
        ("welcome", "Welcome and server information.", "readonly"),
        ("rules", "Read the community rules before participating.", "readonly"),
        ("announcements", "Official server announcements.", "readonly"),
    ],
    "DEVELOPMENT": [
        ("coding-help", "Ask questions and help others with code.", "chat"),
        ("project-chat", "Discuss projects, ideas, and collaboration.", "chat"),
        ("stack-projects", "Share and discuss Stackroom community projects.", "chat"),
        ("github-feeds", "GitHub repository activity and updates.", "readonly"),
        ("resources", "Useful development resources and links.", "chat"),
    ],
    "COMMUNITY": [
        ("general", "General community discussion.", "chat"),
        ("introductions", "Introduce yourself to the community.", "chat"),
        ("media", "Share images, clips, and other media.", "chat"),
    ],
    "SUPPORT": [
        ("get-help", "Ask the team for server or community help.", "chat"),
        ("suggestions", "Share ideas to improve the community.", "chat"),
    ],
    "VOICE": [
        ("General", "Community voice chat.", "voice"),
        ("Study Room", "Quiet voice room for focused work.", "voice"),
    ],
}


async def get_or_create_server_role(guild, name, colour, permissions):
    role = discord.utils.get(guild.roles, name=name)
    if role:
        await role.edit(colour=colour, hoist=False, mentionable=False, reason="Stackroom role styling")
        return role
    return await guild.create_role(
        name=name, colour=colour, permissions=permissions,
        hoist=False, mentionable=False, reason="Stackroom server setup"
    )


async def get_or_create_server_category(guild, name, overwrites):
    category = discord.utils.get(guild.categories, name=name)
    if category:
        await category.edit(overwrites=overwrites, reason="Stackroom server setup")
        return category
    return await guild.create_category(name, overwrites=overwrites, reason="Stackroom server setup")


async def create_server_layout_channel(guild, category, name, topic, kind):
    existing = discord.utils.get(category.channels, name=name)
    if existing:
        if kind == "voice" and isinstance(existing, discord.VoiceChannel):
            return existing
        if kind != "voice" and isinstance(existing, discord.TextChannel):
            await existing.edit(topic=topic, sync_permissions=True, reason="Stackroom server setup")
            return existing
        raise RuntimeError(f"An item named #{name} already exists with a different channel type.")
    if kind == "voice":
        return await guild.create_voice_channel(name, category=category, reason="Stackroom server setup")
    return await guild.create_text_channel(
        name, category=category, topic=topic, sync_permissions=True,
        reason="Stackroom server setup"
    )


@bot.tree.command(name="svst", description="Set up the main server categories, channels, roles, and permissions.")
async def server_setup(interaction: discord.Interaction):
    if not interaction.guild or not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
        return await interaction.response.send_message("Admins only.", ephemeral=True)

    guild = interaction.guild
    me = guild.me
    if not me or not me.guild_permissions.manage_channels or not me.guild_permissions.manage_roles:
        return await interaction.response.send_message("I need Manage Channels and Manage Roles.", ephemeral=True)

    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        # These are general server roles. Bot-specific roles from /setup are not edited.
        admin_role = await get_or_create_server_role(
            guild, "Server Admin", discord.Colour.from_rgb(190, 190, 198),
            discord.Permissions(administrator=True)
        )
        moderator_role = await get_or_create_server_role(
            guild, "Moderator", discord.Colour.from_rgb(105, 125, 150),
            discord.Permissions(manage_messages=True, moderate_members=True, kick_members=True,
                                manage_threads=True, view_audit_log=True)
        )
        developer_role = await get_or_create_server_role(
            guild, "Developer", discord.Colour.from_rgb(90, 115, 135), discord.Permissions.none()
        )
        member_role = await get_or_create_server_role(
            guild, "Member", discord.Colour.from_rgb(145, 155, 170), discord.Permissions.none()
        )
        muted_role = await get_or_create_server_role(
            guild, "Muted", discord.Colour.from_rgb(95, 95, 100), discord.Permissions.none()
        )

        if me.top_role <= admin_role or me.top_role <= moderator_role or me.top_role <= developer_role or me.top_role <= member_role or me.top_role <= muted_role:
            raise RuntimeError("Move my highest role above the server roles, then run /svst again.")

        everyone = guild.default_role
        base_view = discord.PermissionOverwrite(view_channel=True, read_message_history=True)
        readonly_everyone = discord.PermissionOverwrite(
            view_channel=True, read_message_history=True, send_messages=False,
            add_reactions=False, create_public_threads=False, create_private_threads=False
        )
        chat_everyone = discord.PermissionOverwrite(
            view_channel=True, read_message_history=True, send_messages=True,
            send_messages_in_threads=True, create_public_threads=True, add_reactions=True
        )
        muted_deny = discord.PermissionOverwrite(
            send_messages=False, send_messages_in_threads=False, add_reactions=False,
            speak=False, connect=False
        )

        layouts = [
            ("START HERE", {
                everyone: readonly_everyone,
                member_role: readonly_everyone,
                moderator_role: base_view,
                admin_role: base_view,
                me: base_view,
            }),
            ("DEVELOPMENT", {
                everyone: chat_everyone,
                muted_role: muted_deny,
                moderator_role: discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=True, manage_messages=True),
                admin_role: base_view,
                me: base_view,
            }),
            ("COMMUNITY", {
                everyone: chat_everyone,
                muted_role: muted_deny,
                moderator_role: discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=True, manage_messages=True),
                admin_role: base_view,
                me: base_view,
            }),
            ("SUPPORT", {
                everyone: chat_everyone,
                muted_role: muted_deny,
                moderator_role: discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=True, manage_messages=True),
                admin_role: base_view,
                me: base_view,
            }),
            ("VOICE", {
                everyone: discord.PermissionOverwrite(view_channel=True, connect=True, speak=True),
                muted_role: discord.PermissionOverwrite(view_channel=True, connect=False, speak=False),
                moderator_role: discord.PermissionOverwrite(view_channel=True, connect=True, speak=True, mute_members=True, move_members=True),
                admin_role: discord.PermissionOverwrite(view_channel=True, connect=True, speak=True),
                me: discord.PermissionOverwrite(view_channel=True, connect=True, speak=True),
            }),
        ]

        made_channels = 0
        reused_channels = 0
        for category_name, overwrites in layouts:
            category = await get_or_create_server_category(guild, category_name, overwrites)
            for channel_name, topic, kind in SERVER_LAYOUT[category_name]:
                existed = discord.utils.get(category.channels, name=channel_name)
                await create_server_layout_channel(guild, category, channel_name, topic, kind)
                if existed:
                    reused_channels += 1
                else:
                    made_channels += 1

        total_layout_channels = sum(len(channels) for channels in SERVER_LAYOUT.values())
        embed = discord.Embed(
            title="Server setup complete",
            description="Your main server layout is ready. Existing bot channels and bot roles were left untouched.",
            color=DARK
        )
        embed.add_field(name="Categories", value=str(len(SERVER_LAYOUT)), inline=True)
        embed.add_field(name="Channels", value=f"{total_layout_channels} total", inline=True)
        embed.add_field(name="Created / reused", value=f"{made_channels} created · {reused_channels} reused", inline=False)
        embed.add_field(name="Roles", value="Server Admin, Moderator, Developer, Member, Muted", inline=False)
        embed.add_field(name="Permissions", value="Read-only information, moderated chat, and restricted muted access.", inline=False)
        await interaction.followup.send(
            embed=footer(embed), ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none()
        )
    except Exception as exc:
        log.exception("Full server setup failed")
        await interaction.followup.send(f"Server setup couldn't finish: {str(exc)[:700]}", ephemeral=True)


@bot.tree.command(name="lvlsetup", description="Set up Stackroom chat leveling, level roles, and announcements.")
async def lvlsetup(interaction: discord.Interaction):
    if not interaction.guild or not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
        return await interaction.response.send_message("Admins only.", ephemeral=True)

    guild = interaction.guild
    me = guild.me
    if not me or not me.guild_permissions.manage_channels or not me.guild_permissions.manage_roles:
        return await interaction.response.send_message("I need Manage Channels and Manage Roles.", ephemeral=True)

    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        tier_roles = {}
        for name, threshold, colour, key in LEVEL_TIERS:
            role = discord.utils.get(guild.roles, name=name)
            if role:
                await role.edit(colour=colour, hoist=False, mentionable=False, reason="Stackroom leveling setup")
            else:
                role = await guild.create_role(
                    name=name, colour=colour, hoist=False, mentionable=False,
                    reason="Stackroom leveling setup"
                )
            tier_roles[key] = role

        if any(me.top_role <= role for role in tier_roles.values()):
            raise RuntimeError("Move my highest role above Newbie, Intermediate, Advanced, and Full Stacker, then run /lvlsetup again.")

        community = discord.utils.get(guild.categories, name="COMMUNITY")
        if community is None:
            community = await guild.create_category("COMMUNITY", reason="Stackroom leveling setup")

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(
                view_channel=True, read_message_history=True, send_messages=False,
                add_reactions=False, create_public_threads=False, create_private_threads=False
            ),
            me: discord.PermissionOverwrite(
                view_channel=True, read_message_history=True, send_messages=True, embed_links=True
            ),
        }
        moderator = discord.utils.get(guild.roles, name="Moderator")
        if moderator:
            overwrites[moderator] = discord.PermissionOverwrite(
                view_channel=True, read_message_history=True, send_messages=True,
                manage_messages=True, embed_links=True
            )

        channel = discord.utils.get(guild.text_channels, name="levels")
        if channel:
            await channel.edit(
                category=community, topic="Stackroom level-ups and member progression.",
                overwrites=overwrites, reason="Stackroom leveling setup"
            )
        else:
            channel = await guild.create_text_channel(
                "levels", category=community,
                topic="Stackroom level-ups and member progression.",
                overwrites=overwrites, reason="Stackroom leveling setup"
            )

        with db() as con:
            con.execute("""INSERT INTO leveling_settings VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET channel_id=excluded.channel_id,
                newbie_role_id=excluded.newbie_role_id,
                intermediate_role_id=excluded.intermediate_role_id,
                advanced_role_id=excluded.advanced_role_id,
                full_stacker_role_id=excluded.full_stacker_role_id""",
                (guild.id, channel.id, tier_roles["newbie_role_id"].id,
                 tier_roles["intermediate_role_id"].id, tier_roles["advanced_role_id"].id,
                 tier_roles["full_stacker_role_id"].id))

        saved_config = level_config(guild.id)
        with db() as con:
            known_members = con.execute(
                "SELECT user_id, level FROM member_levels WHERE guild_id=?", (guild.id,)
            ).fetchall()
        for user_id, saved_level in known_members:
            member = guild.get_member(user_id)
            if member and saved_level > 0:
                await sync_level_role(member, saved_config, saved_level)

        embed = discord.Embed(
            title="Leveling is active",
            description="Chat activity now earns XP. Level-ups and role promotions are posted in this channel.",
            color=DARK
        )
        embed.add_field(name="XP", value="15–25 XP per message, with a 60-second cooldown per member.", inline=False)
        embed.add_field(name="Rank progression", value="Newbie · Level 1\nIntermediate · Level 5\nAdvanced · Level 10\nFull Stacker · Level 20", inline=False)
        embed.add_field(name="Commands", value="/rank · /leaderboard", inline=False)
        await interaction.followup.send(
            embed=footer(embed), ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none()
        )
    except Exception as exc:
        log.exception("Leveling setup failed")
        await interaction.followup.send(f"Leveling setup couldn't finish: {str(exc)[:700]}", ephemeral=True)


@bot.tree.command(name="rank", description="View your Stackroom level and XP progress.")
async def rank(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("Use this command in the server.", ephemeral=True)
    if not level_config(interaction.guild.id):
        return await interaction.response.send_message("An admin needs to run /lvlsetup first.", ephemeral=True)

    xp, level = get_member_level(interaction.guild.id, interaction.user.id)
    current_floor = xp_required(level)
    next_floor = xp_required(level + 1)
    earned = max(0, xp - current_floor)
    needed = max(1, next_floor - current_floor)
    progress = min(1.0, earned / needed)
    filled = round(progress * 12)
    bar = "█" * filled + "—" * (12 - filled)

    embed = discord.Embed(
        title=f"{interaction.user.display_name}'s Stackroom rank",
        color=DARK
    )
    embed.set_thumbnail(url=interaction.user.display_avatar.url)
    embed.add_field(name="Level", value=str(level), inline=True)
    embed.add_field(name="Total XP", value=f"{xp:,}", inline=True)
    embed.add_field(name="Next level", value=f"{next_floor - xp:,} XP to go", inline=True)
    embed.add_field(name="Progress", value=f"{bar}\n{earned:,} / {needed:,} XP", inline=False)
    await interaction.response.send_message(embed=footer(embed), ephemeral=True)


@bot.tree.command(name="leaderboard", description="Show the top Stackroom members by level and XP.")
async def leaderboard(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("Use this command in the server.", ephemeral=True)
    if not level_config(interaction.guild.id):
        return await interaction.response.send_message("An admin needs to run /lvlsetup first.", ephemeral=True)

    with db() as con:
        rows = con.execute(
            "SELECT user_id, level, xp FROM member_levels WHERE guild_id=? ORDER BY xp DESC LIMIT 10",
            (interaction.guild.id,)
        ).fetchall()
    if not rows:
        return await interaction.response.send_message("No members have earned XP yet.", ephemeral=True)

    lines = [
        f"{index}. <@{user_id}> — Level {level} · {xp:,} XP"
        for index, (user_id, level, xp) in enumerate(rows, start=1)
    ]
    embed = discord.Embed(title="Stackroom leaderboard", description="\n".join(lines), color=DARK)
    await interaction.response.send_message(
        embed=footer(embed), allowed_mentions=discord.AllowedMentions.none()
    )



@bot.tree.command(name="submit", description="Submit a Git repository for review.")
@app_commands.describe(git_url="HTTPS link to your Git repository")
async def submit(interaction: discord.Interaction, git_url: str):
    if not interaction.guild:
        return await interaction.response.send_message("Use this command in the server.", ephemeral=True)
    config = settings(interaction.guild.id)
    if not config:
        return await interaction.response.send_message("Run /setup first.", ephemeral=True)
    parsed = parse_repo_url(git_url)
    if not parsed:
        return await interaction.response.send_message("Send a valid HTTPS Git repository URL.", ephemeral=True)
    url, repo = parsed
    with db() as con:
        exists = con.execute("SELECT status FROM project_submissions WHERE guild_id=? AND user_id=? AND url=? AND status IN ('pending','processing','accepted')",
                             (interaction.guild.id, interaction.user.id, url)).fetchone()
    if exists:
        message = "This repository is already accepted." if exists[0] == "accepted" else "This repository is already in review."
        return await interaction.response.send_message(message, ephemeral=True)

    await interaction.response.defer(ephemeral=True, thinking=True)
    submission_id = uuid.uuid4().hex
    created = datetime.now(timezone.utc).isoformat()
    with db() as con:
        con.execute("""INSERT INTO project_submissions VALUES (?, ?, ?, ?, ?, 'pending', ?, NULL, ?, NULL, ?)""",
                    (submission_id, interaction.guild.id, interaction.user.id, url, repo,
                     config["submission_id"], config["showcase_id"], created))
    row = get_submission(submission_id)
    try:
        channel = interaction.guild.get_channel(config["submission_id"]) or await interaction.guild.fetch_channel(config["submission_id"])
        if not isinstance(channel, discord.TextChannel):
            raise RuntimeError("Review channel unavailable.")
        view = ReviewView(bot, submission_id)
        message = await channel.send(embed=review_embed(row), view=view, allowed_mentions=discord.AllowedMentions.none())
        with db() as con:
            con.execute("UPDATE project_submissions SET review_message_id=? WHERE id=?", (message.id, submission_id))
        bot.add_view(view, message_id=message.id)
        await interaction.followup.send("Submitted for review.", ephemeral=True)
    except Exception:
        with db() as con:
            con.execute("DELETE FROM project_submissions WHERE id=?", (submission_id,))
        log.exception("Submission failed")
        await interaction.followup.send("Submission failed. Contact a moderator.", ephemeral=True)


@bot.event
async def on_message(message: discord.Message):
    if not message.guild or message.author.bot or message.webhook_id:
        return
    if not isinstance(message.author, discord.Member):
        return

    config = level_config(message.guild.id)
    if not config or message.channel.id == config["channel_id"]:
        return

    now = time.time()
    with db() as con:
        row = con.execute(
            "SELECT xp, level, last_xp_at FROM member_levels WHERE guild_id=? AND user_id=?",
            (message.guild.id, message.author.id)
        ).fetchone()
        old_xp, old_level, last_xp_at = row if row else (0, 0, 0.0)
        if now - last_xp_at < XP_COOLDOWN_SECONDS:
            return

        gained = random.randint(XP_MIN_PER_MESSAGE, XP_MAX_PER_MESSAGE)
        new_xp = old_xp + gained
        new_level = level_from_xp(new_xp)
        con.execute("""INSERT INTO member_levels (guild_id, user_id, xp, level, last_xp_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
            xp=excluded.xp, level=excluded.level, last_xp_at=excluded.last_xp_at""",
            (message.guild.id, message.author.id, new_xp, new_level, now)
        )

    if new_level <= old_level:
        return

    try:
        promoted_role = await sync_level_role(message.author, config, new_level)
        channel = message.guild.get_channel(config["channel_id"])
        if channel is None:
            channel = await message.guild.fetch_channel(config["channel_id"])
        if not isinstance(channel, discord.TextChannel):
            return

        embed = discord.Embed(
            title="Level up",
            description=f"{message.author.mention} reached **Level {new_level}**.",
            color=DARK
        )
        embed.set_thumbnail(url=message.author.display_avatar.url)
        embed.add_field(name="Total XP", value=f"{new_xp:,}", inline=True)
        if promoted_role:
            embed.add_field(name="Stackroom rank", value=promoted_role.name, inline=True)
        embed.add_field(name="Next level", value=f"{xp_required(new_level + 1) - new_xp:,} XP remaining", inline=True)
        await channel.send(
            embed=footer(embed), allowed_mentions=discord.AllowedMentions.none()
        )
    except Exception:
        log.exception("Could not announce level-up for member %s", message.author.id)



@bot.event
async def on_ready():
    log.info("Logged in as %s", bot.user)


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("DISCORD_TOKEN is missing. Add it to .env.")
    bot.run(TOKEN)
