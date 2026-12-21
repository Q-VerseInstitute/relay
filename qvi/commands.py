"""Slash commands for the QVI Communication System."""
from __future__ import annotations

import datetime as dt
import io
import re
import uuid
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from . import addressing
from .embeds import (
    build_message_embed,
    build_status_embed,
    set_ref,
)
from .logging_setup import get_logger
from .templates import TemplateStore

log = get_logger("commands")


def _short_ref() -> str:
    return f"QVI-{uuid.uuid4().hex[:8].upper()}"


def _parse_extra_fields(text: str | None) -> list[tuple[str, str]]:
    if not text:
        return []
    out: list[tuple[str, str]] = []
    for part in re.split(r"[\n;|]+", text):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            name, _, value = part.partition(":")
            out.append((name.strip(), value.strip()))
        else:
            out.append(("FIELD", part))
    return out


# ---------------------------------------------------------------------------
# Autocomplete callbacks (registry / templates live on the bot instance).
# ---------------------------------------------------------------------------
async def _autocomplete_type(interaction: discord.Interaction, current: str):
    reg = interaction.client.registry
    return [
        app_commands.Choice(name=k, value=k)
        for k in reg.type_keys()
        if current.lower() in k.lower()
    ][:25]


async def _autocomplete_priority(interaction: discord.Interaction, current: str):
    reg = interaction.client.registry
    return [
        app_commands.Choice(name=p.key, value=p.key)
        for p in reg.priorities()
        if current.lower() in p.key.lower()
    ][:25]


async def _autocomplete_template(interaction: discord.Interaction, current: str):
    store: TemplateStore = interaction.client.templates
    return [
        app_commands.Choice(name=t.label, value=t.name)
        for t in store.all()
        if current.lower() in t.name.lower() or current.lower() in t.label.lower()
    ][:25]


def _error_embed(title: str, lines: list[str]) -> discord.Embed:
    embed = discord.Embed(title=title, description="\n".join(f"• {l}" for l in lines),
                          color=0xD12D38, timestamp=dt.datetime.now(dt.timezone.utc))
    embed.set_author(name="[QVI::ERROR]")
    embed.set_footer(text="QVI // COMMUNICATION SYSTEM")
    return embed


def _dispatch_summary_embed(results: list[dict[str, Any]]) -> discord.Embed:
    ok = sum(1 for r in results if r["ok"])
    embed = discord.Embed(
        title="DISPATCH REPORT",
        description=f"{ok}/{len(results)} channel(s) delivered.",
        color=0x149B9F if ok == len(results) else 0xD6A43B,
        timestamp=dt.datetime.now(dt.timezone.utc),
    )
    embed.set_author(name="[QVI::SYSTEM]")
    for r in results:
        ch = r["channel"]
        status = "✔" if r["ok"] else "✘"
        detail = r["detail"] + (f"  (`{r['ref']}`)" if r["ok"] else "")
        embed.add_field(
            name=f"{status} #{ch.name}",
            value=detail[:1024],
            inline=False,
        )
    embed.set_footer(text="QVI // COMMUNICATION SYSTEM")
    return embed


def _plain_preview_embed(payload: dict[str, Any]) -> discord.Embed:
    embed = discord.Embed(
        title="PREVIEW — PLAIN MESSAGE",
        description=payload["message"],
        color=0x149B9F,
        timestamp=dt.datetime.now(dt.timezone.utc),
    )
    embed.set_author(name="[QVI::PLAIN]")
    if payload["recipients"]:
        embed.add_field(name="RECIPIENTS", value=payload["recipients"], inline=False)
    chans = ", ".join(f"#{c.name}" for c in payload["channels"])
    embed.add_field(name="CHANNELS", value=chans or "—", inline=False)
    embed.set_footer(text="QVI // COMMUNICATION SYSTEM")
    return embed


