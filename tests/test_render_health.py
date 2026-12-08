import asyncio
import os
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

os.environ.setdefault("DISCORD_TOKEN", "test-token")

from main import create_web_app  # noqa: E402
from bot.client import AxiomBot  # noqa: E402


class RenderHealthEndpointTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.discord_ready = asyncio.Event()
        self.client = TestClient(TestServer(create_web_app(self.discord_ready)))
        await self.client.start_server()

    async def asyncTearDown(self) -> None:
        await self.client.close()

    async def test_health_routes_return_render_safe_ok_response(self) -> None:
        for path in ("/", "/health", "/ping"):
            with self.subTest(path=path):
                response = await self.client.get(path)

                self.assertEqual(response.status, 200)
                self.assertEqual(response.content_type, "application/json")

                payload = await response.json()
                self.assertEqual(payload["service"], "axiom-bot-python")
                self.assertEqual(payload["status"], "ok")

    async def test_readiness_tracks_discord_disconnect_and_resume(self) -> None:
        async with AxiomBot(self.discord_ready) as bot:
            self.assertEqual((await self.client.head("/ready")).status, 503)
            self.discord_ready.set()
            self.assertEqual((await self.client.head("/ready")).status, 200)

            await bot.on_disconnect()
            self.assertEqual((await self.client.head("/ready")).status, 503)
            self.assertEqual((await self.client.head("/health")).status, 200)

            with patch.object(bot, "is_ready", return_value=True):
                await bot.on_resumed()
            response = await self.client.get("/ready")
            self.assertEqual(response.status, 200)
            self.assertTrue((await response.json())["discord_ready"])


if __name__ == "__main__":
    unittest.main()
