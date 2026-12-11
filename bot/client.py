"""
bot/client.py — Axiom's discord.ext.commands.Bot subclass.
Handles intent setup, cog loading, and slash command tree sync.
"""

import asyncio
import logging

import discord
from discord.ext import commands

from bot.loader import load_all_cogs
from config import CONFIG
from services.operational_events import OperationalEventType, operational_event_recorder

log = logging.getLogger("axiom.client")


class AxiomBot(commands.Bot):
    def __init__(self, discord_ready: asyncio.Event | None = None) -> None:
        self.discord_ready = discord_ready if discord_ready is not None else asyncio.Event()
        self.synced_command_ids: dict[str, int] = {}
        self.synced_command_guild_id: int | None = None
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True

        super().__init__(
            command_prefix="!",          # Fallback prefix (slash commands are primary)
            intents=intents,
            help_command=None,           # Slash-only; suppress default help
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def setup_hook(self) -> None:
        """Called once by discord.py after login, before on_ready."""
        await load_all_cogs(self)

        if CONFIG.dev_guild_id:
            guild = discord.Object(id=CONFIG.dev_guild_id)

            if CONFIG.clear_global_commands_on_dev_sync:
                self.tree.clear_commands(guild=None)
                await self.tree.sync()
                log.warning(
                    "Cleared global slash commands before dev guild sync. "
                    "Set CLEAR_GLOBAL_COMMANDS_ON_DEV_SYNC=false after duplicates disappear."
                )

            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            self.synced_command_guild_id = guild.id
            log.info("Slash commands synced to dev guild %s", CONFIG.dev_guild_id)
        else:
            synced = await self.tree.sync()
            self.synced_command_guild_id = None
            log.info("Slash commands synced globally")
        self.synced_command_ids = {command.name: command.id for command in synced}

    async def on_ready(self) -> None:
        self.discord_ready.set()
        log.info(
            "Axiom ready | logged in as %s (ID: %s) | guilds: %d",
            self.user,
            self.user.id,
            len(self.guilds),
        )
        operational_event_recorder.record(
            event_type=OperationalEventType.BOT_LIFECYCLE,
            source="discord_client",
            metadata={
                "state": "ready",
                "bot_user_id": self.user.id,
                "guild_count": len(self.guilds),
            },
        )
        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.watching,
                name="/help | Axiom",
            )
        )

    async def on_disconnect(self) -> None:
        self.discord_ready.clear()

    async def on_resumed(self) -> None:
        if self.is_ready():
            self.discord_ready.set()

    async def on_guild_join(self, guild: discord.Guild) -> None:
        log.info("Joined guild: %s (ID: %s)", guild.name, guild.id)
        operational_event_recorder.record(
            event_type=OperationalEventType.GUILD_JOINED,
            source="discord_client",
            guild_id=guild.id,
            metadata={"guild_name": guild.name, "member_count": guild.member_count},
        )

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        log.info("Removed from guild: %s (ID: %s)", guild.name, guild.id)
        operational_event_recorder.record(
            event_type=OperationalEventType.GUILD_REMOVED,
            source="discord_client",
            guild_id=guild.id,
            metadata={"guild_name": guild.name},
        )