async def _dispatch(
    bot: commands.Bot,
    channels: list[discord.TextChannel],
    embed: discord.Embed | None,
    content: str | None,
    file_data: tuple[str, bytes] | None,
    allowed_mentions: discord.AllowedMentions,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for ch in channels:
        ref = _short_ref()
        e: discord.Embed | None = None
        if embed is not None:
            e = embed.copy()
            set_ref(e, ref)

        files = None
        if file_data is not None:
            name, data = file_data
            files = [discord.File(fp=io.BytesIO(data), filename=name)]

        try:
            if not ch.permissions_for(ch.guild.me).send_messages:
                results.append({
                    "channel": ch, "ok": False,
                    "detail": "Missing Send Messages permission", "ref": ref,
                })
                continue
            msg = await ch.send(
                content=content, embed=e, files=files,
                allowed_mentions=allowed_mentions,
            )
            results.append({
                "channel": ch, "ok": True, "detail": "Delivered",
                "ref": ref, "message": msg,
            })
        except discord.Forbidden:
            results.append({"channel": ch, "ok": False, "detail": "Forbidden", "ref": ref})
        except discord.HTTPException as exc:
            results.append({"channel": ch, "ok": False, "detail": f"HTTP error: {exc}", "ref": ref})
    return results


class SendConfirmView(discord.ui.View):
    """Confirmation UI shown before a /qvi send actually dispatches."""

    def __init__(self, bot: commands.Bot, payload: dict[str, Any]) -> None:
        super().__init__(timeout=300)
        self.bot = bot
        self.payload = payload
        self._settled = False

    async def _finish(self, interaction: discord.Interaction) -> None:
        self._settled = True
        for child in self.children:
            child.disabled = True
        try:
            await interaction.edit_original_response(view=self)
        except discord.HTTPException:
            pass

    @discord.ui.button(label="CONFIRM SEND", style=discord.ButtonStyle.success, emoji="📨")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self._settled:
            return
        await interaction.response.defer(ephemeral=True)

        p = self.payload
        results = await _dispatch(
            self.bot, p["channels"], p["embed"], p["content"],
            p["file_data"], p["allowed_mentions"],
        )

        created_at = dt.datetime.now(dt.timezone.utc).isoformat()
        for r in results:
            if not r["ok"] or r.get("message") is None:
                continue
            await self.bot.history.add(
                ref=r["ref"],
                internal_ref=p["internal_ref"],
                channel_id=r["channel"].id,
                channel_name=r["channel"].name,
                message_id=r["message"].id,
                author_id=p["author_id"],
                author_name=p["author_name"],
                issued_by=p["issued_by"],
                msg_type=p["msg_type"],
                priority=p["priority"],
                title=p["title"],
                content=p["message"],
                recipients=p["recipients"],
                extra_fields=p["extra_fields"],
                created_at=created_at,
            )
            log.info(
                "Dispatched %s -> #%s by %s",
                r["ref"], r["channel"].name, p["author_name"],
            )

        await self._finish(interaction)
        await interaction.followup.send(embed=_dispatch_summary_embed(results), ephemeral=True)

    @discord.ui.button(label="CANCEL", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self._settled:
            return
        self._settled = True
        await interaction.response.edit_message(
            content="⏹ Dispatch cancelled — no messages were sent.", view=None
        )

    async def on_timeout(self) -> None:
        try:
            if self.message and not self._settled:
                for child in self.children:
                    child.disabled = True
                await self.message.edit(view=self)
        except discord.HTTPException:
            pass


class MessageContentModal(discord.ui.Modal, title="QVI // MESSAGE COMPOSER"):
    """Modal that collects the free-text content of a message.

    Type, priority and template stay as slash-command options (they are
    choice-based); the free-text fields live here. Discord caps a modal at
    5 text inputs, which is exactly what this needs.
    """

    def __init__(
        self,
        cog: "CommandsCog",
        *,
        mode: str,
        msg_type: str,
        priority: str | None,
        channel: discord.TextChannel | None,
        extra_channels: str | None,
        role: discord.Role | None,
        extra_roles: str | None,
        user: discord.User | None,
        extra_users: str | None,
        attachment: discord.Attachment | None,
        title_default: str = "",
        message_default: str = "",
    ) -> None:
        super().__init__(timeout=600)
        self.cog = cog
        self.mode = mode
        self.msg_type = msg_type
        self.priority = priority
        self.channel = channel
        self.extra_channels = extra_channels
        self.role = role
        self.extra_roles = extra_roles
        self.user = user
        self.extra_users = extra_users
        self.attachment = attachment

        self.title_input = discord.ui.TextInput(
            label="Title", style=discord.TextStyle.short, required=False,
            default=title_default[:256], max_length=256,
            placeholder="Custom title (blank = type default)",
        )
        self.message = discord.ui.TextInput(
            label="Message", style=discord.TextStyle.long, required=True,
            default=message_default[:4000], max_length=4000,
            placeholder="Message body",
        )
        self.issued_by = discord.ui.TextInput(
            label="Issued By", style=discord.TextStyle.short, required=False,
            max_length=256, placeholder="Blank = your Discord name",
        )
        self.internal_id = discord.ui.TextInput(
            label="Internal ID", style=discord.TextStyle.short, required=False,
            max_length=256, placeholder="Optional document/event ID",
        )
        self.fields = discord.ui.TextInput(
            label="Extra Fields", style=discord.TextStyle.long, required=False,
            max_length=1024, placeholder="Name: Value | Name2: Value2",
        )
        self.add_item(self.title_input)
        self.add_item(self.message)
        self.add_item(self.issued_by)
        self.add_item(self.internal_id)
        self.add_item(self.fields)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        payload = await self.cog._build_payload(
            interaction,
            msg_type=self.msg_type,
            title=self.title_input.value.strip() or None,
            message=self.message.value,
            issued_by=self.issued_by.value.strip() or None,
            internal_id=self.internal_id.value.strip() or None,
            fields=self.fields.value.strip() or None,
            priority=self.priority,
            channel=self.channel,
            extra_channels=self.extra_channels,
            role=self.role,
            extra_roles=self.extra_roles,
            user=self.user,
            extra_users=self.extra_users,
            attachment=self.attachment,
        )
        if payload["fatal"]:
            await interaction.followup.send(
                embed=_error_embed("DISPATCH ABORTED", payload["fatal"]), ephemeral=True
            )
            return
        await self.cog._show_preview(interaction, payload, mode=self.mode)


class EditMessageModal(discord.ui.Modal, title="QVI // EDIT MESSAGE"):
    """Modal for editing an already-dispatched message, pre-filled from history."""

    def __init__(self, bot: commands.Bot, rec: dict[str, Any]) -> None:
        super().__init__(timeout=600)
        self.bot = bot
        self.rec = rec

        old_issued_by = rec.get("issued_by") or rec["author_name"]

        self.title_input = discord.ui.TextInput(
            label="Title", style=discord.TextStyle.short, required=False,
            default=(rec["title"] or "")[:256], max_length=256,
        )
        self.message = discord.ui.TextInput(
            label="Message", style=discord.TextStyle.long, required=False,
            default=(rec["content"] or "")[:4000], max_length=4000,
        )
        self.priority = discord.ui.TextInput(
            label="Priority", style=discord.TextStyle.short, required=False,
            default=(rec["priority"] or "")[:32], max_length=32,
        )
        self.issued_by = discord.ui.TextInput(
            label="Issued By", style=discord.TextStyle.short, required=False,
            default=(old_issued_by or "")[:256], max_length=256,
        )
        self.add_item(self.title_input)
        self.add_item(self.message)
        self.add_item(self.priority)
        self.add_item(self.issued_by)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        await self._apply(interaction)

    async def _apply(self, interaction: discord.Interaction) -> None:
        rec = self.rec
        registry = self.bot.registry

        new_title = self.title_input.value.strip() or rec["title"]
        new_message = self.message.value.strip() or rec["content"]
        new_priority = self.priority.value.strip() or rec["priority"]
        new_issued_by = self.issued_by.value.strip() or (rec.get("issued_by") or rec["author_name"])

        if new_priority not in registry.priority_keys():
            await interaction.followup.send(
                embed=_error_embed("EDIT ABORTED", [f"Unknown priority: `{new_priority}`."]),
                ephemeral=True,
            )
            return

        if (
            new_title == rec["title"]
            and new_message == rec["content"]
            and new_priority == rec["priority"]
            and new_issued_by == (rec.get("issued_by") or rec["author_name"])
        ):
            await interaction.followup.send(content="No changes detected.", ephemeral=True)
            return

        channel = interaction.guild.get_channel(rec["channel_id"])
        if not isinstance(channel, discord.TextChannel):
            await interaction.followup.send(
                embed=_error_embed("EDIT ABORTED", ["The target channel no longer exists."]),
                ephemeral=True,
            )
            return

        try:
            msg = await channel.fetch_message(rec["message_id"])
        except discord.NotFound:
            await interaction.followup.send(
                embed=_error_embed("EDIT ABORTED", ["The original message was deleted."]),
                ephemeral=True,
            )
            return

        timestamp = rec["created_at"]
        try:
            timestamp = dt.datetime.fromisoformat(timestamp)
        except (ValueError, TypeError):
            timestamp = dt.datetime.now(dt.timezone.utc)

        embed = build_message_embed(
            registry,
            rec["msg_type"], new_title, new_message, new_priority,
            rec["recipients"], new_issued_by, rec["internal_ref"],
            rec.get("extra_fields") or [], timestamp,
        )
        set_ref(embed, rec["ref"])

        try:
            await msg.edit(embed=embed)
        except discord.HTTPException as exc:
            await interaction.followup.send(
                embed=_error_embed("EDIT FAILED", [str(exc)]), ephemeral=True
            )
            return

        await self.bot.history.update(
            rec["ref"], title=new_title, content=new_message,
            priority=new_priority, issued_by=new_issued_by,
        )
        log.info("Edited %s by %s", rec["ref"], interaction.user.id)
        await interaction.followup.send(
            content=f"✔ Message `{rec['ref']}` updated in #{channel.name}.", ephemeral=True
        )


class PlainMessageModal(discord.ui.Modal, title="QVI // PLAIN MESSAGE"):
    """Modal for a plain (non-embed) message."""

    def __init__(
        self,
        cog: "CommandsCog",
        *,
        channel: discord.TextChannel | None,
        extra_channels: str | None,
        role: discord.Role | None,
        extra_roles: str | None,
        user: discord.User | None,
        extra_users: str | None,
    ) -> None:
        super().__init__(timeout=600)
        self.cog = cog
        self.channel = channel
        self.extra_channels = extra_channels
        self.role = role
        self.extra_roles = extra_roles
        self.user = user
        self.extra_users = extra_users

        self.message = discord.ui.TextInput(
            label="Message", style=discord.TextStyle.long, required=True,
            max_length=2000, placeholder="Plain text message (Discord limit: 2000 chars)",
        )
        self.add_item(self.message)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)

        guild = interaction.guild
        fatal: list[str] = []
        warnings: list[str] = []

        if addressing.contains_forbidden(self.extra_roles) or addressing.contains_forbidden(self.extra_users):
            fatal.append("Targeting @everyone / @here is forbidden.")

        roles, role_errs = await addressing.resolve_roles(guild, self.role, self.extra_roles)
        users, user_errs = await addressing.resolve_users(guild, self.user, self.extra_users)
        warnings.extend(role_errs)
        warnings.extend(user_errs)

        channels, chan_errs = await addressing.resolve_channels(
            guild, self.channel, self.extra_channels,
            self.cog.bot.settings.default_channel_ids, interaction.channel,
        )
        warnings.extend(chan_errs)
        if not channels:
            fatal.append("No target channel could be resolved.")

        text = self.message.value.strip()
        if not text:
            fatal.append("The message must not be empty.")

        mention_line = addressing.mention_line(roles, users)
        content = f"{mention_line}\n{text}" if mention_line else text
        if text and len(content) > 2000:
            fatal.append(f"Message too long ({len(content)} chars incl. mentions; max 2000).")

        if fatal:
            await interaction.followup.send(
                embed=_error_embed("DISPATCH ABORTED", fatal), ephemeral=True
            )
            return

        allowed_mentions = discord.AllowedMentions(
            everyone=False, roles=roles, users=users, replied_user=False
        )

        payload = {
            "fatal": [],
            "warnings": warnings,
            "plain": True,
            "channels": channels,
            "embed": None,
            "content": content,
            "file_data": None,
            "allowed_mentions": allowed_mentions,
            "internal_ref": None,
            "author_id": interaction.user.id,
            "author_name": getattr(interaction.user, "display_name", None) or interaction.user.name,
            "issued_by": None,
            "msg_type": "PLAIN",
            "priority": "NORMAL",
            "title": "",
            "message": text,
            "recipients": mention_line,
            "extra_fields": [],
        }
        await self.cog._show_preview(interaction, payload, mode="send")


class EditPlainMessageModal(discord.ui.Modal, title="QVI // EDIT PLAIN MESSAGE"):
    """Modal for editing a dispatched plain (non-embed) message."""

    def __init__(self, bot: commands.Bot, rec: dict[str, Any]) -> None:
        super().__init__(timeout=600)
        self.bot = bot
        self.rec = rec
        self.message = discord.ui.TextInput(
            label="Message", style=discord.TextStyle.long, required=False,
            default=(rec["content"] or "")[:2000], max_length=2000,
        )
        self.add_item(self.message)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        await self._apply(interaction)

    async def _apply(self, interaction: discord.Interaction) -> None:
        rec = self.rec
        new_text = self.message.value.strip() or rec["content"]

        if new_text == rec["content"]:
            await interaction.followup.send(content="No changes detected.", ephemeral=True)
            return

        recipients = rec.get("recipients")
        new_content = f"{recipients}\n{new_text}" if recipients else new_text
        if len(new_content) > 2000:
            await interaction.followup.send(
                embed=_error_embed("EDIT FAILED", ["Message too long (max 2000 chars incl. mentions)."]),
                ephemeral=True,
            )
            return

        channel = interaction.guild.get_channel(rec["channel_id"])
        if not isinstance(channel, discord.TextChannel):
            await interaction.followup.send(
                embed=_error_embed("EDIT ABORTED", ["The target channel no longer exists."]),
                ephemeral=True,
            )
            return

        try:
            msg = await channel.fetch_message(rec["message_id"])
        except discord.NotFound:
            await interaction.followup.send(
                embed=_error_embed("EDIT ABORTED", ["The original message was deleted."]),
                ephemeral=True,
            )
            return

        try:
            await msg.edit(content=new_content)
        except discord.HTTPException as exc:
            await interaction.followup.send(
                embed=_error_embed("EDIT FAILED", [str(exc)]), ephemeral=True
            )
            return

        await self.bot.history.update(rec["ref"], content=new_text)
        log.info("Edited plain %s by %s", rec["ref"], interaction.user.id)
        await interaction.followup.send(
            content=f"✔ Message `{rec['ref']}` updated in #{channel.name}.", ephemeral=True
        )


class CommandsCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    qvi = app_commands.Group(name="qvi", description="QVI Communication System")

    # ------------------------------------------------------------------ build
    async def _build_payload(
        self,
        interaction: discord.Interaction,
        *,
        msg_type: str | None,
        title: str | None,
        message: str | None,
        issued_by: str | None,
        internal_id: str | None,
        fields: str | None,
        priority: str | None,
        channel: discord.TextChannel | None,
        extra_channels: str | None,
        role: discord.Role | None,
        extra_roles: str | None,
        user: discord.User | None,
        extra_users: str | None,
        attachment: discord.Attachment | None,
    ) -> dict[str, Any]:
        registry = self.bot.registry
        settings = self.bot.settings
        guild = interaction.guild

        fatal: list[str] = []
        warnings: list[str] = []

        # --- type / priority / content validation --------------------------
        if not msg_type:
            fatal.append("Provide a message `type`.")
        elif not registry.has_type(msg_type):
            fatal.append(f"Unknown message type: `{msg_type}`.")

        if priority and priority not in registry.priority_keys():
            fatal.append(f"Unknown priority: `{priority}`.")
        effective_priority = priority or registry.default_priority().key

        if not message or not message.strip():
            fatal.append("The message must not be empty.")
        message = (message or "").strip()

        if addressing.contains_forbidden(extra_roles) or addressing.contains_forbidden(extra_users):
            fatal.append("Targeting @everyone / @here is forbidden.")

        if fatal:
            return {"fatal": fatal, "warnings": warnings}

        # --- recipients -----------------------------------------------------
        roles, role_errs = await addressing.resolve_roles(guild, role, extra_roles)
        users, user_errs = await addressing.resolve_users(guild, user, extra_users)
        warnings.extend(role_errs)
        warnings.extend(user_errs)

        recipients_display = addressing.mention_line(roles, users)
        content = recipients_display  # carries the actual pings

        allowed_mentions = discord.AllowedMentions(
            everyone=False, roles=roles, users=users, replied_user=False
        )

        # --- channels -------------------------------------------------------
        channels, chan_errs = await addressing.resolve_channels(
            guild, channel, extra_channels,
            settings.default_channel_ids, interaction.channel,
        )
        warnings.extend(chan_errs)
        if not channels:
            fatal.append("No target channel could be resolved.")

        # --- attachment -----------------------------------------------------
        file_data: tuple[str, bytes] | None = None
        if attachment is not None:
            try:
                data = await attachment.read()
                file_data = (attachment.filename, data)
            except discord.HTTPException:
                warnings.append("Could not download the attachment; sending without it.")

        if fatal:
            return {"fatal": fatal, "warnings": warnings}

        extra_fields = _parse_extra_fields(fields)
        author_name = getattr(interaction.user, "display_name", None) or interaction.user.name
        issued_by = (issued_by or "").strip() or author_name

        embed = build_message_embed(
            registry,
            msg_type,
            title,
            message,
            effective_priority,
            recipients_display,
            issued_by,
            internal_id,
            extra_fields,
            dt.datetime.now(dt.timezone.utc),
        )

        return {
            "fatal": [],
            "warnings": warnings,
            "channels": channels,
            "embed": embed,
            "content": content,
            "file_data": file_data,
            "allowed_mentions": allowed_mentions,
            "internal_ref": internal_id,
            "author_id": interaction.user.id,
            "author_name": author_name,
            "issued_by": issued_by,
            "msg_type": msg_type,
            "priority": effective_priority,
            "title": title or registry.type(msg_type).title,
            "message": message,
            "recipients": recipients_display,
            "extra_fields": extra_fields,
        }

    # ------------------------------------------------------------ prefill
    async def _prefill(
        self,
        interaction: discord.Interaction,
        msg_type: str | None,
        priority: str | None,
        template: str | None,
    ) -> tuple[str, str | None, str, str] | None:
        """Resolve template -> effective type/priority + title/message defaults.

        Sends an ephemeral error and returns None on failure.
        """
        eff_type = msg_type
        eff_priority = priority
        title_default = ""
        message_default = ""

        if template:
            t = self.bot.templates.get(template)
            if t is None:
                await interaction.response.send_message(
                    embed=_error_embed("INVALID TEMPLATE", [f"Unknown template: `{template}`."]),
                    ephemeral=True,
                )
                return None
            eff_type = eff_type or t.msg_type
            eff_priority = eff_priority or t.priority
            title_default = t.title
            message_default = t.content

        if not eff_type:
            await interaction.response.send_message(
                embed=_error_embed("MISSING TYPE", ["Provide a `type` or a `template`."]),
                ephemeral=True,
            )
            return None
        if not self.bot.registry.has_type(eff_type):
            await interaction.response.send_message(
                embed=_error_embed("INVALID TYPE", [f"Unknown message type: `{eff_type}`."]),
                ephemeral=True,
            )
            return None
        if eff_priority and eff_priority not in self.bot.registry.priority_keys():
            await interaction.response.send_message(
                embed=_error_embed("INVALID PRIORITY", [f"Unknown priority: `{eff_priority}`."]),
                ephemeral=True,
            )
            return None

        return eff_type, eff_priority, title_default, message_default

    # ------------------------------------------------------------ preview
    async def _show_preview(
        self, interaction: discord.Interaction, payload: dict[str, Any], *, mode: str = "send"
    ) -> None:
        if payload.get("plain"):
            preview_embed = _plain_preview_embed(payload)
        else:
            preview_embed = payload["embed"].copy()
            set_ref(preview_embed, "PREVIEW" if mode == "preview" else "AWAITING DISPATCH")

        if mode == "send":
            view = SendConfirmView(self.bot, payload)
            await interaction.followup.send(
                content="**PREVIEW** — review the message, then confirm or cancel.",
                embed=preview_embed,
                view=view,
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                content="**PREVIEW** — this message was not dispatched.",
                embed=preview_embed,
                ephemeral=True,
            )

        if payload["warnings"]:
            await interaction.followup.send(
                embed=_error_embed("WARNINGS", payload["warnings"]), ephemeral=True
            )

    # ------------------------------------------------------------------ send
    @qvi.command(name="send", description="Dispatch an official QVI message.")
    @app_commands.rename(msg_type="type")
    @app_commands.describe(
        msg_type="Message type",
        template="Prepared template to pre-fill the composer",
        channel="Primary destination channel",
        extra_channels="Extra channels: #mentions or IDs, comma/space separated",
        role="Role to address",
        extra_roles="Extra roles: @mentions or IDs, comma/space separated",
        user="User to address",
        extra_users="Extra users: @mentions or IDs, comma/space separated",
        priority="Message priority (defaults to NORMAL)",
        attachment="File to attach to the message",
    )
    @app_commands.autocomplete(
        msg_type=_autocomplete_type,
        priority=_autocomplete_priority,
        template=_autocomplete_template,
    )
    async def send_cmd(
        self,
        interaction: discord.Interaction,
        msg_type: str | None = None,
        priority: str | None = None,
        template: str | None = None,
        channel: discord.TextChannel | None = None,
        extra_channels: str | None = None,
        role: discord.Role | None = None,
        extra_roles: str | None = None,
        user: discord.User | None = None,
        extra_users: str | None = None,
        attachment: discord.Attachment | None = None,
    ) -> None:
        prefill = await self._prefill(interaction, msg_type, priority, template)
        if prefill is None:
            return
        eff_type, eff_priority, title_default, message_default = prefill

        modal = MessageContentModal(
            self,
            mode="send",
            msg_type=eff_type,
            priority=eff_priority,
            channel=channel,
            extra_channels=extra_channels,
            role=role,
            extra_roles=extra_roles,
            user=user,
            extra_users=extra_users,
            attachment=attachment,
            title_default=title_default,
            message_default=message_default,
        )
        await interaction.response.send_modal(modal)

    # --------------------------------------------------------------- preview
    @qvi.command(name="preview", description="Preview a QVI message without sending it.")
    @app_commands.rename(msg_type="type")
    @app_commands.describe(
        msg_type="Message type",
        template="Prepared template",
        role="Role to address",
        extra_roles="Extra roles: @mentions or IDs",
        user="User to address",
        extra_users="Extra users: @mentions or IDs",
        priority="Message priority",
    )
    @app_commands.autocomplete(
        msg_type=_autocomplete_type,
        priority=_autocomplete_priority,
        template=_autocomplete_template,
    )
    async def preview_cmd(
        self,
        interaction: discord.Interaction,
        msg_type: str | None = None,
        priority: str | None = None,
        template: str | None = None,
        role: discord.Role | None = None,
        extra_roles: str | None = None,
        user: discord.User | None = None,
        extra_users: str | None = None,
    ) -> None:
        prefill = await self._prefill(interaction, msg_type, priority, template)
        if prefill is None:
            return
        eff_type, eff_priority, title_default, message_default = prefill

        modal = MessageContentModal(
            self,
            mode="preview",
            msg_type=eff_type,
            priority=eff_priority,
            channel=None,
            extra_channels=None,
            role=role,
            extra_roles=extra_roles,
            user=user,
            extra_users=extra_users,
            attachment=None,
            title_default=title_default,
            message_default=message_default,
        )
        await interaction.response.send_modal(modal)

    # ----------------------------------------------------------------- plain
    @qvi.command(name="plain", description="Send a plain text message (no embed).")
    @app_commands.describe(
        channel="Primary destination channel",
        extra_channels="Extra channels: #mentions or IDs, comma/space separated",
        role="Role to address",
        extra_roles="Extra roles: @mentions or IDs",
        user="User to address",
        extra_users="Extra users: @mentions or IDs",
    )
    async def plain_cmd(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
        extra_channels: str | None = None,
        role: discord.Role | None = None,
        extra_roles: str | None = None,
        user: discord.User | None = None,
        extra_users: str | None = None,
    ) -> None:
        modal = PlainMessageModal(
            self,
            channel=channel,
            extra_channels=extra_channels,
            role=role,
            extra_roles=extra_roles,
            user=user,
            extra_users=extra_users,
        )
        await interaction.response.send_modal(modal)

    # --------------------------------------------------------------- history
    @qvi.command(name="history", description="List recently dispatched messages.")
    @app_commands.describe(limit="How many entries to show (max 25)")
    async def history_cmd(self, interaction: discord.Interaction, limit: int = 10) -> None:
        await interaction.response.defer(ephemeral=True)
        records = await self.bot.history.list_recent(limit)
        if not records:
            await interaction.followup.send("No messages on record.", ephemeral=True)
            return

        embed = discord.Embed(
            title="QVI // MESSAGE HISTORY",
            color=0x149B9F,
            timestamp=dt.datetime.now(dt.timezone.utc),
        )
        embed.set_author(name="[QVI::SYSTEM]")
        lines: list[str] = []
        for r in records:
            title = r["title"] or r["content"][:40]
            lines.append(
                f"`{r['ref']}` · `{r['msg_type']}` · **{title}** · "
                f"#{r['channel_name']} · {r['created_at'][:16].replace('T', ' ')}"
            )
        embed.description = "\n".join(lines)[:4096]
        embed.set_footer(text="QVI // SYSTEM JOURNAL")
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ------------------------------------------------------------------ edit
    @qvi.command(name="edit", description="Edit a previously dispatched message.")
    @app_commands.describe(ref="The message REF to edit")
    async def edit_cmd(self, interaction: discord.Interaction, ref: str) -> None:
        rec = await self.bot.history.get_by_ref(ref.strip())
        if rec is None:
            await interaction.response.send_message(
                embed=_error_embed("EDIT ABORTED", [f"No message with REF `{ref}`."]),
                ephemeral=True,
            )
            return
        if rec["msg_type"] == "PLAIN":
            await interaction.response.send_modal(EditPlainMessageModal(self.bot, rec))
        else:
            await interaction.response.send_modal(EditMessageModal(self.bot, rec))

    # ---------------------------------------------------------------- delete
    @qvi.command(name="delete", description="Delete a previously dispatched message.")
    @app_commands.describe(ref="The message REF to delete")
    async def delete_cmd(self, interaction: discord.Interaction, ref: str) -> None:
        await interaction.response.defer(ephemeral=True)
        rec = await self.bot.history.get_by_ref(ref.strip())
        if rec is None:
            await interaction.followup.send(
                embed=_error_embed("DELETE ABORTED", [f"No message with REF `{ref}`."]),
                ephemeral=True,
            )
            return

        channel = interaction.guild.get_channel(rec["channel_id"])
        if isinstance(channel, discord.TextChannel):
            try:
                msg = await channel.fetch_message(rec["message_id"])
                await msg.delete()
            except discord.NotFound:
                pass
            except discord.HTTPException as exc:
                await interaction.followup.send(
                    embed=_error_embed("DELETE FAILED", [str(exc)]), ephemeral=True
                )
                return

        await self.bot.history.delete(rec["ref"])
        log.info("Deleted %s by %s", rec["ref"], interaction.user.id)
        await interaction.followup.send(
            content=f"✔ Message `{rec['ref']}` deleted.", ephemeral=True
        )

    # ------------------------------------------------------------- templates
    @qvi.command(name="templates", description="List available message templates.")
    async def templates_cmd(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        templates: list = self.bot.templates.all()
        if not templates:
            await interaction.followup.send("No templates configured.", ephemeral=True)
            return

        embed = discord.Embed(
            title="QVI // MESSAGE TEMPLATES",
            color=0x167B7E,
            timestamp=dt.datetime.now(dt.timezone.utc),
        )
        embed.set_author(name="[QVI::SYSTEM]")
        for t in templates:
            embed.add_field(
                name=t.label,
                value=f"`{t.name}` · {t.msg_type} · {t.priority}\n{t.content[:200]}",
                inline=False,
            )
        embed.set_footer(text="QVI // COMMUNICATION SYSTEM")
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ---------------------------------------------------------------- status
    @qvi.command(name="status", description="Show the state of the communication system.")
    async def status_cmd(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        bot = self.bot
        latency_ms = bot.latency * 1000 if bot.latency else 0.0
        uptime = "—"
        if getattr(bot, "start_time", None):
            delta = dt.datetime.now(dt.timezone.utc) - bot.start_time
            uptime = str(delta).split(".")[0]

        embed = build_status_embed(
            latency_ms=latency_ms,
            uptime=uptime,
            guild_count=len(bot.guilds),
            db_count=await bot.history.count(),
            type_count=len(bot.registry.type_keys()),
            template_count=len(bot.templates.all()),
            operator_role_count=len(bot.settings.allowed_role_ids),
            operator_user_count=len(bot.settings.allowed_user_ids),
        )
        await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CommandsCog(bot))
