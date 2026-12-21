"""Entry point for the QVI Communication System bot."""
from __future__ import annotations

import asyncio

from qvi.bot import QVIBot
from qvi.commands import CommandsCog
from qvi.config import load_app_config, load_settings
from qvi.history import MessageHistory
from qvi.logging_setup import get_logger, setup_logging
from qvi.message_types import MessageTypeRegistry

from pathlib import Path

async def main() -> None:
    settings = load_settings(env_path=Path(".env"))
    if not settings.token:
        print(
            "ERROR: DISCORD_TOKEN is not set.\n"
            "Copy .env.example to .env and fill in your bot token."
        )
        return

    app_config = load_app_config(settings.config_file)
    registry = MessageTypeRegistry(app_config)
    setup_logging(settings.log_file)
    log = get_logger("main")

    history = MessageHistory(settings.database_file)
    await history.init()

    bot = QVIBot(settings, app_config, registry, history)
    await bot.add_cog(CommandsCog(bot))

    log.info("Starting QVI Communication System…")
    try:
        await bot.start(settings.token)
    finally:
        await bot.close()


if __name__ == "__main__":
    asyncio.run(main())
