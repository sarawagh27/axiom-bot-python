"""Load the extensions that provide Axiom's supported Discord commands."""

import logging

from discord.ext import commands

log = logging.getLogger("axiom.loader")

_EXTENSIONS = (
    "cogs.admin",
    "cogs.alerts",
    "cogs.ghostping",
    "cogs.guild_settings",
    "cogs.massghost",
    "cogs.pingbomb",
    "cogs.schedule",
    "cogs.utility",
)


async def load_all_cogs(bot: commands.Bot) -> None:
    """Load the supported extensions before Discord command sync."""
    loaded: list[str] = []
    failed: list[tuple[str, Exception]] = []

    for ext in _EXTENSIONS:
        try:
            await bot.load_extension(ext)
            loaded.append(ext)
            log.debug("Loaded cog: %s", ext)
        except Exception as exc:
            failed.append((ext, exc))
            log.exception("Failed to load cog %s", ext)

    log.info(
        "Cog loading complete - loaded: %d, failed: %d",
        len(loaded),
        len(failed),
    )

    if failed:
        names = ", ".join(name for name, _ in failed)
        log.warning("Cogs that failed to load: %s", names)
