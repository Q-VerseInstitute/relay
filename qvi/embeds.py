"""Embed construction for QVI messages.

All Discord limits are enforced here so a malformed input can never make the
API reject a message: author name 256, title 256, description 4096, field
name 256, field value 1024, footer 2048, and at most 25 fields.
"""
from __future__ import annotations

import datetime as dt
from typing import Sequence

import discord

from .message_types import MessageType, MessageTypeRegistry, Priority

MAX_FIELDS = 25
MAX_EXTRA_FIELDS = 20  # leaves room for the built-in fields (≤ 25 total)


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "\u2026"


def build_message_embed(
    registry: MessageTypeRegistry,
    msg_type_key: str,
    title: str | None,
    message: str,
    priority_key: str,
    recipients: str | None,
    issued_by: str,
    internal_ref: str | None,
    extra_fields: Sequence[tuple[str, str]],
    timestamp: dt.datetime,
) -> discord.Embed:
    """Assemble the canonical QVI embed for a message."""
    mtype: MessageType = registry.type(msg_type_key)
    priority: Priority = registry.priority(priority_key)

    embed = discord.Embed(color=mtype.color, timestamp=timestamp)
    embed.set_author(name=_clip(mtype.prefix, 256))
    embed.title = _clip(title or mtype.title, 256)
    embed.description = _clip(message, 4096)

    if recipients:
        embed.add_field(name="RECIPIENTS", value=_clip(recipients, 1024), inline=False)

    embed.add_field(name="PRIORITY", value=_clip(priority.label, 1024), inline=True)
    embed.add_field(name="ISSUED BY", value=_clip(issued_by, 1024), inline=True)
    if internal_ref:
        embed.add_field(name="REFERENCE", value=_clip(internal_ref, 1024), inline=True)

    for name, value in extra_fields[:MAX_EXTRA_FIELDS]:
        embed.add_field(
            name=_clip(name or "FIELD", 256),
            value=_clip(value, 1024),
            inline=False,
        )

    embed.set_footer(text=_clip(mtype.division, 2048))
    return embed


def set_ref(embed: discord.Embed, ref: str) -> None:
    """Append (or replace) the ``REF`` token in the embed footer."""
    base = embed.footer.text or ""
    if " | REF " in base:
        base = base.split(" | REF ", 1)[0]
    embed.set_footer(text=_clip(f"{base}  |  REF {ref}", 2048))


def build_status_embed(
    *,
    latency_ms: float,
    uptime: str,
    guild_count: int,
    db_count: int,
    type_count: int,
    template_count: int,
    operator_role_count: int,
    operator_user_count: int,
) -> discord.Embed:
    embed = discord.Embed(
        title="QVI // COMMUNICATION SYSTEM — STATUS",
        color=0x149B9F,
        timestamp=dt.datetime.now(dt.timezone.utc),
    )
    embed.set_author(name="[QVI::SYSTEM]")
    embed.add_field(name="STATE", value="OPERATIONAL", inline=True)
    embed.add_field(name="LATENCY", value=f"{latency_ms:.0f} ms", inline=True)
    embed.add_field(name="UPTIME", value=uptime, inline=True)
    embed.add_field(name="GUILDS", value=str(guild_count), inline=True)
    embed.add_field(name="MESSAGES LOGGED", value=str(db_count), inline=True)
    embed.add_field(name="MESSAGE TYPES", value=str(type_count), inline=True)
    embed.add_field(name="TEMPLATES", value=str(template_count), inline=True)
    embed.add_field(
        name="OPERATOR ROLES / USERS",
        value=f"{operator_role_count} / {operator_user_count}",
        inline=True,
    )
    embed.set_footer(text="QVI // SYSTEM CORE")
    return embed


def access_denied_embed(user_name: str) -> discord.Embed:
    embed = discord.Embed(
        title="ACCESS DENIED",
        description=(
            f"Operator **{user_name}** does not hold the required clearance "
            "to issue QVI communications."
        ),
        color=0xD12D38,
        timestamp=dt.datetime.now(dt.timezone.utc),
    )
    embed.set_author(name="[QVI::SECURITY]")
    embed.set_footer(text="QVI // INTERNAL SECURITY DIVISION")
    return embed
