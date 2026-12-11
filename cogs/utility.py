"""General utility slash commands for Axiom."""

from __future__ import annotations

import logging
import platform
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from util.discord_ui import (
    AXIOM_OPS_FOOTER,
    AxiomColor,
    make_embed,
)

if TYPE_CHECKING:
    from bot.client import AxiomBot

log = logging.getLogger("axiom.cogs.utility")

_START_TIME = time.monotonic()


_HELP_TOPICS = {
    "alerts": ("Coverage and alerts", "Find a volunteer with `response: coverage`.", (
        ("Start a request", (
            ("alert send", "Ask who can cover or request an acknowledgement"),
        )),
        ("Manage a request", (
            ("alert replies", "See who replied and open the original alert"),
            ("alert remind", "Remind only those who still owe a reply"),
            ("alert close", "Confirm coverage or close unfilled"),
        )),
    )),
    "sessions": ("Pingbomb and ghost pings", "Start a session you can pause or stop.", (
        ("Run a session", (
            ("pingbomb start", "Start a session with pause and stop buttons"),
            ("pingbomb status", "Check progress or remaining cooldown"),
        )),
        ("Send disappearing pings", (
            ("ghostping single", "Ping one member"),
            ("ghostping group", "Ping several members"),
        )),
        ("Schedule a session", (
            ("schedule add", "Set up a session for later"),
            ("schedule list", "See upcoming sessions"),
            ("schedule cancel", "Cancel a scheduled session"),
        )),
    )),
    "health": ("Bot health", "Check uptime and Discord latency.", (
        ("Check Axiom", (
            ("status", "See latency, uptime, and active sessions privately"),
        )),
    )),
    "settings": ("Server settings", "Review allowed channels and ping limits.", (
        ("Channels and limits", (
            ("settings show", "See the current setup"),
            ("settings allow", "Allow Axiom in a channel"),
            ("settings disallow", "Remove a channel from the allowlist"),
            ("settings limits", "Set count, interval, or cooldown"),
        )),
        ("Service controls", (
            ("settings toggle", "Enable or disable alerts and ping sessions"),
            ("settings reset", "Restore defaults"),
        )),
    )),
    "admin": ("Session admin", "Review running sessions and cooldowns.", (
        ("Active sessions", (
            ("admin sessions", "See all active sessions"),
            ("admin stop", "Stop one member's session"),
            ("admin stop-all", "Stop every session in this server"),
        )),
        ("Cooldowns", (
            ("admin clear-cooldown", "Clear one member's cooldown"),
            ("admin clear-all-cooldowns", "Clear all cooldowns in this server"),
        )),
    )),
}

_HELP_CHOICES = [
    app_commands.Choice(name="Start here", value="start"),
    *(app_commands.Choice(name=title, value=key) for key, (title, _, _) in _HELP_TOPICS.items()),
]


def _command_reference(name: str, command_ids: Mapping[str, int]) -> str:
    command_id = command_ids.get(name.split(" ", 1)[0])
    return f"</{name}:{command_id}>" if command_id is not None else f"`/{name}`"


def _help_embed(topic: str, command_ids: Mapping[str, int]) -> discord.Embed:
    if topic == "start":
        embed = make_embed(
            "Axiom Help",
            "Select a command to open it in chat, or browse a topic privately.",
        )
        for title, summary, sections in _HELP_TOPICS.values():
            _, entries = sections[0]
            first_command, _ = entries[0]
            embed.add_field(
                name=title, value=f"{_command_reference(first_command, command_ids)}\n{summary}", inline=True,
            )
        return embed

    title, _, sections = _HELP_TOPICS[topic]
    description = "Requires Manage Server permission." if topic in {"settings", "admin"} else None
    embed = make_embed(title, description)
    for name, entries in sections:
        embed.add_field(
            name=name,
            value="\n".join(f"{_command_reference(command, command_ids)}\n{detail}" for command, detail in entries),
            inline=False,
        )
    return embed


class HelpTopicsView(discord.ui.View):
    def __init__(self, cog: UtilityCog) -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.select(
        custom_id="axiom:help:topic",
        placeholder="Browse help topics",
        options=[
            discord.SelectOption(label=title, value=key, description=summary.replace("`", ""))
            for key, (title, summary, _) in _HELP_TOPICS.items()
        ],
    )
    async def show_topic(self, interaction: discord.Interaction, menu: discord.ui.Select) -> None:
        await interaction.response.send_message(
            embed=self.cog.help_embed(menu.values[0], interaction.guild_id), ephemeral=True,
        )


def _duration_parts(seconds: int) -> str:
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if secs or not parts:
        parts.append(f"{secs}s")
    return " ".join(parts)


class UtilityCog(commands.Cog, name="Utility"):
    """General utility commands available to all users."""

    def __init__(self, bot: AxiomBot) -> None:
        self.bot = bot
        self.help_topics = HelpTopicsView(self)

    async def cog_load(self) -> None:
        self.bot.add_view(self.help_topics)

    async def cog_unload(self) -> None:
        self.help_topics.stop()

    def help_embed(self, topic: str, guild_id: int | None) -> discord.Embed:
        scope = self.bot.synced_command_guild_id
        command_ids = self.bot.synced_command_ids if scope is None or scope == guild_id else {}
        return _help_embed(topic, command_ids)

    @app_commands.command(name="status", description="View Axiom's runtime status.")
    @app_commands.guild_only()
    async def status(self, interaction: discord.Interaction) -> None:
        from core.cooldown_manager import cooldown_manager
        from core.session_manager import session_manager

        uptime_s = int(time.monotonic() - _START_TIME)
        active_sessions = len([
            sess for sess in session_manager.active_sessions()
            if sess.guild_id == interaction.guild_id
        ])
        active_cooldowns = len([
            (key, _) for (key, _) in cooldown_manager.all_active()
            if key[0] == interaction.guild_id
        ])

        embed = make_embed(
            "Runtime Status",
            "Local bot runtime and current guild workload.",
            colour=AxiomColor.PRIMARY,
            footer=AXIOM_OPS_FOOTER,
        )
        embed.add_field(name="Uptime", value=_duration_parts(uptime_s), inline=True)
        embed.add_field(name="Latency", value=f"{round(self.bot.latency * 1000)}ms", inline=True)
        embed.add_field(name="Guilds", value=str(len(self.bot.guilds)), inline=True)
        embed.add_field(name="Active Sessions", value=str(active_sessions), inline=True)
        embed.add_field(name="Active Cooldowns", value=str(active_cooldowns), inline=True)
        embed.add_field(name="Python", value=platform.python_version(), inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="help", description="Open Axiom's command guide.")
    @app_commands.describe(category="Jump to a topic, or open the interactive quick start.")
    @app_commands.choices(category=_HELP_CHOICES)
    async def help_command(
        self,
        interaction: discord.Interaction,
        category: app_commands.Choice[str] | None = None,
    ) -> None:
        topic = category.value if category else "start"
        await interaction.response.send_message(
            embed=self.help_embed(topic, interaction.guild_id),
            view=self.help_topics,
            ephemeral=False,
        )


async def setup(bot: AxiomBot) -> None:
    await bot.add_cog(UtilityCog(bot))
