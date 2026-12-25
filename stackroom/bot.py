from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from .config import Settings
from .database import Database

log = logging.getLogger("stackroom")


class StackroomBot(commands.Bot):
    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        intents.messages = True

        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        self.settings = settings
        self.database = Database(settings.database_path)
        self._project_views_restored = False
        self.tree.on_error = self._handle_app_command_error

    async def setup_hook(self) -> None:
        await self.database.open()

        extensions = (
            "stackroom.cogs.general",
            "stackroom.cogs.server",
            "stackroom.cogs.projects",
            "stackroom.cogs.leveling",
        )
        for extension in extensions:
            await self.load_extension(extension)
            log.info("Loaded extension: %s", extension)

        if self.settings.guild_id:
            guild = discord.Object(id=self.settings.guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info(
                "Synced %s application commands to guild %s",
                len(synced),
                self.settings.guild_id,
            )
        else:
            synced = await self.tree.sync()
            log.info("Synced %s global application commands", len(synced))

    async def close(self) -> None:
        try:
            await super().close()
        finally:
            await self.database.close()

    async def on_ready(self) -> None:
        if self.user:
            log.info("Ready as %s (%s)", self.user, self.user.id)

        if not self._project_views_restored:
            projects = self.get_cog("Projects")
            if projects is not None:
                await projects.restore_views()
                self._project_views_restored = True

    async def _handle_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        original = error.original if isinstance(error, app_commands.CommandInvokeError) else error

        if isinstance(original, app_commands.MissingPermissions):
            message = "You don't have permission to use this command."
        elif isinstance(original, app_commands.BotMissingPermissions):
            message = "I'm missing a permission required for that action."
        elif isinstance(original, app_commands.CommandOnCooldown):
            message = f"Try again in {original.retry_after:.1f} seconds."
        elif isinstance(original, app_commands.CheckFailure):
            message = "You can't use this command here."
        else:
            message = "Something went wrong. The error has been logged."
            log.error(
                "Application command failed: %s",
                interaction.command.qualified_name if interaction.command else "unknown",
                exc_info=(type(original), original, original.__traceback__),
            )

        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException:
            log.exception("Could not send application command error response")


async def setup(bot: commands.Bot) -> None:
    raise RuntimeError("StackroomBot is the application entry point, not a loadable extension.")
