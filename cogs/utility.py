"""General utility slash commands for Axiom."""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from util.discord_ui import make_embed

if TYPE_CHECKING:
    from bot.client import AxiomBot

log = logging.getLogger("axiom.cogs.utility")

_START_TIME = time.monotonic()


_HELP_TOPICS = {
    "alerts": ("Alerts", "Find shift coverage or ask for a reply.", (
        ("Send and follow up", (
            ("alert send", "Set `response` to `coverage` to find a volunteer."),
            ("alert replies", "See who replied and jump to the alert."),
            ("alert remind", "Remind people who haven’t replied."),
            ("alert close", "Confirm a volunteer or close unfilled."),
        )),
    )),
    "sessions": ("Pingbomb", "Run a session or send a ghost ping.", (
        ("Ping sessions", (
            ("pingbomb start", "Start a session you can pause or stop."),
            ("pingbomb status", "Check progress or cooldown."),
        )),
        ("Ghost pings", (
            ("ghostping single", "Send a disappearing ping to one member."),
            ("ghostping group", "Send disappearing pings to several members."),
        )),
        ("Scheduled pings", (
            ("schedule add", "Pick a time to start."),
            ("schedule list", "See what’s scheduled."),
            ("schedule cancel", "Cancel a scheduled session."),
        )),
    )),
    "health": ("Bot status", "See uptime and response time.", (
        ("Check Axiom", (
            ("status", "Check uptime, latency, and active sessions."),
        )),
    )),
    "settings": ("Setup", "Choose channels and ping limits.", (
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
    "admin": ("Session admin", "Stop sessions or clear cooldowns.", (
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
        embed = make_embed("Axiom Help", "Click a command to open it. Pick a topic for private help.")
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
    def __init__(self, cog: UtilityCog, *, private: bool = False) -> None:
        super().__init__(timeout=900 if private else None)
        self.cog = cog
        self.private = private

    @discord.ui.select(
        custom_id="axiom:help:topic",
        placeholder="Choose a topic",
        options=[
            discord.SelectOption(label=title, value=key, description=summary)
            for key, (title, summary, _) in _HELP_TOPICS.items()
        ],
    )
    async def show_topic(self, interaction: discord.Interaction, menu: discord.ui.Select) -> None:
        embed = self.cog.help_embed(menu.values[0], interaction.guild_id)
        if self.private:
            await interaction.response.edit_message(embed=embed)
            return

        await interaction.response.send_message(
            embed=embed, view=HelpTopicsView(self.cog, private=True), ephemeral=True,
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
        from core.session_manager import session_manager

        uptime_s = int(time.monotonic() - _START_TIME)
        active_sessions = len([
            sess for sess in session_manager.active_sessions()
            if sess.guild_id == interaction.guild_id
        ])
        embed = make_embed("Bot status")
        embed.add_field(name="Uptime", value=_duration_parts(uptime_s), inline=True)
        embed.add_field(name="Latency", value=f"{round(self.bot.latency * 1000)}ms", inline=True)
        embed.add_field(name="Active Sessions", value=str(active_sessions), inline=True)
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
