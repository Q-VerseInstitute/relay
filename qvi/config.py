"""Configuration loading: ``.env`` settings and the JSON app config."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# Project root = directory containing the `qvi` package (i.e. one level up).
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve(path: Path) -> Path:
    """Anchor relative paths to PROJECT_ROOT so the bot works from any CWD."""
    if not path.is_absolute():
        return PROJECT_ROOT / path
    return path


def _split_ids(raw: str | None) -> list[int]:
    """Parse a comma/semicolon/space separated list of numeric IDs."""
    if not raw:
        return []
    ids: list[int] = []
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part.isdigit():
            ids.append(int(part))
    # de-duplicate, preserving order
    return list(dict.fromkeys(ids))


@dataclass(frozen=True)
class Settings:
    """Runtime settings sourced from environment variables."""

    token: str
    guild_ids: list[int] = field(default_factory=list)
    allowed_user_ids: list[int] = field(default_factory=list)
    allowed_role_ids: list[int] = field(default_factory=list)
    default_channel_ids: list[int] = field(default_factory=list)
    config_file: Path = Path("config.json")
    database_file: Path = Path("data/qvi.db")
    log_file: Path = Path("logs/qvi.log")


def load_settings(env_path: Path | None = None) -> Settings:
    """Load ``.env`` (or ``env_path``) and build a :class:`Settings` instance."""
    load_dotenv(dotenv_path=env_path)

    return Settings(
        token=os.getenv("DISCORD_TOKEN", "").strip(),
        guild_ids=_split_ids(os.getenv("GUILD_IDS")),
        allowed_user_ids=_split_ids(os.getenv("ALLOWED_USER_IDS")),
        allowed_role_ids=_split_ids(os.getenv("ALLOWED_ROLE_IDS")),
        default_channel_ids=_split_ids(os.getenv("DEFAULT_CHANNEL_IDS")),
        config_file=_resolve(Path(os.getenv("CONFIG_FILE", "config.json"))),
        database_file=_resolve(Path(os.getenv("DATABASE_FILE", "data/qvi.db"))),
        log_file=_resolve(Path(os.getenv("LOG_FILE", "logs/qvi.log"))),
    )


def load_app_config(path: Path) -> dict[str, Any]:
    """Load and return the JSON application config as a plain dict."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"App config not found at {path.resolve()}. "
            "Copy/check the config.json shipped with the project."
        )
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)
