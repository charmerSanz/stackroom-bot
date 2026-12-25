from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from ..embeds import make_embed
from ..readme_preview import get_readme_excerpt
from ..validation import parse_git_repository_url

log = logging.getLogger("stackroom.projects")


def _message_nonce(submission_id: str, purpose: str) -> int:
    """Return a stable, purpose-specific nonce for Discord's short-term deduplication."""
    import hashlib

    digest = hashlib.sha256(
        f"stackroom:{purpose}:{submission_id}".encode("utf-8")
    ).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=False)


def _review_embed(row: dict[str, Any]) -> discord.Embed:
    created = datetime.fromisoformat(row["created_at"])
    embed = make_embed(
        "Project submission",
        f"**[{discord.utils.escape_markdown(row['repo'])}]({row['url']})**",
    )
    embed.timestamp = created
    embed.add_field(name="Submitted by", value=f"<@{row['user_id']}>", inline=True)
    embed.add_field(name="Status", value=row["status"].title(), inline=True)
    if row.get("reviewer_id"):
        embed.add_field(name="Reviewed by", value=f"<@{row['reviewer_id']}>", inline=True)
    return embed


def _showcase_embed(
    row: dict[str, Any],
    reviewer_id: int,
    readme_excerpt: str | None = None,
) -> discord.Embed:
    embed = discord.Embed(
        title=discord.utils.escape_markdown(row["repo"])[:256],
        url=row["url"],
        description=f"[Open repository]({row['url']})",
        color=0x20242B,
    )
    embed.set_footer(text="cps's pet")
    embed.add_field(name="Submitted by", value=f"<@{row['user_id']}>", inline=True)
    embed.add_field(name="Reviewed by", value=f"<@{reviewer_id}>", inline=True)
    if readme_excerpt:
        embed.add_field(name="From README.md", value=readme_excerpt[:1024], inline=False)
    else:
        embed.add_field(
            name="Repository notes",
            value="No readable README.md was found in the repository's default branch.",
            inline=False,
        )
    embed.timestamp = datetime.fromisoformat(row["created_at"])
    return embed


def _can_review(member: discord.Member, reviewer_role_id: int) -> bool:
    permissions = member.guild_permissions
    return (
        permissions.administrator
        or permissions.manage_guild
        or permissions.manage_messages
        or any(role.id == reviewer_role_id for role in member.roles)
    )


class ReviewView(discord.ui.View):
    def __init__(self, cog: "Projects", submission_id: str) -> None:
        super().__init__(timeout=None)
        self.cog = cog
        self.submission_id = submission_id

        accept_button = discord.ui.Button(
            label="Accept",
            style=discord.ButtonStyle.secondary,
            custom_id=f"stackroom:accept:{submission_id}",
        )
        reject_button = discord.ui.Button(
            label="Reject",
            style=discord.ButtonStyle.secondary,
            custom_id=f"stackroom:reject:{submission_id}",
        )
        accept_button.callback = self.accept
        reject_button.callback = self.reject
        self.add_item(accept_button)
        self.add_item(reject_button)

    async def accept(self, interaction: discord.Interaction) -> None:
        await self.cog.review_submission(interaction, self.submission_id, accept=True)

    async def reject(self, interaction: discord.Interaction) -> None:
        await self.cog.review_submission(interaction, self.submission_id, accept=False)


