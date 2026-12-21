from __future__ import annotations

import datetime as dt
from typing import Any
import itertools

import discord
from discord import app_commands
from discord.ext import commands
from discord.ext import tasks

from .config import Settings
from .embeds import access_denied_embed
from .history import MessageHistory
from .logging_setup import get_logger
from .message_types import MessageTypeRegistry
from .permissions import is_operator
from .templates import TemplateStore

log = get_logger("bot")


class QVIBot(commands.Bot):
    def __init__(
        self,
        settings: Settings,
        app_config: dict[str, Any],
        registry: MessageTypeRegistry,
        history: MessageHistory,
    ) -> None:
        # Slash commands do not require privileged intents.
        intents = discord.Intents.default()
        super().__init__(command_prefix="qvi!", intents=intents)

        self.settings = settings
        self.app_config = app_config
        self.registry = registry
        self.templates = TemplateStore(app_config)
        self.history = history
        self.start_time: dt.datetime | None = None

        # Centralised permission gate + error handler for all tree commands.
        self.tree.interaction_check = self._interaction_check
        self.tree.on_error = self._on_tree_error

    async def on_ready(self) -> None:
        self.start_time = discord.utils.utcnow()
        #log.info("Logged in as %s (ID %s)", self.user, self.user.id)
        log.info("Serving %d guild(s)", len(self.guilds))
        await self._sync_commands()

        activities = [
            discord.Game(name="Playing with reality parameters"),   
            discord.Activity(type=discord.ActivityType.watching, name="Watching active subjects"),
            discord.Game(name="Playing with End corruption"),
            discord.Activity(type=discord.ActivityType.watching, name="Watching LYR-102"),
            discord.Activity(type=discord.ActivityType.competing, name="Competing the inevitable"),
            discord.Activity(type=discord.ActivityType.watching, name="Watching LYR-001"),
            discord.Activity(type=discord.ActivityType.listening, name="Listening to the void"),
        ]

        activity_cycle = itertools.cycle(activities)

        @tasks.loop(seconds=45)
        async def rotate_presence():
            activity = next(activity_cycle)

            await self.change_presence(
                activity=activity,
                status=discord.Status.online
            )

        if not rotate_presence.is_running():
            rotate_presence.start()        

        @rotate_presence.before_loop
        async def before_rotate_presence():
            await self.wait_until_ready()

    async def close(self) -> None:
        await self.history.close()
        await super().close()

    async def _sync_commands(self) -> None:
        if self.settings.guild_ids:
            for gid in self.settings.guild_ids:
                guild = discord.Object(id=gid)
                self.tree.copy_global_to(guild=guild)
                try:
                    synced = await self.tree.sync(guild=guild)
                    log.info("Synced %d command(s) to guild %s", len(synced), gid)
                except discord.HTTPException as exc:
                    log.error("Sync to guild %s failed: %s", gid, exc)
        else:
            try:
                synced = await self.tree.sync()
                log.info("Synced %d command(s) globally", len(synced))
            except discord.HTTPException as exc:
                log.error("Global sync failed: %s", exc)

    async def _interaction_check(self, interaction: discord.Interaction) -> bool:
        allowed = is_operator(interaction, self.settings)
        if not allowed:
            log.warning(
                "ACCESS DENIED for %s (id=%s) -> %s",
                interaction.user, interaction.user.id,
                interaction.command.qualified_name if interaction.command else "?",
            )
        return allowed

    async def _on_tree_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        async def reply(**kwargs: Any) -> None:
            if interaction.response.is_done():
                await interaction.followup.send(ephemeral=True, **kwargs)
            else:
                await interaction.response.send_message(ephemeral=True, **kwargs)

        if isinstance(error, app_commands.CheckFailure):
            await reply(embed=access_denied_embed(str(interaction.user)))
            return

        if isinstance(error, app_commands.CommandInvokeError):
            original = error.original
            log.error(
                "Command %r raised: %s",
                interaction.command.qualified_name if interaction.command else "?",
                original,
                exc_info=original,
            )
            await reply(
                content="⚠ Internal error while processing the command. "
                        "Details have been written to the log."
            )
            return

        log.error("Command error: %s", error)
        await reply(content=f"⚠ Command error: {error}")
