from __future__ import annotations

import re

import discord

ROLE_RE = re.compile(r"<@&(\d+)>")
USER_RE = re.compile(r"<@!?(\d+)>")
CHANNEL_RE = re.compile(r"<#(\d+)>")

FORBIDDEN_TARGETS = ("@everyone", "@here")


def split_tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[,\s]+", text.strip()) if t]


def extract_ids(text: str | None, pattern: re.Pattern[str]) -> list[int]:
    """Return IDs found as ``<...>`` mentions or bare numbers in ``text``."""
    if not text:
        return []
    ids: list[int] = [int(m) for m in pattern.findall(text)]
    for token in split_tokens(text):
        if token.isdigit():
            ids.append(int(token))
    return list(dict.fromkeys(ids))


def contains_forbidden(text: str | None) -> bool:
    return bool(text) and any(f in text for f in FORBIDDEN_TARGETS)


async def resolve_roles(
    guild: discord.Guild,
    role: discord.Role | None,
    extra_roles: str | None,
) -> tuple[list[discord.Role], list[str]]:
    roles: list[discord.Role] = []
    errors: list[str] = []

    candidates: list[discord.Role] = []
    if role is not None:
        candidates.append(role)
    for rid in extract_ids(extra_roles, ROLE_RE):
        found = guild.get_role(rid)
        if found is None:
            errors.append(f"Role ID `{rid}` not found on this server.")
        else:
            candidates.append(found)

    for r in candidates:
        if r.id == guild.default_role.id or r.is_default():
            errors.append(f"Role `{r.name}` is @everyone and cannot be targeted.")
        else:
            roles.append(r)

    roles = list({r.id: r for r in roles}.values())
    return roles, errors


async def resolve_users(
    guild: discord.Guild,
    user: discord.User | discord.Member | None,
    extra_users: str | None,
) -> tuple[list[discord.User], list[str]]:
    users: list[discord.User] = []
    errors: list[str] = []

    if user is not None:
        users.append(user)

    for uid in extract_ids(extra_users, USER_RE):
        member = guild.get_member(uid)
        if member is None:
            try:
                member = await guild.fetch_member(uid)
            except discord.HTTPException:
                errors.append(f"User ID `{uid}` is not a member of this server.")
                continue
        users.append(member)

    users = list({u.id: u for u in users}.values())
    return users, errors


async def resolve_channels(
    guild: discord.Guild,
    channel: discord.TextChannel | None,
    extra_channels: str | None,
    default_channel_ids: list[int],
    fallback: discord.abc.Messageable,
) -> tuple[list[discord.TextChannel], list[str]]:
    channels: list[discord.TextChannel] = []
    errors: list[str] = []

    if channel is not None:
        channels.append(channel)

    for cid in extract_ids(extra_channels, CHANNEL_RE):
        found = guild.get_channel(cid)
        if found is None:
            errors.append(f"Channel `<#{cid}>` not found on this server.")
        elif not isinstance(found, discord.TextChannel):
            errors.append(f"Channel `<#{cid}>` is not a text channel.")
        else:
            channels.append(found)

    if not channels:
        for cid in default_channel_ids:
            found = guild.get_channel(cid)
            if isinstance(found, discord.TextChannel):
                channels.append(found)

    if not channels and isinstance(fallback, discord.TextChannel):
        channels.append(fallback)

    channels = list({c.id: c for c in channels}.values())
    return channels, errors


def mention_line(roles: list[discord.Role], users: list[discord.User]) -> str | None:
    mentions = [r.mention for r in roles] + [u.mention for u in users]
    return " ".join(mentions) if mentions else None
