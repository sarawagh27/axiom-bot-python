"""Small-team alerts with acknowledgements, coverage replies, and a manual follow-up."""

from __future__ import annotations

import logging
import time
from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands

from core.database import db
from core.guild_config import guild_config_manager
from util.discord_ui import AxiomColor, make_embed

log = logging.getLogger("axiom.cogs.alerts")


def _mentions(user_ids: list[int]) -> discord.AllowedMentions:
    return discord.AllowedMentions(
        everyone=False, roles=False, users=[discord.Object(id=user_id) for user_id in user_ids],
        replied_user=False,
    )


async def _respond(interaction: discord.Interaction, can_cover: bool | None = None) -> None:
    campaign = None
    if interaction.message and interaction.guild_id and interaction.channel_id:
        campaign = db.get_alert_campaign_by_message(
            interaction.guild_id, interaction.channel_id, interaction.message.id
        )
    if campaign is None:
        text = "This alert could not be found. If it was just sent, try again in a moment."
    else:
        alert_id, deadline, response_mode, closed = campaign
        now = time.time()
        if closed:
            text = "This coverage request is closed."
        elif now >= deadline:
            text = "The response deadline has passed."
        elif (can_cover is not None) != (response_mode == "coverage"):
            text = "Use the response buttons on the original alert."
        elif can_cover is None:
            result = db.acknowledge_pingbomb_alert(alert_id, interaction.user.id, acknowledged_at=now)
            text = {
                "not_recipient": "You are not a recipient of this alert.",
                "already_acknowledged": "You already acknowledged this alert.",
                "acknowledged": "Acknowledged.",
            }[result]
        elif db.record_coverage_response(alert_id, interaction.user.id, can_cover, now):
            text = (
                "You're marked as available. The organizer will confirm who is covering."
                if can_cover else "You're marked as unavailable."
            )
        else:
            text = "You are not a recipient of this alert."
    await interaction.response.send_message(text, ephemeral=True)


