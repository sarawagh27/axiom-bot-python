import os
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

os.environ.setdefault("DISCORD_TOKEN", "test-token")

import core.database as database_module  # noqa: E402
from cogs.alerts import AlertAcknowledgementView, AlertsCog, CoverageResponseView  # noqa: E402
from core.database import AlertRecipientStatus, Database  # noqa: E402


class PingbombAcknowledgementStorageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.old_path = database_module._DB_PATH
        database_module._DB_PATH = os.path.join(self.temp_dir.name, "storage", "axiom.db")
        self.db = Database()
        self.db.connect()

    def tearDown(self) -> None:
        self.db.close()
        database_module._DB_PATH = self.old_path
        self.temp_dir.cleanup()

    def test_alert_creation_tracks_target_recipient(self) -> None:
        alert = self.db.create_pingbomb_alert(
            guild_id=123,
            channel_id=456,
            created_by_user_id=789,
            target_id=101,
            count=3,
            interval=2.0,
        )

        summary = self.db.get_pingbomb_ack_summary(alert["id"])
        metrics = self.db.get_pingbomb_ack_metrics(123)

        self.assertEqual(summary, {"total_recipients": 1, "acknowledged": 0, "pending": 1})
        self.assertEqual(metrics["total_alerts"], 1)
        self.assertEqual(metrics["total_recipients"], 1)
        self.assertEqual(metrics["acknowledged"], 0)
        self.assertEqual(metrics["pending"], 1)

    def test_recipient_acknowledgement_is_persisted_once(self) -> None:
        alert = self.db.create_pingbomb_alert(
            guild_id=123,
            channel_id=456,
            created_by_user_id=789,
            target_id=101,
            count=3,
            interval=2.0,
        )

        self.assertEqual(self.db.acknowledge_pingbomb_alert(alert["id"], 999), "not_recipient")
        self.assertEqual(self.db.acknowledge_pingbomb_alert(alert["id"], 101), "acknowledged")
        self.assertEqual(self.db.acknowledge_pingbomb_alert(alert["id"], 101), "already_acknowledged")

        summary = self.db.get_pingbomb_ack_summary(alert["id"])
        user_metrics = self.db.get_pingbomb_user_ack_metrics(123, 101)

        self.assertEqual(summary, {"total_recipients": 1, "acknowledged": 1, "pending": 0})
        self.assertEqual(user_metrics["total_alerts"], 1)
        self.assertEqual(user_metrics["acknowledged"], 1)
        self.assertEqual(user_metrics["pending"], 0)
        self.assertEqual(user_metrics["ack_rate"], 1)

    def test_recipient_lookup_is_scoped_to_sent_alerts_and_the_operator(self) -> None:
        details = {
            "guild_id": 123, "channel_id": 456, "created_by_user_id": 789,
            "target_id": 101, "count": 3, "interval": 2.0,
        }
        older = self.db.create_pingbomb_alert(**details)["id"]
        self.db.set_pingbomb_alert_message(older, 1001)
        latest = self.db.create_pingbomb_alert(**details)["id"]
        self.db.add_pingbomb_recipient(latest, 102)
        self.db.set_pingbomb_alert_message(latest, 1002)
        self.db.acknowledge_pingbomb_alert(latest, 102)
        unsent = self.db.create_pingbomb_alert(**details)["id"]

        self.db.close()
        self.db.connect()
        self.assertEqual(
            self.db.get_pingbomb_recipient_status(123, 789),
            (latest, "acknowledge", [(101, "pending"), (102, "acknowledged")], False, None, 456, 1002, None, False),
        )
        self.assertEqual(
            self.db.get_pingbomb_recipient_status(123, 789, older),
            (older, "acknowledge", [(101, "pending")], False, None, 456, 1001, None, False),
        )
        self.assertIsNone(self.db.get_pingbomb_recipient_status(123, 789, unsent))
        self.assertIsNone(self.db.get_pingbomb_recipient_status(999, 789, latest))
        self.assertIsNone(self.db.get_pingbomb_recipient_status(123, 999, latest))

    def test_group_followup_is_scoped_to_pending_recipients_and_claimed_once(self) -> None:
        alert_id = self.db.create_pingbomb_alert(
            guild_id=123, channel_id=456, created_by_user_id=789,
            target_id=101, count=1, interval=0, additional_recipient_ids=(102, 103),
            deadline=2000,
        )["id"]
        self.db.set_pingbomb_alert_message(alert_id, 1001)
        self.db.acknowledge_pingbomb_alert(alert_id, 102, acknowledged_at=1500)
        self.assertEqual(self.db.get_alert_campaign_by_message(123, 456, 1001), (alert_id, 2000, "acknowledge", False))
        self.assertIsNone(self.db.get_alert_campaign_by_message(123, 457, 1001))
        self.assertIsNone(self.db.claim_alert_followup(123, 457, 789, alert_id, 1600))
        self.assertIsNone(self.db.claim_alert_followup(999, 456, 789, alert_id, 1600))
        self.assertIsNone(self.db.claim_alert_followup(123, 456, 790, alert_id, 1600))
        self.assertIsNone(self.db.claim_alert_followup(123, 456, 789, alert_id, 2000))
        self.assertEqual(self.db.claim_alert_followup(123, 456, 789, alert_id, 1600), (2000, 1001, [101, 103]))

        self.db.close()
        self.db.connect()
        self.assertIsNone(self.db.claim_alert_followup(123, 456, 789, alert_id, 1700))

    def test_coverage_workflow_survives_restart_and_only_pending_members_get_followup(self) -> None:
        alert_id = self.db.create_pingbomb_alert(
            guild_id=123, channel_id=456, created_by_user_id=789,
            target_id=101, count=1, interval=0, additional_recipient_ids=(102, 103),
            deadline=2000, response_mode="coverage",
        )["id"]
        self.db.set_pingbomb_alert_message(alert_id, 1001)
        self.assertFalse(self.db.record_coverage_response(alert_id, 999, True, 1500))
        self.assertTrue(self.db.record_coverage_response(alert_id, 101, False, 1500))
        self.assertTrue(self.db.record_coverage_response(alert_id, 101, True, 1600))
        self.assertTrue(self.db.record_coverage_response(alert_id, 102, False, 1600))
        self.assertFalse(self.db.record_coverage_response(alert_id, 103, True, 2000))

        self.assertEqual(self.db.get_alert_campaign_by_message(123, 456, 1001), (alert_id, 2000, "coverage", False))
        self.assertEqual(
            self.db.get_pingbomb_recipient_status(123, 789, alert_id),
            (alert_id, "coverage", [(101, "can_cover"), (102, "cannot_cover"), (103, "pending")],
             False, None, 456, 1001, 2000, False),
        )
        self.assertEqual(self.db.claim_alert_followup(123, 456, 789, alert_id, 1700), (2000, 1001, [103]))
        self.assertIsNone(self.db.close_coverage_alert(123, 456, 999, alert_id, 101, 1800))
        self.assertIsNone(self.db.close_coverage_alert(123, 456, 789, alert_id, 102, 1800))
        self.assertIsNone(self.db.close_coverage_alert(123, 456, 789, alert_id, 103, 1800))
        self.assertTrue(self.db.record_coverage_response(alert_id, 103, True, 1800))
        self.assertEqual(self.db.close_coverage_alert(123, 456, 789, alert_id, 101, 1800), 1001)
        self.assertFalse(self.db.record_coverage_response(alert_id, 101, False, 1900))
        self.assertIsNone(self.db.close_coverage_alert(123, 456, 789, alert_id, 103, 1900))
        self.assertIsNone(self.db.close_coverage_alert(123, 456, 789, alert_id, None, 1900))

        self.db.close()
        self.db.connect()
        self.assertEqual(
            self.db.get_pingbomb_recipient_status(123, 789, alert_id),
            (alert_id, "coverage", [(101, "can_cover"), (102, "cannot_cover"), (103, "can_cover")],
             True, 101, 456, 1001, 2000, True),
        )
        self.assertEqual(self.db.close_coverage_alert(123, 456, 789, alert_id, 101, 2100), 1001)

    def test_closing_unfilled_blocks_first_followup_and_freezes_outcome(self) -> None:
        alert_id = self.db.create_pingbomb_alert(
            guild_id=123, channel_id=456, created_by_user_id=789, target_id=101,
            count=1, interval=0, additional_recipient_ids=(102,), deadline=2000, response_mode="coverage",
        )["id"]
        self.db.set_pingbomb_alert_message(alert_id, 1001)
        self.assertTrue(self.db.record_coverage_response(alert_id, 101, True, 1400))
        self.assertIsNone(self.db.close_coverage_alert(123, 457, 789, alert_id, None, 1500))
        self.assertEqual(self.db.close_coverage_alert(123, 456, 789, alert_id, None, 1500), 1001)
        self.assertIsNone(self.db.claim_alert_followup(123, 456, 789, alert_id, 1600))
        self.assertIsNone(self.db.close_coverage_alert(123, 456, 789, alert_id, 101, 1600))
        self.assertEqual(self.db.close_coverage_alert(123, 456, 789, alert_id, None, 1600), 1001)

    def test_migration_preserves_existing_acknowledgements(self) -> None:
        alert_id = self.db.create_pingbomb_alert(
            guild_id=123, channel_id=456, created_by_user_id=789,
            target_id=101, count=1, interval=0, deadline=2000,
        )["id"]
        self.db.set_pingbomb_alert_message(alert_id, 1001)
        self.db.acknowledge_pingbomb_alert(alert_id, 101)
        self.db.close()
        connection = sqlite3.connect(database_module._DB_PATH)
        with connection:
            connection.execute("ALTER TABLE alert_campaigns DROP COLUMN response_mode")
            connection.execute("ALTER TABLE alert_campaigns DROP COLUMN closed_at")
            connection.execute("ALTER TABLE alert_campaigns DROP COLUMN assigned_user_id")
            connection.execute("ALTER TABLE pingbomb_recipients DROP COLUMN coverage_response")
        connection.close()

        self.db.connect()
        self.assertEqual(self.db.get_alert_campaign_by_message(123, 456, 1001), (alert_id, 2000, "acknowledge", False))
        self.assertEqual(
            self.db.get_pingbomb_recipient_status(123, 789, alert_id),
            (alert_id, "acknowledge", [(101, "acknowledged")], False, None, 456, 1001, 2000, False),
        )
        self.assertFalse(self.db.record_coverage_response(alert_id, 101, True, 1500))
        self.assertIsNone(self.db.close_coverage_alert(123, 456, 789, alert_id, None, 1500))


