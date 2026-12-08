"""
main.py — Axiom bot entry point.
Initialises logging, database, loads config, boots the bot.
"""

import asyncio
import logging
import logging.handlers
import os
import sys

from aiohttp import web

from bot.client import AxiomBot
from config import CONFIG
from core.database import db


async def health_check(_request: web.Request) -> web.Response:
    return web.json_response(
        {
            "service": "axiom-bot-python",
            "status": "ok",
            "message": "Axiom is running. Discord commands are the primary interface.",
        }
    )


def create_web_app(discord_ready: asyncio.Event) -> web.Application:
    async def readiness_check(_request: web.Request) -> web.Response:
        ready = discord_ready.is_set()
        return web.json_response(
            {"service": "axiom-bot-python", "discord_ready": ready},
            status=200 if ready else 503,
        )

    app = web.Application()
    app.router.add_get("/", health_check)
    app.router.add_get("/health", health_check)
    app.router.add_get("/ping", health_check)
    app.router.add_get("/ready", readiness_check)
    return app


async def start_web_server(discord_ready: asyncio.Event) -> web.AppRunner:
    app = create_web_app(discord_ready)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logging.getLogger("axiom.main").info("Web server started on port %d", port)
    return runner


def setup_logging() -> None:
    os.makedirs("logs", exist_ok=True)

    fmt = logging.Formatter(
        fmt="%(asctime)s [%(levelname)-8s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.handlers.RotatingFileHandler(
        filename="logs/axiom.log",
        maxBytes=CONFIG.log_max_bytes,
        backupCount=CONFIG.log_backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(getattr(logging, CONFIG.log_level.upper(), logging.INFO))
    root.addHandler(file_handler)
    root.addHandler(console_handler)

    logging.getLogger("discord.gateway").setLevel(logging.WARNING)
    logging.getLogger("discord.http").setLevel(logging.WARNING)


async def main() -> None:
    setup_logging()
    log = logging.getLogger("axiom.main")
    log.info("Axiom starting up...")

    discord_ready = asyncio.Event()
    web_runner = await start_web_server(discord_ready)

    try:
        # Connect database
        db.connect()
        log.info("Database ready.")

        retry_delay = 60
        max_delay = 300

        while True:
            try:
                async with AxiomBot(discord_ready) as bot:
                    try:
                        await bot.start(CONFIG.token)
                    finally:
                        discord_ready.clear()

            except Exception as e:
                if "429" in str(e) or "Too Many Requests" in str(e):
                    log.warning(
                        "Rate limited by Discord. Waiting %ds before retry...",
                        retry_delay,
                    )
                    await asyncio.sleep(retry_delay)
                    retry_delay = min(retry_delay * 2, max_delay)
                else:
                    log.exception("Bot crashed. Restarting in 60s: %s", e)
                    retry_delay = 60
                    await asyncio.sleep(60)
    finally:
        db.close()
        await web_runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
