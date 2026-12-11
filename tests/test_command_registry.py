import os
import unittest
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import AsyncMock, PropertyMock, patch

import discord
from discord import app_commands

os.environ.setdefault("DISCORD_TOKEN", "test-token")

class CommandRegistryTest(unittest.IsolatedAsyncioTestCase):
    async def test_startup_syncs_only_alert_ping_and_support_commands(self) -> None:
        from bot.client import AxiomBot
        from cogs.utility import UtilityCog

        async with AxiomBot() as bot:
            async def load_extension(name: str) -> None:
                # Use the actual setup hooks without evicting shared modules on bot shutdown.
                await import_module(name).setup(bot)

            async def sync_commands() -> list[SimpleNamespace]:
                return [
                    SimpleNamespace(name=command.name, id=command_id)
                    for command_id, command in enumerate(bot.tree.get_commands(), start=100)
                ]

            with (
                patch("bot.client.CONFIG", SimpleNamespace(dev_guild_id=None)),
                patch.object(bot.tree, "sync", side_effect=sync_commands) as sync,
                patch.object(bot, "load_extension", side_effect=load_extension),
            ):
                await bot.setup_hook()
                sync.assert_awaited_once_with()

            self.assertEqual({command.name for command in bot.tree.get_commands()}, {
                "alert", "pingbomb", "ghostping", "schedule", "settings", "admin", "help", "status",
            })
            registered = {
                command.qualified_name: command for command in bot.tree.walk_commands()
                if isinstance(command, app_commands.Command)
            }
            self.assertEqual(registered.keys(), {
                "alert send", "alert replies", "alert remind", "alert close",
                "pingbomb start", "pingbomb status", "ghostping single", "ghostping group",
                "schedule add", "schedule list", "schedule cancel",
                "settings show", "settings allow", "settings disallow", "settings limits",
                "settings toggle", "settings reset", "admin sessions", "admin stop", "admin stop-all",
                "admin clear-cooldown", "admin clear-all-cooldowns", "help", "status",
            })
            for name in ("alert send", "alert remind", "alert close", "settings limits", "admin stop-all"):
                self.assertTrue(registered[name].checks, name)
            for name in ("settings", "admin"):
                self.assertTrue(bot.tree.get_command(name).default_permissions.manage_guild, name)
            for name in ("alert", "pingbomb", "ghostping", "schedule", "settings", "admin", "status"):
                self.assertTrue(bot.tree.get_command(name).guild_only, name)

            member = SimpleNamespace(id=456, guild_permissions=discord.Permissions.none())
            unauthorized = SimpleNamespace(
                guild_id=123, user=member, created_at=discord.utils.utcnow(),
                permissions=member.guild_permissions, app_permissions=discord.Permissions.all(),
            )
            for name in ("alert send", "alert remind", "alert close", "settings limits", "admin stop-all"):
                with self.subTest(name=name), self.assertRaises(app_commands.MissingPermissions):
                    await registered[name]._check_can_run(unauthorized)
            self.assertFalse(registered["alert replies"].checks)

            send_message = AsyncMock()
            interaction = SimpleNamespace(guild_id=123, response=SimpleNamespace(send_message=send_message))
            utility = bot.get_cog("Utility")
            self.assertIsInstance(utility, UtilityCog)
            await UtilityCog.help_command.callback(utility, interaction)
            self.assertIs(send_message.await_args.kwargs["ephemeral"], False)
            quick_start = send_message.await_args.kwargs["embed"]
            self.assertIsNone(quick_start.footer.text)
            self.assertIsNone(quick_start.timestamp)
            self.assertEqual(
                [(field.name, field.value.splitlines()[0]) for field in quick_start.fields],
                [
                    ("Alerts", f"</alert send:{bot.synced_command_ids['alert']}>"),
                    ("Pingbomb", f"</pingbomb start:{bot.synced_command_ids['pingbomb']}>"),
                    ("Bot status", f"</status:{bot.synced_command_ids['status']}>"),
                    ("Setup", f"</settings show:{bot.synced_command_ids['settings']}>"),
                    ("Session admin", f"</admin sessions:{bot.synced_command_ids['admin']}>"),
                ],
            )
            self.assertTrue(all(field.inline for field in quick_start.fields))
            view = send_message.await_args.kwargs["view"]
            self.assertTrue(view.is_persistent())
            self.assertIn(view, bot.persistent_views)
            (menu,) = view.children
            choices = UtilityCog.help_command.parameters[0].choices
            self.assertEqual(
                [(option.label, option.value) for option in menu.options],
                [(choice.name, choice.value) for choice in choices if choice.value != "start"],
            )
            advertised = {"help"}
            for choice in choices:
                if choice.value == "start":
                    continue
                await UtilityCog.help_command.callback(utility, interaction, category=choice)
                self.assertIs(send_message.await_args.kwargs["ephemeral"], False)
                embed = send_message.await_args.kwargs["embed"]
                self.assertEqual(embed.title, choice.name)
                self.assertIsNone(embed.footer.text)
                self.assertIsNone(embed.timestamp)
                for field in embed.fields:
                    for line in field.value.splitlines()[::2]:
                        name = line.removeprefix("</").rsplit(":", 1)[0]
                        self.assertEqual(line, f"</{name}:{bot.synced_command_ids[name.split()[0]]}>")
                        advertised.add(name)
            self.assertEqual(advertised, registered.keys())

            original = SimpleNamespace(edit=AsyncMock())
            reader = SimpleNamespace(
                guild_id=123, response=SimpleNamespace(send_message=AsyncMock()), message=original,
            )
            with patch.object(type(menu), "values", new_callable=PropertyMock, return_value=["sessions"]):
                await menu.callback(reader)
            topic = reader.response.send_message.await_args.kwargs
            self.assertTrue(topic["ephemeral"])
            self.assertEqual(topic["embed"].title, "Pingbomb")
            self.assertEqual(
                [field.name for field in topic["embed"].fields],
                ["Ping sessions", "Ghost pings", "Scheduled pings"],
            )
            self.assertIn(f"</pingbomb start:{bot.synced_command_ids['pingbomb']}>", topic["embed"].fields[0].value)
            original.edit.assert_not_awaited()

            private_view = topic["view"]
            self.assertIsNot(private_view, view)
            self.assertTrue(view.is_persistent())
            (private_menu,) = private_view.children
            private_reader = SimpleNamespace(
                guild_id=123, response=SimpleNamespace(edit_message=AsyncMock(), send_message=AsyncMock()),
            )
            with patch.object(type(private_menu), "values", new_callable=PropertyMock, return_value=["alerts"]):
                await private_menu.callback(private_reader)
            private_reader.response.edit_message.assert_awaited_once()
            self.assertEqual(private_reader.response.edit_message.await_args.kwargs["embed"].title, "Alerts")
            private_reader.response.send_message.assert_not_awaited()

            bot.synced_command_guild_id = 123
            self.assertIn("</alert send:", utility.help_embed("start", 123).fields[0].value)
            self.assertTrue(utility.help_embed("start", 456).fields[0].value.startswith("`/alert send`"))

    async def test_settings_limits_applies_only_supplied_values_in_one_save(self) -> None:
        from cogs.guild_settings import GuildSettingsCog
        from core.guild_config import GuildConfig

        send_message = AsyncMock()
        interaction = SimpleNamespace(
            guild_id=123, guild=SimpleNamespace(name="Test server"), user=SimpleNamespace(id=456),
            response=SimpleNamespace(send_message=send_message),
        )
        original = GuildConfig(guild_id=123, max_count=20, min_interval=3, cooldown_seconds=60)
        command = GuildSettingsCog.settings_limits
        with patch("cogs.guild_settings.guild_config_manager") as manager, patch("cogs.guild_settings.audit_service"):
            manager.get.return_value = original
            await command.callback(None, interaction)
            manager.set.assert_not_called()

            await command.callback(None, interaction, max_count=10, cooldown=120)
            manager.set.assert_called_once()
            updated = manager.set.call_args.args[0]

        self.assertEqual((updated.max_count, updated.min_interval, updated.cooldown_seconds), (10, 3, 120))
        self.assertEqual((original.max_count, original.min_interval, original.cooldown_seconds), (20, 3, 60))
        self.assertTrue(send_message.await_args.kwargs["ephemeral"])
        embed = send_message.await_args.kwargs["embed"]
        self.assertIsNone(embed.footer.text)
        self.assertIsNone(embed.timestamp)
        self.assertIn("Cooldown: `120s`", embed.fields[0].value)