class AlertStatusCommandTest(unittest.IsolatedAsyncioTestCase):
    async def test_alert_close_retries_publish_and_removes_response_buttons(self) -> None:
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 456
        channel.guild.id = 123
        original = discord.Embed(title="Alert #42", description="Can you cover check-in?")
        original.add_field(name="Respond by", value="<t:2000:f>")
        response = MagicMock(status=404, reason="Not Found")
        message = SimpleNamespace(embeds=[original], edit=AsyncMock())
        channel.fetch_message = AsyncMock(side_effect=[discord.NotFound(response, "Missing"), message])
        interaction = SimpleNamespace(
            channel=channel, user=SimpleNamespace(id=789),
            response=SimpleNamespace(defer=AsyncMock()), edit_original_response=AsyncMock(),
        )
        volunteer = SimpleNamespace(id=101)
        cog = AlertsCog(MagicMock())
        with (
            patch("cogs.alerts.db.close_coverage_alert", return_value=1001) as close_alert,
            patch("cogs.alerts.time.time", return_value=1500),
            self.assertLogs("axiom.cogs.alerts", level="WARNING"),
        ):
            await cog.alert_close.callback(cog, interaction, 42, volunteer)
            self.assertIn("Outcome saved.", interaction.edit_original_response.await_args.kwargs["content"])
            await cog.alert_close.callback(cog, interaction, 42, volunteer)

        self.assertEqual(close_alert.call_count, 2)
        close_alert.assert_called_with(123, 456, 789, 42, 101, 1500)
        message.edit.assert_awaited_once()
        edit = message.edit.await_args.kwargs
        self.assertIsNone(edit["view"])
        self.assertEqual(edit["allowed_mentions"].to_dict(), {"parse": []})
        self.assertEqual(edit["embed"].description, "Can you cover check-in?")
        self.assertEqual(edit["embed"].title, "Coverage confirmed")
        self.assertEqual(edit["embed"].footer.text, "Alert #42")
        self.assertEqual(
            [(field.name, field.value) for field in edit["embed"].fields],
            [("Coverage outcome", "<@101> is covering this shift.")],
        )

    async def test_status_reports_responses_privately_without_pinging(self) -> None:
        send_message = AsyncMock()
        interaction = SimpleNamespace(
            guild_id=123, user=SimpleNamespace(id=789),
            response=SimpleNamespace(send_message=send_message),
        )
        with patch(
            "cogs.alerts.db.get_pingbomb_recipient_status",
            return_value=AlertRecipientStatus(
                42, "acknowledge", [(101, "pending"), (102, "acknowledged")], False, None, 456, 1001, None, False,
            ),
        ) as lookup:
            await AlertsCog.alert_status.callback(None, interaction, 42)

        lookup.assert_called_once_with(123, 789, 42)
        send_message.assert_awaited_once()
        response = send_message.await_args.kwargs
        self.assertTrue(response["ephemeral"])
        self.assertEqual(response["allowed_mentions"].to_dict(), {"parse": []})
        link = response["view"].children[0]
        self.assertEqual(link.label, "Open original alert")
        self.assertEqual(link.url, "https://discord.com/channels/123/456/1001")
        self.assertEqual(
            [(field.name, field.value) for field in response["embed"].fields],
            [("Acknowledged", "<@102>"), ("Pending", "<@101>")],
        )

    async def test_status_distinguishes_coverage_replies_from_pending(self) -> None:
        send_message = AsyncMock()
        interaction = SimpleNamespace(
            guild_id=123, user=SimpleNamespace(id=789),
            response=SimpleNamespace(send_message=send_message),
        )
        with patch(
            "cogs.alerts.db.get_pingbomb_recipient_status",
            return_value=AlertRecipientStatus(
                42, "coverage", [(101, "can_cover"), (102, "cannot_cover"), (103, "pending")],
                True, 101, 456, 1001, 2000, False,
            ),
        ):
            await AlertsCog.alert_status.callback(None, interaction, 42)

        response = send_message.await_args.kwargs
        self.assertTrue(response["ephemeral"])
        self.assertEqual(response["embed"].description, "2 of 3 recipients responded.")
        self.assertEqual(
            [(field.name, field.value) for field in response["embed"].fields],
            [
                ("Coverage outcome", "<@101> is covering this shift."),
                ("Can cover", "<@101>"), ("Can't cover", "<@102>"), ("No reply", "<@103>"),
            ],
        )

    async def test_open_coverage_status_explains_how_to_close(self) -> None:
        for reply, guidance in (
            ("can_cover", "select an available volunteer"),
            ("pending", "To close unfilled"),
        ):
            with self.subTest(reply=reply):
                send_message = AsyncMock()
                interaction = SimpleNamespace(
                    guild_id=123, user=SimpleNamespace(id=789),
                    response=SimpleNamespace(send_message=send_message),
                )
                with patch(
                    "cogs.alerts.db.get_pingbomb_recipient_status",
                    return_value=AlertRecipientStatus(42, "coverage", [(101, reply)], False, None, 456, 1001, 2000, False),
                ):
                    await AlertsCog.alert_status.callback(None, interaction)

                field = send_message.await_args.kwargs["embed"].fields[-1]
                self.assertEqual(field.name, "Close this request")
                self.assertIn("/alert close alert_id:42", field.value)
                self.assertIn(guidance, field.value)

    async def test_reply_report_shows_what_is_possible_before_and_after_the_deadline(self) -> None:
        send_message = AsyncMock()
        interaction = SimpleNamespace(
            guild_id=123, user=SimpleNamespace(id=789), response=SimpleNamespace(send_message=send_message),
        )
        for now, attempted, reminder in (
            (1999, False, "Run `/alert remind alert_id:42` in the original channel."),
            (1999, True, "A reminder was already attempted."),
            (2000, False, None),
        ):
            with (
                self.subTest(now=now, attempted=attempted),
                patch("cogs.alerts.time.time", return_value=now),
                patch("cogs.alerts.db.get_pingbomb_recipient_status", return_value=AlertRecipientStatus(
                    42, "coverage", [(101, "pending")], False, None, 456, 1001, 2000, attempted,
                )),
            ):
                await AlertsCog.alert_status.callback(None, interaction)

            embed = send_message.await_args.kwargs["embed"]
            fields = {field.name: field.value for field in embed.fields}
            self.assertEqual(fields.get("Remind pending recipients"), reminder)
            self.assertEqual(fields["Pending" if now < 2000 else "No reply"], "<@101>")
            self.assertIn("Reply deadline" if now < 2000 else "Replies closed", embed.description)

    async def test_group_alert_limits_mentions_to_selected_members(self) -> None:
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 456
        channel.guild.id = 123
        channel.permissions_for.return_value.view_channel = True
        send_message = AsyncMock()
        interaction = SimpleNamespace(
            channel=channel, user=SimpleNamespace(id=789),
            response=SimpleNamespace(send_message=send_message),
            original_response=AsyncMock(return_value=SimpleNamespace(id=1001)),
        )
        first, second = (SimpleNamespace(id=user_id, bot=False) for user_id in (101, 102))
        cog = AlertsCog(MagicMock())
        with (
            patch("cogs.alerts.guild_config_manager") as config,
            patch("cogs.alerts.db") as store,
            patch("cogs.alerts.time.time", return_value=1000),
        ):
            config.get.return_value.pingbomb_enabled = True
            config.is_channel_allowed.return_value = True
            store.create_pingbomb_alert.return_value = {"id": 42}
            await cog.alert.callback(
                cog, interaction, "Coverage check @everyone", 5, first, second, first, response="coverage"
            )

        self.assertEqual(store.create_pingbomb_alert.call_args.kwargs["deadline"], 1300)
        self.assertEqual(store.create_pingbomb_alert.call_args.kwargs["response_mode"], "coverage")
        self.assertEqual(store.create_pingbomb_alert.call_args.kwargs["additional_recipient_ids"], (102,))
        store.set_pingbomb_alert_message.assert_called_once_with(42, 1001)
        self.assertEqual(send_message.await_args.args, ("<@101> <@102>",))
        self.assertIsInstance(send_message.await_args.kwargs["view"], CoverageResponseView)
        self.assertEqual(send_message.await_args.kwargs["embed"].title, "Coverage requested")
        self.assertEqual(send_message.await_args.kwargs["embed"].footer.text, "Alert #42")
        self.assertEqual(
            send_message.await_args.kwargs["allowed_mentions"].to_dict(),
            {"users": [101, 102], "parse": []},
        )

    async def test_persistent_button_honors_the_deadline(self) -> None:
        view = AlertAcknowledgementView()
        self.assertTrue(view.is_persistent())
        send_message = AsyncMock()
        interaction = SimpleNamespace(
            guild_id=123, channel_id=456, message=SimpleNamespace(id=1001),
            user=SimpleNamespace(id=101), response=SimpleNamespace(send_message=send_message),
        )
        with patch("cogs.alerts.db") as store, patch("cogs.alerts.time.time", return_value=2000):
            store.get_alert_campaign_by_message.return_value = (42, 2000, "acknowledge", False)
            await view.acknowledge.callback(interaction)
            store.acknowledge_pingbomb_alert.assert_not_called()
        send_message.assert_awaited_once_with("The response deadline has passed.", ephemeral=True)

    async def test_coverage_buttons_record_distinct_answers_privately(self) -> None:
        view = CoverageResponseView()
        self.assertTrue(view.is_persistent())
        send_message = AsyncMock()
        interaction = SimpleNamespace(
            guild_id=123, channel_id=456, message=SimpleNamespace(id=1001),
            user=SimpleNamespace(id=101), response=SimpleNamespace(send_message=send_message),
        )
        with patch("cogs.alerts.db") as store, patch("cogs.alerts.time.time", return_value=1500):
            store.get_alert_campaign_by_message.return_value = (42, 2000, "coverage", False)
            store.record_coverage_response.return_value = True
            await view.can_cover.callback(interaction)
            store.record_coverage_response.assert_called_with(42, 101, True, 1500)
            send_message.assert_awaited_with(
                "You're marked as available. The organizer will confirm who is covering.", ephemeral=True,
            )
            await view.cannot_cover.callback(interaction)
            store.record_coverage_response.assert_called_with(42, 101, False, 1500)
            send_message.assert_awaited_with("You're marked as unavailable.", ephemeral=True)

    async def test_followup_links_to_original_and_only_mentions_pending_members(self) -> None:
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 456
        channel.guild.id = 123
        channel.get_partial_message.return_value.jump_url = "https://discord.com/channels/123/456/1001"
        channel.send = AsyncMock()
        interaction = SimpleNamespace(
            channel=channel, user=SimpleNamespace(id=789),
            response=SimpleNamespace(defer=AsyncMock()),
            edit_original_response=AsyncMock(),
        )
        cog = AlertsCog(MagicMock())
        with (
            patch("cogs.alerts.guild_config_manager") as config,
            patch("cogs.alerts.db.claim_alert_followup", side_effect=[(2000, 1001, [102]), None]),
            patch("cogs.alerts.time.time", return_value=1500),
        ):
            config.get.return_value.pingbomb_enabled = True
            config.is_channel_allowed.return_value = True
            await cog.alert_follow_up.callback(cog, interaction, 42)
            await cog.alert_follow_up.callback(cog, interaction, 42)

        channel.send.assert_awaited_once()
        body = channel.send.await_args.args[0]
        self.assertIn("<@102>", body)
        self.assertIn("/123/456/1001", body)
        self.assertEqual(
            channel.send.await_args.kwargs["allowed_mentions"].to_dict(),
            {"users": [102], "parse": []},
        )


if __name__ == "__main__":
    unittest.main()
