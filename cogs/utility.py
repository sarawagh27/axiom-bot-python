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
    status_label,
)

log = logging.getLogger("axiom.cogs.utility")

_START_TIME = time.monotonic()


def _latency_status(milliseconds: int) -> str:
    if milliseconds < 125:
        return "healthy"
    if milliseconds < 250:
        return "watch"
    return "degraded"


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

    @app_commands.command(name="ping", description="Check Axiom's gateway latency.")
    async def ping(self, interaction: discord.Interaction) -> None:
        ws_latency = round(self.bot.latency * 1000)
        status = _latency_status(ws_latency)
        embed = make_embed(
            "Gateway Ping",
            "Axiom is online and responding.",
            status=status,
            footer=AXIOM_OPS_FOOTER,
        )
        embed.add_field(name="Latency", value=f"**{ws_latency}ms**", inline=True)
        embed.add_field(name="Status", value=status_label(status), inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=True)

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
    @app_commands.describe(category="Optional command category to focus.")
    @app_commands.choices(category=[
        app_commands.Choice(name="Start here", value="start"),
        app_commands.Choice(name="Alerts and Sessions", value="sessions"),
        app_commands.Choice(name="Admin", value="admin"),
    ])
    async def help_command(
        self,
        interaction: discord.Interaction,
        category: app_commands.Choice[str] | None = None,
    ) -> None:
        embed = make_embed("Axiom Command Guide", colour=AxiomColor.PRIMARY)

        sections = (
            ("sessions", "Alerts", [
                ("alert", "Ask for acknowledgement or shift coverage"),
                ("alert_status", "See replies to an alert you sent"),
                ("alert_follow_up", "Remind recipients who still need to reply"),
                ("alert_close", "Confirm a volunteer or close coverage unfilled"),
            ]),
            ("sessions", "Pingbomb and Ghost Pings", [
                ("pingbomb", "Start a controlled ping session"),
                ("pingbomb_status", "Check your active session"),
                ("ghostping", "Send a single ghost ping"),
                ("massghost", "Send a multi-target ghost ping"),
                ("schedule_pingbomb", "Schedule a ping session"),
                ("schedule_list", "List scheduled sessions"),
                ("schedule_cancel", "Cancel a scheduled session"),
            ]),
            ("start", "Bot Help and Health", [
                ("help", "Open the command guide"),
                ("ping", "Check gateway latency"),
                ("status", "View runtime status"),
            ]),
            ("admin", "Alert and Ping Settings", [
                ("settings", "View server configuration"),
                ("settings_add_channel", "Add a channel to the allowlist"),
                ("settings_remove_channel", "Remove a channel from the allowlist"),
                ("settings_set_max_count", "Set the maximum pings per session"),
                ("settings_set_min_interval", "Set the minimum time between pings"),
                ("settings_set_cooldown", "Set the cooldown between sessions"),
                ("settings_toggle_pingbomb", "Toggle alerts and ping sessions"),
                ("settings_reset", "Restore default settings"),
            ]),
            ("admin", "Session Admin", [
                ("admin_sessions", "List active sessions"),
                ("admin_stop_session", "Stop a member's session"),
                ("admin_stop_all", "Stop all active sessions"),
                ("admin_clear_cooldown", "Clear a member's cooldown"),
                ("admin_clear_all_cooldowns", "Clear all cooldowns"),
            ]),
        )

        for key, section, commands_list in sections:
            if category and key != category.value:
                continue
            embed.add_field(
                name=section,
                value="\n".join(command_line(name, description) for name, description in commands_list),
                inline=False,
            )
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(UtilityCog(bot))
