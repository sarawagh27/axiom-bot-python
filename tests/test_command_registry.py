import os
import unittest
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

os.environ.setdefault("DISCORD_TOKEN", "test-token")

class CommandRegistryTest(unittest.IsolatedAsyncioTestCase):
    async def test_startup_syncs_only_alert_ping_and_support_commands(self) -> None:
        from bot.client import AxiomBot
        from cogs.utility import UtilityCog

        async with AxiomBot() as bot:
            async def load_extension(name: str) -> None:
                # Use the actual setup hooks without evicting shared modules on bot shutdown.
                await import_module(name).setup(bot)

            with (
                patch("bot.client.CONFIG", SimpleNamespace(dev_guild_id=None)),
                patch.object(bot.tree, "sync", new_callable=AsyncMock) as sync,
                patch.object(bot, "load_extension", side_effect=load_extension),
            ):
                await bot.setup_hook()
                sync.assert_awaited_once_with()

            registered = {command.name for command in bot.tree.get_commands()}
            self.assertEqual(registered, {
                "alert", "alert_status", "alert_follow_up", "alert_close",
                "pingbomb", "pingbomb_status", "ghostping", "massghost",
                "schedule_pingbomb", "schedule_list", "schedule_cancel",
                "settings", "settings_add_channel", "settings_remove_channel",
                "settings_set_max_count", "settings_set_min_interval", "settings_set_cooldown",
                "settings_toggle_pingbomb", "settings_reset",
                "admin_sessions", "admin_stop_session", "admin_stop_all",
                "admin_clear_cooldown", "admin_clear_all_cooldowns",
                "help", "ping", "status",
            })

            send_message = AsyncMock()
            interaction = SimpleNamespace(response=SimpleNamespace(send_message=send_message))
            utility = bot.get_cog("Utility")
            self.assertIsInstance(utility, UtilityCog)
            await UtilityCog.help_command.callback(utility, interaction)
            embed = send_message.await_args.kwargs["embed"]
            advertised = {
                line.split("`", 2)[1].lstrip("/")
                for field in embed.fields for line in field.value.splitlines()
            }
            self.assertEqual(advertised, registered)