class Projects(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._views_restored = False

    async def restore_views(self, *, force: bool = False) -> None:
        if self._views_restored and not force:
            return

        rows = await self.bot.database.pending_reviews()
        for row in rows:
            guild = self.bot.get_guild(row["guild_id"])
            if guild is None:
                continue
            channel = guild.get_channel(row["review_channel_id"])
            if channel is None:
                try:
                    channel = await guild.fetch_channel(row["review_channel_id"])
                except discord.HTTPException:
                    log.exception("Could not resolve review queue for submission %s", row["id"])
                    continue
            if not isinstance(channel, discord.TextChannel):
                continue

            view = ReviewView(self, row["id"])
            message_id = row.get("review_message_id")
            if message_id:
                try:
                    await channel.fetch_message(message_id)
                except discord.NotFound:
                    await self.bot.database.clear_review_message(row["id"])
                    message_id = None
                except discord.HTTPException:
                    log.exception("Could not verify review message for submission %s", row["id"])
                    continue

            if message_id:
                self.bot.add_view(view, message_id=message_id)
                continue

            try:
                message = await channel.send(
                    embed=_review_embed(row),
                    view=view,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                await self.bot.database.set_review_message(row["id"], message.id)
                self.bot.add_view(view, message_id=message.id)
            except discord.HTTPException:
                log.exception("Could not restore review message for submission %s", row["id"])

        self._views_restored = True

    async def review_submission(
        self,
        interaction: discord.Interaction,
        submission_id: str,
        *,
        accept: bool,
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message(
                "Use these controls inside the server.", ephemeral=True
            )

        settings = await self.bot.database.get_project_settings(interaction.guild.id)
        if settings is None or not _can_review(interaction.user, settings["reviewer_id"]):
            return await interaction.response.send_message(
                "You do not have permission to review projects.", ephemeral=True
            )

        await interaction.response.defer(ephemeral=True, thinking=True)
        row = await self.bot.database.claim_submission(submission_id, interaction.user.id)
        if row is None:
            return await interaction.followup.send(
                "This submission is no longer pending.", ephemeral=True
            )

        if not accept:
            completed = await self.bot.database.complete_submission(
                submission_id, "rejected", interaction.user.id
            )
            if not completed:
                await self.bot.database.release_submission(submission_id)
                return await interaction.followup.send(
                    "The review could not be saved. Try again.", ephemeral=True
                )
            updated = await self.bot.database.get_submission(submission_id)
            if interaction.message and updated:
                try:
                    await interaction.message.edit(embed=_review_embed(updated), view=None)
                except discord.HTTPException:
                    log.exception("Rejected submission saved but review card could not be updated")
            return await interaction.followup.send("Project rejected.", ephemeral=True)

        showcase = interaction.guild.get_channel(row["showcase_channel_id"])
        if showcase is None:
            try:
                showcase = await interaction.guild.fetch_channel(row["showcase_channel_id"])
            except discord.HTTPException:
                await self.bot.database.release_submission(submission_id)
                return await interaction.followup.send(
                    "The showcase channel is unavailable. Run /setup and try again.",
                    ephemeral=True,
                )
        if not isinstance(showcase, discord.TextChannel):
            await self.bot.database.release_submission(submission_id)
            return await interaction.followup.send(
                "The showcase channel is not a text channel. Run /setup and try again.",
                ephemeral=True,
            )

        post: discord.Message | None = None
        try:
            # README retrieval is best-effort; a missing README must not block acceptance.
            readme_excerpt = await get_readme_excerpt(row["url"])
            post = await showcase.send(
                embed=_showcase_embed(row, interaction.user.id, readme_excerpt),
                nonce=_message_nonce(submission_id, "showcase"),
                allowed_mentions=discord.AllowedMentions.none(),
            )
            completed = await self.bot.database.complete_submission(
                submission_id, "accepted", interaction.user.id, post.id
            )
            if not completed:
                await post.delete()
                await self.bot.database.release_submission(submission_id)
                return await interaction.followup.send(
                    "The review could not be saved. The showcase post was rolled back.",
                    ephemeral=True,
                )
        except discord.NotFound as exc:
            await self.bot.database.release_submission(submission_id)
            log.error(
                "Discord returned NotFound while publishing submission %s "
                "(guild=%s, showcase_channel=%s, http_status=%s, api_code=%s). "
                "The submission remains pending.",
                submission_id,
                interaction.guild.id,
                showcase.id,
                exc.status,
                exc.code,
                exc_info=True,
            )
            return await interaction.followup.send(
                "Discord could not resolve the showcase message request. "
                "The submission is still pending; check the bot log for the channel and API error details.",
                ephemeral=True,
            )
        except discord.Forbidden:
            await self.bot.database.release_submission(submission_id)
            log.exception(
                "Missing permission to publish submission %s in channel %s",
                submission_id,
                showcase.id,
            )
            return await interaction.followup.send(
                "I can't send messages or embeds in the showcase channel. "
                "Check its channel permissions and run /setup again.",
                ephemeral=True,
            )
        except Exception:
            if post is not None:
                try:
                    await post.delete()
                except discord.HTTPException:
                    log.exception("Could not roll back an unpublished project post")
            await self.bot.database.release_submission(submission_id)
            log.exception("Could not accept submission %s", submission_id)
            return await interaction.followup.send(
                "The project could not be published. It remains pending.",
                ephemeral=True,
            )

        contributor = interaction.guild.get_role(settings["contributor_id"])
        submitter = interaction.guild.get_member(row["user_id"])
        if submitter is None:
            try:
                submitter = await interaction.guild.fetch_member(row["user_id"])
            except discord.HTTPException:
                submitter = None
        if contributor and submitter:
            try:
                await submitter.add_roles(
                    contributor, reason="Project accepted in Stackroom"
                )
            except discord.HTTPException:
                log.exception("Project was published but contributor role could not be assigned")

        updated = await self.bot.database.get_submission(submission_id)
        if interaction.message and updated:
            try:
                await interaction.message.edit(embed=_review_embed(updated), view=None)
            except discord.HTTPException:
                log.exception("Accepted project saved but review card could not be updated")

        await interaction.followup.send(
            f"Project accepted and published in {showcase.mention}.",
            ephemeral=True,
        )

    @app_commands.command(
        name="submit",
        description="Submit a public GitHub, GitLab, Bitbucket, or Codeberg repository.",
    )
    @app_commands.describe(git_url="HTTPS URL to the repository root.")
    @app_commands.checks.cooldown(1, 15.0, key=lambda interaction: (interaction.guild_id, interaction.user.id))
    async def submit(self, interaction: discord.Interaction, git_url: str) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Use this command in the server.", ephemeral=True
            )

        settings = await self.bot.database.get_project_settings(interaction.guild.id)
        if settings is None:
            return await interaction.response.send_message(
                "Project submissions are not configured. Ask an admin to run /setup.",
                ephemeral=True,
            )

        parsed = parse_git_repository_url(git_url)
        if parsed is None:
            return await interaction.response.send_message(
                "Use a valid HTTPS repository URL from GitHub, GitLab, Bitbucket, or Codeberg.",
                ephemeral=True,
            )
        url, repository = parsed

        await interaction.response.defer(ephemeral=True, thinking=True)
        submission_id = uuid.uuid4().hex
        row, error = await self.bot.database.create_submission(
            submission_id=submission_id,
            guild_id=interaction.guild.id,
            user_id=interaction.user.id,
            url=url,
            repo=repository,
            review_channel_id=settings["submission_id"],
            showcase_channel_id=settings["showcase_id"],
        )
        if error == "duplicate":
            return await interaction.followup.send(
                "That repository is already pending or has been accepted.",
                ephemeral=True,
            )
        if error == "rate_limited":
            return await interaction.followup.send(
                "You have reached the limit of three submissions per hour.",
                ephemeral=True,
            )
        if row is None:
            return await interaction.followup.send(
                "The submission could not be saved. Try again later.",
                ephemeral=True,
            )

        review_channel = interaction.guild.get_channel(settings["submission_id"])
        if review_channel is None:
            try:
                review_channel = await interaction.guild.fetch_channel(settings["submission_id"])
            except discord.HTTPException:
                await self.bot.database.delete_submission(submission_id)
                return await interaction.followup.send(
                    "The review channel is unavailable. Ask an admin to run /setup.",
                    ephemeral=True,
                )
        if not isinstance(review_channel, discord.TextChannel):
            await self.bot.database.delete_submission(submission_id)
            return await interaction.followup.send(
                "The review queue is not a text channel. Ask an admin to run /setup.",
                ephemeral=True,
            )

        view = ReviewView(self, submission_id)
        try:
            review_message = await review_channel.send(
                embed=_review_embed(row),
                view=view,
                nonce=_message_nonce(submission_id, "review"),
                allowed_mentions=discord.AllowedMentions.none(),
            )
            await self.bot.database.set_review_message(submission_id, review_message.id)
            self.bot.add_view(view, message_id=review_message.id)
        except discord.HTTPException:
            await self.bot.database.delete_submission(submission_id)
            log.exception("Could not create project review card")
            return await interaction.followup.send(
                "The review card could not be created. Your submission was not queued.",
                ephemeral=True,
            )

        await interaction.followup.send(
            f"Submitted for review in {review_channel.mention}.",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Projects(bot))