class AlertAcknowledgementView(discord.ui.View):
    """Resolve the alert by Discord message ID, including after a bot restart."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="Acknowledge", style=discord.ButtonStyle.success, custom_id="axiom:alert:ack")
    async def acknowledge(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await _respond(interaction)


class CoverageResponseView(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="Can cover", style=discord.ButtonStyle.success, custom_id="axiom:alert:can-cover")
    async def can_cover(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await _respond(interaction, can_cover=True)

    @discord.ui.button(label="Can't cover", style=discord.ButtonStyle.secondary, custom_id="axiom:alert:cannot-cover")
    async def cannot_cover(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await _respond(interaction, can_cover=False)


@app_commands.guild_only()
class AlertsCog(
    commands.GroupCog, group_name="alert",
    group_description="Send alerts and manage shift coverage.",
):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.views = {"acknowledge": AlertAcknowledgementView(), "coverage": CoverageResponseView()}

    async def cog_load(self) -> None:
        for view in self.views.values():
            self.bot.add_view(view)

    async def cog_unload(self) -> None:
        for view in self.views.values():
            view.stop()

    @app_commands.command(name="send", description="Send one time-sensitive alert to up to five members.")
    @app_commands.describe(response="Ask for acknowledgement or ask whether recipients can cover a shift.")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.checks.bot_has_permissions(send_messages=True, embed_links=True)
    @app_commands.checks.cooldown(1, 30, key=lambda i: (i.guild_id, i.user.id))
    async def alert(
        self,
        interaction: discord.Interaction,
        message: app_commands.Range[str, 1, 1000],
        due_in_minutes: app_commands.Range[int, 5, 1440],
        recipient: discord.Member,
        recipient_2: discord.Member | None = None,
        recipient_3: discord.Member | None = None,
        recipient_4: discord.Member | None = None,
        recipient_5: discord.Member | None = None,
        response: Literal["acknowledge", "coverage"] = "acknowledge",
    ) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("Run this command in a server text channel.", ephemeral=True)
            return
        config = guild_config_manager.get(channel.guild.id)
        if not config.pingbomb_enabled or not guild_config_manager.is_channel_allowed(channel.guild.id, channel.id):
            await interaction.response.send_message("Alerts are disabled in this channel.", ephemeral=True)
            return
        message = message.strip()
        if not message:
            await interaction.response.send_message("Enter a message for your recipients.", ephemeral=True)
            return
        members = {
            member.id: member
            for member in (recipient, recipient_2, recipient_3, recipient_4, recipient_5)
            if member is not None
        }
        if any(
            member.bot or member.id == interaction.user.id or not channel.permissions_for(member).view_channel
            for member in members.values()
        ):
            await interaction.response.send_message(
                "Choose other members who can see this channel and can respond.",
                ephemeral=True,
            )
            return

        recipient_ids = list(members)
        deadline = int(time.time()) + due_in_minutes * 60
        alert = db.create_pingbomb_alert(
            guild_id=channel.guild.id, channel_id=channel.id, created_by_user_id=interaction.user.id,
            target_id=recipient_ids[0], count=1, interval=0,
            additional_recipient_ids=tuple(recipient_ids[1:]), deadline=deadline, response_mode=response,
        )
        alert_id = alert["id"]
        if response == "coverage":
            embed = make_embed(
                "Coverage requested", message, colour=AxiomColor.WARNING, footer=f"Alert #{alert_id}",
            )
        else:
            embed = make_embed(f"Alert #{alert_id}", message)
        embed.add_field(name="Respond by", value=f"<t:{deadline}:f> (<t:{deadline}:R>)")
        await interaction.response.send_message(
            " ".join(f"<@{user_id}>" for user_id in recipient_ids),
            embed=embed, view=self.views[response], allowed_mentions=_mentions(recipient_ids),
        )
        sent = await interaction.original_response()
        db.set_pingbomb_alert_message(alert_id, sent.id)

    @app_commands.command(name="close", description="Confirm coverage or close a coverage request unfilled.")
    @app_commands.describe(
        alert_id="Alert ID from the original message",
        volunteer="Member who replied Can cover. Leave blank to close unfilled.",
    )
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.checks.bot_has_permissions(read_message_history=True, embed_links=True)
    async def alert_close(
        self, interaction: discord.Interaction, alert_id: app_commands.Range[int, 1],
        volunteer: discord.Member | None = None,
    ) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("Use the original alert channel.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        volunteer_id = volunteer.id if volunteer is not None else None
        message_id = db.close_coverage_alert(
            channel.guild.id, channel.id, interaction.user.id, alert_id, volunteer_id, int(time.time()),
        )
        if message_id is None:
            await interaction.edit_original_response(content=(
                "Use the original channel and an alert you sent. Choose a member who replied Can cover, "
                "or leave the volunteer blank to close unfilled. A saved outcome can only be published again."
            ))
            return

        outcome = f"<@{volunteer_id}> is covering this shift." if volunteer_id is not None else "Closed unfilled."
        try:
            message = await channel.fetch_message(message_id)
            embed = message.embeds[0].copy() if message.embeds else make_embed("Coverage request")
            embed.title = "Coverage confirmed" if volunteer_id is not None else "Coverage closed unfilled"
            embed.colour = AxiomColor.SUCCESS if volunteer_id is not None else AxiomColor.NEUTRAL
            embed.set_footer(text=f"Alert #{alert_id}")
            for index, field in enumerate(embed.fields):
                if field.name in ("Respond by", "Coverage outcome"):
                    embed.set_field_at(index, name="Coverage outcome", value=outcome, inline=False)
                    break
            else:
                embed.add_field(name="Coverage outcome", value=outcome, inline=False)
            await message.edit(embed=embed, view=None, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.warning("Could not publish the outcome for alert %s", alert_id, exc_info=True)
            await interaction.edit_original_response(content=(
                "Outcome saved. Discord did not update the original message. "
                "Retry /alert close with the same options to publish it."
            ))
            return

        await interaction.edit_original_response(
            content="Coverage outcome published on the original alert.",
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @app_commands.command(name="remind", description="Remind pending recipients once before the deadline.")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.checks.bot_has_permissions(send_messages=True)
    async def alert_follow_up(
        self, interaction: discord.Interaction, alert_id: app_commands.Range[int, 1]
    ) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("Use the original alert channel.", ephemeral=True)
            return
        config = guild_config_manager.get(channel.guild.id)
        if not config.pingbomb_enabled or not guild_config_manager.is_channel_allowed(channel.guild.id, channel.id):
            await interaction.response.send_message("Alerts are disabled in this channel.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        claim = db.claim_alert_followup(
            channel.guild.id, channel.id, interaction.user.id, alert_id, int(time.time())
        )
        if claim is None:
            await interaction.edit_original_response(
                content="No follow-up is available. Check the alert ID, original channel, deadline, and pending responses."
            )
            return
        deadline, message_id, pending = claim
        mentions = " ".join(f"<@{user_id}>" for user_id in pending)
        original = channel.get_partial_message(message_id).jump_url
        try:
            await channel.send(
                f"{mentions} Please respond to [alert #{alert_id}](<{original}>) by <t:{deadline}:f>.",
                allowed_mentions=_mentions(pending),
            )
        except discord.HTTPException:
            log.warning("Could not confirm follow-up delivery for alert %s", alert_id, exc_info=True)
            await interaction.edit_original_response(
                content="Discord did not confirm the follow-up. Check the channel before contacting anyone manually."
            )
            return
        await interaction.edit_original_response(content=f"Sent a follow-up to {len(pending)} pending recipient(s).")

    @app_commands.command(
        name="replies",
        description="Privately see the responses to an alert you sent.",
    )
    @app_commands.describe(alert_id="Alert ID from the original message. Defaults to your latest alert.")
    async def alert_status(
        self, interaction: discord.Interaction, alert_id: app_commands.Range[int, 1] | None = None
    ) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            return

        result = db.get_pingbomb_recipient_status(guild_id, interaction.user.id, alert_id)
        if result is None:
            await interaction.response.send_message(
                "No matching alert sent by you was found in this server.", ephemeral=True
            )
            return

        recipients = result.recipients
        assigned_user_id = result.assigned_user_id
        responded = sum(response != "pending" for _, response in recipients)
        coverage = result.response_mode == "coverage"
        action = "responded" if coverage else "acknowledged"
        title = "Coverage replies" if coverage else f"Alert #{result.alert_id}"
        deadline = result.deadline
        expired = deadline is not None and time.time() >= deadline
        summary = f"{responded} of {len(recipients)} recipients {action}."
        if deadline is not None and not result.closed:
            deadline_label = "Replies closed" if expired else "Reply deadline"
            summary += f"\n{deadline_label} <t:{deadline}:R> · <t:{deadline}:f>"
        embed = make_embed(
            title,
            summary,
            footer=f"Alert #{result.alert_id}",
        )
        if result.closed:
            outcome = f"<@{assigned_user_id}> is covering this shift." if assigned_user_id is not None else "Closed unfilled."
            embed.add_field(name="Coverage outcome", value=outcome, inline=False)
        groups = (
            (("Can cover", "can_cover"), ("Can't cover", "cannot_cover"))
            if coverage else (("Acknowledged", "acknowledged"),)
        )
        pending_label = "No reply" if expired or result.closed else "Pending"
        for label, status in (*groups, (pending_label, "pending")):
            people = [f"<@{user_id}>" for user_id, response in recipients if response == status]
            listed = ", ".join(people[:35]) or "None"
            if len(people) > 35:
                listed += f" and {len(people) - 35} more"
            embed.add_field(name=label, value=listed, inline=False)
        if deadline is not None and not expired and not result.closed and responded < len(recipients):
            reminder = (
                "A reminder was already attempted."
                if result.followup_attempted
                else f"Run `/alert remind alert_id:{result.alert_id}` in the original channel."
            )
            embed.add_field(name="Remind pending recipients", value=reminder, inline=False)
        if coverage and not result.closed:
            close_command = f"`/alert close alert_id:{result.alert_id}`"
            if any(response == "can_cover" for _, response in recipients):
                next_step = f"In the original channel, run {close_command} and select an available volunteer."
            else:
                next_step = f"To close unfilled, run {close_command} in the original channel."
            embed.add_field(name="Close this request", value=next_step, inline=False)
        original = discord.ui.View()
        original.add_item(discord.ui.Button(
            label="Open original alert",
            url=f"https://discord.com/channels/{guild_id}/{result.channel_id}/{result.message_id}",
        ))
        await interaction.response.send_message(
            embed=embed, view=original, ephemeral=True, allowed_mentions=discord.AllowedMentions.none(),
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AlertsCog(bot))
