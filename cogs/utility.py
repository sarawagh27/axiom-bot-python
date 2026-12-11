"""General utility slash commands for Axiom."""

from __future__ import annotations

import logging
import platform
import time

import discord
from discord import app_commands
from discord.ext import commands

from util.discord_ui import (
    AXIOM_OPS_FOOTER,
    AxiomColor,
    command_line,
    make_embed,
)

log = logging.getLogger("axiom.cogs.utility")

_START_TIME = time.monotonic()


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

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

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
    @app_commands.describe(category="Choose a topic, or leave blank for the quick start.")
    @app_commands.choices(category=[
        app_commands.Choice(name="Start here", value="start"),
        app_commands.Choice(name="Coverage and announcements", value="alerts"),
        app_commands.Choice(name="Pingbomb and ghost pings", value="sessions"),
        app_commands.Choice(name="Server settings", value="settings"),
        app_commands.Choice(name="Session admin", value="admin"),
        app_commands.Choice(name="Bot health", value="health"),
    ])
    async def help_command(
        self,
        interaction: discord.Interaction,
        category: app_commands.Choice[str] | None = None,
    ) -> None:
        sections = {
            "alerts": ("Coverage and announcements", [
                ("alert send", "Ask for acknowledgement or shift coverage"),
                ("alert replies", "See replies to an alert you sent"),
                ("alert remind", "Remind recipients who still need to reply"),
                ("alert close", "Confirm a volunteer or close coverage unfilled"),
            ]),
            "sessions": ("Pingbomb and ghost pings", [
                ("pingbomb start", "Start a controlled ping session"),
                ("pingbomb status", "Check your active session"),
                ("ghostping single", "Send a single ghost ping"),
                ("ghostping group", "Send a multi-target ghost ping"),
                ("schedule add", "Schedule a ping session"),
                ("schedule list", "List scheduled sessions"),
                ("schedule cancel", "Cancel a scheduled session"),
            ]),
            "health": ("Bot health", [
                ("status", "Check gateway latency and runtime status"),
            ]),
            "settings": ("Server settings", [
                ("settings show", "View server configuration"),
                ("settings allow", "Add a channel to the allowlist"),
                ("settings disallow", "Remove a channel from the allowlist"),
                ("settings limits", "Set ping count, interval, or cooldown"),
                ("settings toggle", "Toggle alerts and ping sessions"),
                ("settings reset", "Restore default settings"),
            ]),
            "admin": ("Session admin", [
                ("admin sessions", "List active sessions"),
                ("admin stop", "Stop a member's session"),
                ("admin stop-all", "Stop all active sessions"),
                ("admin clear-cooldown", "Clear a member's cooldown"),
                ("admin clear-all-cooldowns", "Clear all cooldowns"),
            ]),
        }

        section = sections.get(category.value) if category else None
        if section is None:
            embed = make_embed("Get started with Axiom", colour=AxiomColor.PRIMARY)
            embed.add_field(
                name="Find shift coverage",
                value=(
                    "Run `/alert send` and set `response` to `coverage`. Pick the people to ask and set a deadline.\n"
                    "Check replies with `/alert replies`. It shows how to close the request."
                ),
                inline=False,
            )
            embed.add_field(
                name="Start a Pingbomb",
                value="Run `/pingbomb start` and choose a member. Use the message buttons to pause, resume, or stop it.",
                inline=False,
            )
            embed.add_field(
                name="Find more commands",
                value="Run `/help` again and choose a category.",
                inline=False,
            )
        else:
            title, entries = section
            embed = make_embed(title, colour=AxiomColor.PRIMARY)
            embed.add_field(
                name="Commands",
                value="\n".join(command_line(name, description) for name, description in entries),
                inline=False,
            )
        await interaction.response.send_message(embed=embed, ephemeral=False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(UtilityCog(bot))
