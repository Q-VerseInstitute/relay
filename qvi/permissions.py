"""Permission checks: who may operate the QVI communication system."""
from __future__ import annotations

import discord

from .config import Settings


def is_operator(interaction: discord.Interaction, settings: Settings) -> bool:
    """Return True if the invoking user may use /qvi commands.

    A user is authorised when they are the guild owner, an explicitly listed
    user ID, or hold at least one of the configured operator roles.
    """
    if interaction.guild is None:
        return False

    user = interaction.user
    if user.id in settings.allowed_user_ids:
        return True
    if interaction.guild.owner_id == user.id:
        return True

    member = interaction.user
    if not isinstance(member, discord.Member):
        member = interaction.guild.get_member(user.id)
    if member is None:
        return False

    return any(role.id in settings.allowed_role_ids for role in member.roles)
