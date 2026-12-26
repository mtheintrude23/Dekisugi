"""
cogs/moderation.py - Advanced Moderation System
Requires: discord.py >= 2.6 (Components V2: LayoutView, Container, TextDisplay,
Separator, ActionRow). Load with: await bot.load_extension("cogs.moderation")

The bot's own managed role (the one Discord creates when the bot is invited,
`guild.self_role`) is the single source of truth for what the bot may do:
every bot permission check and every role-hierarchy check uses that role.
"""

import asyncio
import logging
import math
import re
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Awaitable, Callable, Optional, Union

import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #
# If the project already has a database, replace the inside of ModStore with it.
DB_PATH = Path("data/moderation.sqlite3")
CONFIRM_TIMEOUT = 60.0          # seconds before a confirmation expires
PAGE_SIZE = 5                   # warnings per page
E_PER_STEP = 3                  # each "Sure" click stretches the header by 3 more E's
STEPS_NON_ADMIN = 5             # clicks needed without the matching permission
FINAL_TEXT = "# HONEY, WHO DO YOU THINK YOU ARE?"
DEFAULT_REASON = "No reason provided"
NO_PERMS = "You lack permissions: "      # prefix of the "user lacks permission" guard error
MAX_TIMEOUT = timedelta(days=28)
NO_MENTIONS = discord.AllowedMentions.none()

SUCCESS, FAILED, CANCELLED, EXPIRED = "SUCCESS", "FAILED", "CANCELLED", "EXPIRED"

RED = discord.Colour.red()
GREEN = discord.Colour.green()
ORANGE = discord.Colour.orange()
GREY = discord.Colour.dark_grey()
BLURPLE = discord.Colour.blurple()


ACTION_EMOJI = {
    "TIMEOUT": "⏳", "UNTIMEOUT": "⏳", "BAN": "🔨", "UNBAN": "🔓", "KICK": "👢",
    "VOICE MUTE": "🔇", "VOICE UNMUTE": "🔊", "WARN": "⚠️", "CLEARWARN": "🧹",
    "PURGE": "🗑️", "LOCK": "🔒", "UNLOCK": "🔓", "SLOWMODE": "🐌",
    "NICKNAME": "✏️", "SOFTBAN": "🔨", "SET LOG CHANNEL": "⚙️",
}


class ModError(Exception):
    """Business-logic error; the message is shown directly to the user."""


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def clip(text: Optional[str], limit: int = 500) -> str:
    text = (text or DEFAULT_REASON).strip() or DEFAULT_REASON
    return text[:limit]


def audit(ctx: commands.Context, reason: str) -> str:
    return f"{ctx.author} ({ctx.author.id}): {reason}"[:512]


def pretty(names) -> str:
    return ", ".join(n.replace("_", " ") for n in names)


def has_perm(perms: discord.Permissions, name: str) -> bool:
    return perms.administrator or bool(getattr(perms, name, False))


def bot_role_perms(guild: discord.Guild, channel=None) -> Optional[discord.Permissions]:
    """Permissions of the bot's managed role (optionally within a channel), or None if it has no role."""
    role = guild.self_role
    if role is None:
        return None
    return channel.permissions_for(role) if channel else role.permissions


def notice(title: str, body: str = "", colour: Optional[discord.Colour] = None) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView(timeout=None)
    children: list = [discord.ui.TextDisplay(f"## {title}")]
    if body:
        children += [discord.ui.Separator(), discord.ui.TextDisplay(body)]
    view.add_item(discord.ui.Container(*children, accent_colour=colour))
    return view


# Vietnamese unit aliases are still accepted as input.
_UNITS = {
    "s": 1, "sec": 1, "secs": 1, "giây": 1, "giay": 1,
    "m": 60, "min": 60, "mins": 60, "phút": 60, "phut": 60,
    "h": 3600, "hr": 3600, "hrs": 3600, "giờ": 3600, "gio": 3600,
    "d": 86400, "day": 86400, "days": 86400, "ngày": 86400, "ngay": 86400,
}


def parse_duration(text: str) -> timedelta:
    text = unicodedata.normalize("NFC", text.strip().lower())
    if not re.fullmatch(r"(?:\d+\s*[^\W\d_]+\s*)+", text):
        raise ModError("Invalid duration. Examples: `30s`, `10m`, `2h`, `1d`, `1h30m`.")
    total = 0
    for number, unit in re.findall(r"(\d+)\s*([^\W\d_]+)", text):
        if unit not in _UNITS:
            raise ModError(f"Unsupported unit `{unit}` (use s, m, h, d).")
        total += int(number) * _UNITS[unit]
    delta = timedelta(seconds=total)
    if delta <= timedelta(0):
        raise ModError("Duration must be greater than 0.")
    if delta > MAX_TIMEOUT:
        raise ModError("Discord allows a maximum timeout of 28 days.")
    return delta


def format_td(td: timedelta) -> str:
    s = int(td.total_seconds())
    parts = []
    for label, size in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        value, s = divmod(s, size)
        if value:
            parts.append(f"{value}{label}")
    return " ".join(parts) or "0s"


def confirm_header(done: int, required: int) -> str:
    """done = number of 'Sure' clicks so far. Every click stretches the E's in SURE."""
    if required == 1 or done == 0:
        return "# SURE YET?"
    return "# SUR" + "E" * (1 + E_PER_STEP * done) + " YET?"


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
class ModStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    async def setup(self) -> None:
        await asyncio.to_thread(self._setup)

    def _setup(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS warnings (
                    warning_id   INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id     INTEGER NOT NULL,
                    user_id      INTEGER NOT NULL,
                    moderator_id INTEGER NOT NULL,
                    reason       TEXT NOT NULL,
                    created_at   INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_warn_guild_user ON warnings (guild_id, user_id);
                CREATE TABLE IF NOT EXISTS mod_config (
                    guild_id       INTEGER PRIMARY KEY,
                    log_channel_id INTEGER
                );
                CREATE TABLE IF NOT EXISTS mod_logs (
                    log_id        INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id      INTEGER NOT NULL,
                    moderator_id  INTEGER NOT NULL,
                    target_id     INTEGER,
                    action        TEXT NOT NULL,
                    reason        TEXT,
                    result        TEXT,
                    status        TEXT NOT NULL,
                    confirmations INTEGER NOT NULL,
                    created_at    INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS lock_state (
                    channel_id INTEGER PRIMARY KEY,
                    previous   TEXT NOT NULL
                );
                """
            )

    def _query(self, sql, params, one, many, ret_id):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.row_factory = sqlite3.Row
            with conn:
                cur = conn.execute(sql, params)
                if one:
                    return cur.fetchone()
                if many:
                    return cur.fetchall()
                return cur.lastrowid if ret_id else cur.rowcount

    async def query(self, sql: str, params: tuple = (), *, one=False, many=False, ret_id=False):
        return await asyncio.to_thread(self._query, sql, params, one, many, ret_id)


# --------------------------------------------------------------------------- #
# Shared confirmation flow (Components V2)
# --------------------------------------------------------------------------- #
@dataclass
class ActionRequest:
    title: str
    target_text: str
    target_id: Optional[int]
    reason: str
    guard: Callable[[], Optional[str]]
    execute: Callable[[discord.Message], Awaitable[str]]
    duration: Optional[str] = None      # extra detail line (duration, message-delete window, ...)
    perms: tuple = ()           # permissions that allow a single confirmation; empty = Administrator only
    channel: Optional[discord.abc.GuildChannel] = None   # check permissions per channel if set


class ConfirmView(discord.ui.LayoutView):
    def __init__(self, cog: "Moderation", ctx: commands.Context, req: ActionRequest):
        super().__init__(timeout=CONFIRM_TIMEOUT)
        self.cog = cog
        self.ctx = ctx
        self.req = req
        self.required = 1 if self._privileged() else STEPS_NON_ADMIN
        self.done = 0
        self.finished = False
        self.sent: Optional[discord.Message] = None
        self._lock = asyncio.Lock()

        self.header = discord.ui.TextDisplay(confirm_header(0, self.required))
        self.body = discord.ui.TextDisplay(self._details())
        self.yes = discord.ui.Button(label="Sure", style=discord.ButtonStyle.danger)
        self.no = discord.ui.Button(label="No", style=discord.ButtonStyle.secondary)
        self.yes.callback = self.on_yes
        self.no.callback = self.on_no
        self.container = discord.ui.Container(
            self.header,
            discord.ui.Separator(),
            self.body,
            discord.ui.Separator(),
            discord.ui.ActionRow(self.yes, self.no),
            accent_colour=ORANGE,
        )
        self.add_item(self.container)

    def _privileged(self) -> bool:
        """Users with the matching permission (or Administrator) confirm once; everyone else confirms 5 times."""
        member = self.ctx.guild.get_member(self.ctx.author.id) or self.ctx.author
        if member.guild_permissions.administrator:
            return True
        if not self.req.perms:
            return False
        p = self.req.channel.permissions_for(member) if self.req.channel else member.guild_permissions
        return all(getattr(p, name, False) for name in self.req.perms)

    # -- display ------------------------------------------------------------ #
    def _details(self, result: Optional[str] = None) -> str:
        r = self.req
        lines = [
            f"**{r.title}** · {r.target_text} · by {self.ctx.author.mention}",
            f"**Reason:** {r.reason}",
        ]
        if r.duration:
            lines.append(f"**Details:** {r.duration}")
        if result:
            lines.append(f"**Result:** {result}")
        return "\n".join(lines)

    def _disable(self) -> None:
        self.yes.disabled = True
        self.no.disabled = True

    async def _apply(self, interaction: Optional[discord.Interaction]) -> None:
        try:
            if interaction is None:
                if self.sent is not None:
                    await self.sent.edit(view=self, allowed_mentions=NO_MENTIONS)
            elif interaction.response.is_done():
                await interaction.edit_original_response(view=self, allowed_mentions=NO_MENTIONS)
            else:
                await interaction.response.edit_message(view=self, allowed_mentions=NO_MENTIONS)
        except discord.HTTPException as exc:
            log.warning("Could not update the confirmation UI: %s", exc)

    async def _conclude(self, interaction, status: str, detail: str, colour: discord.Colour,
                        header: Optional[str] = None, compact: bool = False) -> None:
        self.finished = True
        self._disable()
        self.header.content = header or f"# {status}"
        self.body.content = detail if compact else self._details(detail)
        self.container.accent_colour = colour
        await self._apply(interaction)
        self.stop()
        await self.cog.log_action(self.ctx, self.req, status=status, detail=detail,
                                  done=self.done, required=self.required)

    # -- checks ------------------------------------------------------------- #
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            try:
                await interaction.response.send_message(
                    view=notice("NOT ALLOWED", "Only the command author can use these buttons.", RED),
                    ephemeral=True,
                )
            except discord.HTTPException:
                pass
            return False
        return True

    # -- buttons ------------------------------------------------------------ #
    async def on_yes(self, interaction: discord.Interaction) -> None:
        if self.finished or self._lock.locked():
            if not interaction.response.is_done():
                try:
                    await interaction.response.defer()
                except discord.HTTPException:
                    pass
            return
        async with self._lock:
            if self.finished:
                return
            self.done += 1
            if self.done < self.required:
                self.header.content = confirm_header(self.done, self.required)
                try:
                    await interaction.response.edit_message(view=self, allowed_mentions=NO_MENTIONS)
                except discord.HTTPException as exc:
                    self.done -= 1
                    log.warning("Failed to update the confirmation step: %s", exc)
                return

            # Final step: lock the buttons first, then run the action
            self.finished = True
            self._disable()
            self.header.content = "# WORKING..."
            try:
                await interaction.response.edit_message(view=self, allowed_mentions=NO_MENTIONS)
            except discord.HTTPException as exc:
                log.warning("Could not lock the UI before executing: %s", exc)
                self.stop()
                await self.cog.log_action(self.ctx, self.req, status=CANCELLED,
                                          detail="Could not update the confirmation UI.",
                                          done=self.done, required=self.required)
                return
            await self._run(interaction)

    async def _run(self, interaction: discord.Interaction) -> None:
        error = self.req.guard()  # re-check permissions after confirmation
        if error:
            if error.startswith(NO_PERMS):
                # No permission: after all the clicks, shut it down with the punchline only.
                await self._conclude(interaction, FAILED, error, RED, header=FINAL_TEXT, compact=True)
            else:
                await self._conclude(interaction, FAILED, error, RED)
            return
        try:
            detail = await self.req.execute(self.sent)
        except ModError as exc:
            await self._conclude(interaction, FAILED, str(exc), RED)
        except discord.Forbidden:
            await self._conclude(interaction, FAILED,
                                 "The bot's role lacks permissions or is too low for this action.", RED)
        except discord.NotFound:
            await self._conclude(interaction, FAILED, "The target or channel no longer exists.", RED)
        except discord.HTTPException as exc:
            await self._conclude(interaction, FAILED, f"Discord error: {exc.text or exc.status}", RED)
        except Exception:  # noqa: BLE001
            log.exception("Unexpected error while executing a moderation action")
            await self._conclude(interaction, FAILED, "An internal error occurred.", RED)
        else:
            await self._conclude(interaction, SUCCESS, detail, GREEN)

    async def on_no(self, interaction: discord.Interaction) -> None:
        if self.finished or self._lock.locked():
            if not interaction.response.is_done():
                try:
                    await interaction.response.defer()
                except discord.HTTPException:
                    pass
            return
        async with self._lock:
            if self.finished:
                return
            await self._conclude(interaction, CANCELLED, "Action cancelled. Nothing was done.", GREY)

    async def on_timeout(self) -> None:
        if self.finished or self._lock.locked():
            return
        await self._conclude(None, EXPIRED, "Confirmation timed out. Nothing was done.", GREY)


# --------------------------------------------------------------------------- #
# Warning pagination
# --------------------------------------------------------------------------- #
class WarningsView(discord.ui.LayoutView):
    def __init__(self, ctx: commands.Context, user, rows):
        super().__init__(timeout=120)
        self.ctx = ctx
        self.user = user
        self.rows = rows
        self.page = 0
        self.pages = max(1, math.ceil(len(rows) / PAGE_SIZE))
        self.sent: Optional[discord.Message] = None

        self.header = discord.ui.TextDisplay("")
        self.body = discord.ui.TextDisplay("")
        self.prev = discord.ui.Button(label="Prev", style=discord.ButtonStyle.secondary)
        self.next = discord.ui.Button(label="Next", style=discord.ButtonStyle.secondary)
        self.prev.callback = self.on_prev
        self.next.callback = self.on_next
        self.add_item(discord.ui.Container(
            self.header, discord.ui.Separator(), self.body, discord.ui.Separator(),
            discord.ui.ActionRow(self.prev, self.next), accent_colour=ORANGE,
        ))
        self._refresh()

    def _refresh(self) -> None:
        self.header.content = (f"# WARNINGS: {self.user.mention}\n"
                               f"Total: {len(self.rows)} | Page {self.page + 1}/{self.pages}")
        chunk = self.rows[self.page * PAGE_SIZE:(self.page + 1) * PAGE_SIZE]
        self.body.content = "\n\n".join(
            f"**#{r['warning_id']}** · <t:{r['created_at']}:f> · by <@{r['moderator_id']}>\n{r['reason']}"
            for r in chunk
        )
        self.prev.disabled = self.page <= 0
        self.next.disabled = self.page >= self.pages - 1

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message(
                view=notice("NOT ALLOWED", "Only the command author can use these buttons.", RED),
                ephemeral=True)
            return False
        return True

    async def _turn(self, interaction: discord.Interaction, delta: int) -> None:
        self.page = min(max(self.page + delta, 0), self.pages - 1)
        self._refresh()
        await interaction.response.edit_message(view=self, allowed_mentions=NO_MENTIONS)

    async def on_prev(self, interaction: discord.Interaction) -> None:
        await self._turn(interaction, -1)

    async def on_next(self, interaction: discord.Interaction) -> None:
        await self._turn(interaction, 1)

    async def on_timeout(self) -> None:
        self.prev.disabled = True
        self.next.disabled = True
        if self.sent is not None:
            try:
                await self.sent.edit(view=self, allowed_mentions=NO_MENTIONS)
            except discord.HTTPException:
                pass


# --------------------------------------------------------------------------- #
# Per-command checks (place below @commands.hybrid_command)
# --------------------------------------------------------------------------- #
def mod_checks(*perms: str, bot_perms: Optional[tuple] = None):
    """guild_only + the bot's managed role must hold the needed permissions (bot_perms defaults to perms)."""
    needed = tuple(bot_perms if bot_perms is not None else perms)

    async def predicate(ctx: commands.Context) -> bool:
        if ctx.guild is None:
            raise commands.NoPrivateMessage()
        p = bot_role_perms(ctx.guild, ctx.channel)
        if p is None:
            raise commands.BotMissingPermissions(list(needed) or ["manage_roles"])
        missing = [n for n in needed if not has_perm(p, n)]
        if missing:
            raise commands.BotMissingPermissions(missing)
        return True

    def decorator(func):
        func = commands.check(predicate)(func)
        func = commands.guild_only()(func)
        return func
    return decorator


# --------------------------------------------------------------------------- #
# Cog
# --------------------------------------------------------------------------- #
class Moderation(commands.Cog, name="Moderation"):
    """Advanced moderation with multi-step confirmation (Components V2)."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.store = ModStore(DB_PATH)

    async def cog_load(self) -> None:
        await self.store.setup()

    # ---------------- shared infrastructure -------------------------------- #
    def guard(self, ctx: commands.Context, *, perms: tuple = (), bot_perms: Optional[tuple] = None,
              target=None, channel=None, allow_self: bool = False, deny_admin: bool = False) -> Optional[str]:
        """Return an error string if invalid, None if OK. Called again after confirmation.

        All bot-side checks (permissions and role hierarchy) use the bot's managed role.
        """
        guild = ctx.guild
        if guild is None:
            return "This command only works in a server."
        author = guild.get_member(ctx.author.id)
        bot_role = guild.self_role
        if author is None:
            return "Can't find you in this server."
        if bot_role is None:
            return "The bot has no role of its own in this server."

        a_perms = channel.permissions_for(author) if channel else author.guild_permissions
        b_perms = bot_role_perms(guild, channel)
        missing = [p for p in perms if not getattr(a_perms, p)]
        if missing:
            return NO_PERMS + pretty(missing)
        needed = perms if bot_perms is None else bot_perms
        missing = [p for p in needed if not has_perm(b_perms, p)]
        if missing:
            return "Bot role lacks permissions: " + pretty(missing)

        if target is not None:
            if target.id == author.id and not allow_self:
                return "You can't do this to yourself."
            if target.id == self.bot.user.id:
                return "You can't do this to the bot."
            if target.id == guild.owner_id:
                return "You can't act on the server owner."
            member = guild.get_member(target.id)
            if member is not None:
                if member.guild_permissions.administrator:
                    if deny_admin:
                        return "Discord doesn't allow this action on an Administrator."
                    if not author.guild_permissions.administrator:
                        return "You can't act on an Administrator."
                if (member.id != author.id and author.id != guild.owner_id
                        and member.top_role >= author.top_role):
                    return "That member's top role is equal to or higher than yours."
                if member.top_role >= bot_role:
                    return "That member's top role is equal to or higher than the bot's role."
        return None

    async def _silent_deny(self, ctx: commands.Context, text: str = "You don't have permission to use this command.") -> None:
        """No embed: just a one-line plain reply (ephemeral for slash commands)."""
        try:
            await ctx.send(text, ephemeral=True, allowed_mentions=NO_MENTIONS)
        except discord.HTTPException:
            pass

    async def run_action(self, ctx: commands.Context, req: ActionRequest) -> None:
        error = req.guard()
        # A user lacking permission isn't blocked up front: they still go through the confirmation
        # steps, and the guard is re-checked at the last step, which then fails.
        if error and not error.startswith(NO_PERMS):
            await self.send_notice(ctx, "CAN'T DO THAT", error, RED, ephemeral=True)
            return
        view = ConfirmView(self, ctx, req)
        view.sent = await ctx.send(view=view, allowed_mentions=NO_MENTIONS)

    async def send_notice(self, ctx, title, body="", colour=None, *, ephemeral=False) -> None:
        try:
            await ctx.send(view=notice(title, body, colour), ephemeral=ephemeral,
                           allowed_mentions=NO_MENTIONS)
        except discord.HTTPException as exc:
            log.warning("Could not send notice: %s", exc)

    async def dm(self, user, guild: discord.Guild, title: str, reason: str, extra: str = "") -> None:
        body = f"Server: {guild.name}\nReason: {reason}" + (f"\n{extra}" if extra else "")
        try:
            await user.send(view=notice(title, body, ORANGE))
        except (discord.Forbidden, discord.HTTPException):
            pass

    async def log_action(self, ctx, req: ActionRequest, *, status: str, detail: str,
                         done: int, required: int) -> None:
        now = datetime.now(timezone.utc)
        try:
            await self.store.query(
                "INSERT INTO mod_logs(guild_id, moderator_id, target_id, action, reason, result, status,"
                " confirmations, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (ctx.guild.id, ctx.author.id, req.target_id, req.title, req.reason, detail, status,
                 done, int(now.timestamp())))
            row = await self.store.query("SELECT log_channel_id FROM mod_config WHERE guild_id=?",
                                         (ctx.guild.id,), one=True)
        except Exception:  # noqa: BLE001
            log.exception("Could not write the moderation log to the database")
            return
        if not row or not row["log_channel_id"]:
            return
        channel = ctx.guild.get_channel(row["log_channel_id"])
        if channel is None or not hasattr(channel, "send"):
            return
        target = f"{req.target_text} (`{req.target_id}`)" if req.target_id else req.target_text
        emoji = ACTION_EMOJI.get(req.title, "🛡️")
        name = req.title.title()
        title = f"{emoji} {name}" if status == SUCCESS else f"{emoji} {name} ({status.title()})"
        colour = {SUCCESS: GREEN, FAILED: RED}.get(status, GREY)
        embed = discord.Embed(
            title=title,
            description="\n".join([
                f"**Executor:** {ctx.author.mention} (`{ctx.author.id}`)",
                f"**Target:** {target}",
                f"**Reason:** {req.reason}",
                f"**Result:** {detail}",
            ]),
            colour=colour,
            timestamp=now,
        )
        embed.set_footer(text="Moderation Logs")
        try:
            await channel.send(embed=embed, allowed_mentions=NO_MENTIONS)
        except discord.HTTPException as exc:
            log.warning("Could not send the log to channel %s: %s", channel.id, exc)

    # ---------------- command error handling -------------------------------- #
    async def cog_command_error(self, ctx: commands.Context, error: Exception) -> None:
        err = error
        while getattr(err, "original", None) is not None:
            err = err.original
        usage = f"Usage: {ctx.clean_prefix}{ctx.command.qualified_name} {ctx.command.signature}" if ctx.command else ""
        if isinstance(err, ModError):
            title, body = "CAN'T DO THAT", str(err)
        elif isinstance(err, commands.MissingRequiredArgument):
            title, body = "MISSING ARGUMENT", f"Missing argument `{err.param.name}`.\n{usage}"
        elif isinstance(err, commands.UserInputError):
            title, body = "INVALID ARGUMENT", f"{err}\n{usage}"
        elif isinstance(err, commands.MissingPermissions):
            await self._silent_deny(ctx)
            return
        elif isinstance(err, commands.BotMissingPermissions):
            await self._silent_deny(ctx, "Bot role lacks permissions: " + pretty(err.missing_permissions))
            return
        elif isinstance(err, commands.NoPrivateMessage):
            title, body = "NOT SUPPORTED", "This command only works in a server."
        elif isinstance(err, commands.CheckFailure):
            await self._silent_deny(ctx)
            return
        elif isinstance(err, discord.Forbidden):
            title, body = FAILED, "The bot's role lacks permissions for this."
        elif isinstance(err, discord.HTTPException):
            title, body = FAILED, f"Discord error: {err.text or err.status}"
        else:
            log.error("Error in command %s", ctx.command, exc_info=err)
            title, body = "ERROR", "An internal error occurred."
        await self.send_notice(ctx, title, body, RED, ephemeral=True)

    # ======================================================================= #
    # COMMANDS
    # ======================================================================= #
    @commands.hybrid_command(name="timeout", aliases=["to", "tm", "mute", "m"], description="Time out (mute) a member.")
    @app_commands.describe(member="Member to time out",
                           duration="30s, 10m, 2h, 1d or combined like 1h30m (max 28 days)",
                           reason="Reason for the timeout")
    @mod_checks("moderate_members")
    async def cmd_timeout(self, ctx: commands.Context, member: discord.Member, duration: str,
                          *, reason: str = DEFAULT_REASON):
        reason = clip(reason)
        delta = parse_duration(duration)

        async def execute(_msg):
            target = ctx.guild.get_member(member.id) or member
            await target.timeout(delta, reason=audit(ctx, reason))
            await self.dm(target, ctx.guild, "YOU WERE TIMED OUT", reason, f"Duration: {format_td(delta)}")
            return f"Timed out {member.mention} for {format_td(delta)}."

        await self.run_action(ctx, ActionRequest(
            "TIMEOUT", member.mention, member.id, reason, duration=format_td(delta),
            guard=lambda: self.guard(ctx, perms=("moderate_members",), target=member, deny_admin=True),
            perms=("moderate_members",),
            execute=execute))

    @commands.hybrid_command(name="untimeout", aliases=["unto", "ut", "unmute", "um"], description="Remove a member's timeout (unmute).")
    @app_commands.describe(member="Member to remove the timeout from", reason="Reason")
    @mod_checks("moderate_members")
    async def cmd_untimeout(self, ctx: commands.Context, member: discord.Member, *, reason: str = DEFAULT_REASON):
        reason = clip(reason)

        async def execute(_msg):
            target = ctx.guild.get_member(member.id) or member
            if not target.is_timed_out():
                raise ModError("This member isn't timed out.")
            await target.timeout(None, reason=audit(ctx, reason))
            return f"Removed the timeout from {member.mention}."

        await self.run_action(ctx, ActionRequest(
            "UNTIMEOUT", member.mention, member.id, reason,
            guard=lambda: self.guard(ctx, perms=("moderate_members",), target=member),
            perms=("moderate_members",),
            execute=execute))

    @commands.hybrid_command(name="ban", aliases=["b"], description="Ban a member.")
    @app_commands.describe(member="Member (or user) to ban",
                           delete_days="Delete messages from the last N days (0-7)",
                           reason="Reason for the ban")
    @mod_checks("ban_members")
    async def cmd_ban(self, ctx: commands.Context, member: Union[discord.Member, discord.User],
                      delete_days: Optional[int] = None, *, reason: str = DEFAULT_REASON):
        reason = clip(reason)
        delete_days = 0 if delete_days is None else delete_days
        if not 0 <= delete_days <= 7:
            raise ModError("Message delete days must be between 0 and 7.")

        async def execute(_msg):
            if ctx.guild.get_member(member.id):
                await self.dm(member, ctx.guild, "YOU WERE BANNED", reason)
            await ctx.guild.ban(member, reason=audit(ctx, reason), delete_message_seconds=delete_days * 86400)
            return f"Banned {member.mention}. Messages deleted: {delete_days}d."

        await self.run_action(ctx, ActionRequest(
            "BAN", member.mention, member.id, reason, duration=f"Delete messages: {delete_days}d",
            guard=lambda: self.guard(ctx, perms=("ban_members",), target=member),
            perms=("ban_members",),
            execute=execute))

    @commands.hybrid_command(name="unban", aliases=["ub"], description="Unban a user.")
    @app_commands.describe(user="User to unban (ID or pick a user)", reason="Reason")
    @mod_checks("ban_members")
    async def cmd_unban(self, ctx: commands.Context, user: discord.User, *, reason: str = DEFAULT_REASON):
        reason = clip(reason)

        async def execute(_msg):
            try:
                await ctx.guild.fetch_ban(user)
            except discord.NotFound:
                raise ModError("This user isn't banned.")
            await ctx.guild.unban(user, reason=audit(ctx, reason))
            return f"Unbanned {user.mention}."

        await self.run_action(ctx, ActionRequest(
            "UNBAN", user.mention, user.id, reason,
            guard=lambda: self.guard(ctx, perms=("ban_members",), target=user),
            perms=("ban_members",),
            execute=execute))

    @commands.hybrid_command(name="kick", description="Kick a member from the server.")
    @app_commands.describe(member="Member to kick", reason="Reason for the kick")
    @mod_checks("kick_members")
    async def cmd_kick(self, ctx: commands.Context, member: discord.Member, *, reason: str = DEFAULT_REASON):
        reason = clip(reason)

        async def execute(_msg):
            await self.dm(member, ctx.guild, "YOU WERE KICKED", reason)
            await ctx.guild.kick(member, reason=audit(ctx, reason))
            return f"Kicked {member.mention}."

        await self.run_action(ctx, ActionRequest(
            "KICK", member.mention, member.id, reason,
            guard=lambda: self.guard(ctx, perms=("kick_members",), target=member),
            perms=("kick_members",),
            execute=execute))

    def _voice_check(self, ctx, member: discord.Member) -> Optional[str]:
        target = ctx.guild.get_member(member.id)
        if target is None or target.voice is None or target.voice.channel is None:
            return "This member isn't in a voice channel."
        return None

    @commands.hybrid_command(name="vmute", aliases=["vm"], description="Voice mute a member in a voice channel.")
    @app_commands.describe(member="Member currently in a voice channel", reason="Reason for the mute")
    @mod_checks("mute_members")
    async def cmd_mute(self, ctx: commands.Context, member: discord.Member, *, reason: str = DEFAULT_REASON):
        reason = clip(reason)

        async def execute(_msg):
            target = ctx.guild.get_member(member.id) or member
            await target.edit(mute=True, reason=audit(ctx, reason))
            return f"Voice muted {member.mention}."

        await self.run_action(ctx, ActionRequest(
            "VOICE MUTE", member.mention, member.id, reason,
            guard=lambda: (self.guard(ctx, perms=("mute_members",), target=member)
                           or self._voice_check(ctx, member)),
            perms=("mute_members",),
            execute=execute))

    @commands.hybrid_command(name="vunmute", aliases=["vum"], description="Remove a member's voice mute.")
    @app_commands.describe(member="Member currently in a voice channel", reason="Reason")
    @mod_checks("mute_members")
    async def cmd_unmute(self, ctx: commands.Context, member: discord.Member, *, reason: str = DEFAULT_REASON):
        reason = clip(reason)

        async def execute(_msg):
            target = ctx.guild.get_member(member.id) or member
            await target.edit(mute=False, reason=audit(ctx, reason))
            return f"Removed the voice mute from {member.mention}."

        await self.run_action(ctx, ActionRequest(
            "VOICE UNMUTE", member.mention, member.id, reason,
            guard=lambda: (self.guard(ctx, perms=("mute_members",), target=member)
                           or self._voice_check(ctx, member)),
            perms=("mute_members",),
            execute=execute))

    # ---------------- warnings --------------------------------------------- #
    @commands.hybrid_command(name="warn", aliases=["w"], description="Warn a member.")
    @app_commands.describe(member="Member to warn", reason="Reason for the warning")
    @mod_checks("moderate_members", bot_perms=())
    async def cmd_warn(self, ctx: commands.Context, member: discord.Member, *, reason: str = DEFAULT_REASON):
        reason = clip(reason)

        async def execute(_msg):
            wid = await self.store.query(
                "INSERT INTO warnings(guild_id, user_id, moderator_id, reason, created_at) VALUES (?,?,?,?,?)",
                (ctx.guild.id, member.id, ctx.author.id, reason, int(datetime.now(timezone.utc).timestamp())),
                ret_id=True)
            row = await self.store.query("SELECT COUNT(*) AS c FROM warnings WHERE guild_id=? AND user_id=?",
                                         (ctx.guild.id, member.id), one=True)
            await self.dm(member, ctx.guild, "YOU RECEIVED A WARNING", reason, f"Warning ID: #{wid}")
            return f"Warned {member.mention} (#{wid}, {row['c']} total)."

        await self.run_action(ctx, ActionRequest(
            "WARN", member.mention, member.id, reason,
            guard=lambda: self.guard(ctx, perms=("moderate_members",), bot_perms=(), target=member),
            perms=("moderate_members",),
            execute=execute))

    @commands.hybrid_command(name="warnings", aliases=["warns", "infractions"],
                             description="View a member's warnings.")
    @app_commands.describe(member="Member to look up")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def cmd_warnings(self, ctx: commands.Context, member: Union[discord.Member, discord.User]):
        # Read-only command, no moderation action, so no confirmation.
        await ctx.defer()
        rows = await self.store.query(
            "SELECT * FROM warnings WHERE guild_id=? AND user_id=? ORDER BY warning_id DESC",
            (ctx.guild.id, member.id), many=True)
        if not rows:
            await self.send_notice(ctx, "NO WARNINGS", f"{member.mention} has no warnings.", GREEN)
            return
        view = WarningsView(ctx, member, rows)
        view.sent = await ctx.send(view=view, allowed_mentions=NO_MENTIONS)

    @commands.hybrid_command(name="clearwarn", aliases=["cw", "clearwarnings"],
                             description="Delete a warning by ID, or all warnings if no ID is given.")
    @app_commands.describe(member="Member to clear warnings for",
                           warn_id="Warning ID to delete (leave empty to delete all)",
                           reason="Reason")
    @mod_checks("moderate_members", bot_perms=())
    async def cmd_clearwarn(self, ctx: commands.Context, member: Union[discord.Member, discord.User],
                            warn_id: Optional[int] = None, *, reason: str = DEFAULT_REASON):
        reason = clip(reason)

        async def execute(_msg):
            if warn_id is None:
                n = await self.store.query("DELETE FROM warnings WHERE guild_id=? AND user_id=?",
                                           (ctx.guild.id, member.id))
            else:
                n = await self.store.query(
                    "DELETE FROM warnings WHERE guild_id=? AND user_id=? AND warning_id=?",
                    (ctx.guild.id, member.id, warn_id))
            if not n:
                raise ModError("No matching warning found.")
            return f"Deleted {n} warning(s) of {member.mention}."

        await self.run_action(ctx, ActionRequest(
            "CLEARWARN", member.mention, member.id, reason,
            duration=None if warn_id is None else f"Warning #{warn_id}",
            guard=lambda: self.guard(ctx, perms=("moderate_members",), bot_perms=(),
                                     target=member, allow_self=True),
            perms=("moderate_members",),
            execute=execute))

    # ---------------- channels --------------------------------------------- #
    @commands.hybrid_command(name="purge", aliases=["clear", "clean"], description="Bulk delete messages.")
    @app_commands.describe(amount="Number of messages to scan (1-500)",
                           member="Only delete this member's messages (optional)",
                           channel="Channel to purge (defaults to the current one)",
                           reason="Reason")
    @mod_checks("manage_messages")
    async def cmd_purge(self, ctx: commands.Context, amount: commands.Range[int, 1, 500],
                        member: Optional[discord.Member] = None, channel: Optional[discord.TextChannel] = None,
                        *, reason: str = DEFAULT_REASON):
        reason = clip(reason)
        ch = channel or ctx.channel
        if not hasattr(ch, "purge"):
            raise ModError("Can't delete messages in this channel.")

        async def execute(msg):
            check = (lambda m: m.author.id == member.id) if member else None
            deleted = await ch.purge(limit=amount, check=check, before=msg, bulk=True, reason=audit(ctx, reason))
            return f"Deleted {len(deleted)} message(s) in {ch.mention}."

        await self.run_action(ctx, ActionRequest(
            "PURGE", ch.mention, ch.id, reason,
            duration=f"Scan {amount} messages" + (f", only from {member.mention}" if member else ""),
            guard=lambda: self.guard(ctx, perms=("manage_messages", "read_message_history"), channel=ch),
            perms=("manage_messages",), channel=ch,
            execute=execute))

    @commands.hybrid_command(name="lock", aliases=["lk"], description="Lock a channel so members can't send messages.")
    @app_commands.describe(channel="Channel to lock (defaults to the current one)", reason="Reason for the lock")
    @mod_checks("manage_channels", bot_perms=("manage_channels", "manage_roles"))
    async def cmd_lock(self, ctx: commands.Context, channel: Optional[discord.TextChannel] = None,
                       *, reason: str = DEFAULT_REASON):
        reason = clip(reason)
        ch = channel or ctx.channel
        if not isinstance(ch, discord.TextChannel):
            raise ModError("Only text channels can be locked.")

        async def execute(_msg):
            role = ctx.guild.default_role
            ow = ch.overwrites_for(role)
            if ow.send_messages is False:
                raise ModError("This channel is already locked.")
            await self.store.query("INSERT OR REPLACE INTO lock_state(channel_id, previous) VALUES (?,?)",
                                   (ch.id, repr(ow.send_messages)))
            ow.send_messages = False
            try:
                await ch.set_permissions(role, overwrite=ow, reason=audit(ctx, reason))
            except discord.HTTPException:
                await self.store.query("DELETE FROM lock_state WHERE channel_id=?", (ch.id,))
                raise
            return f"Locked {ch.mention}."

        await self.run_action(ctx, ActionRequest(
            "LOCK", ch.mention, ch.id, reason,
            guard=lambda: self.guard(ctx, perms=("manage_channels",),
                                     bot_perms=("manage_channels", "manage_roles"), channel=ch),
            perms=("manage_channels",), channel=ch,
            execute=execute))

    @commands.hybrid_command(name="unlock", aliases=["ul"], description="Unlock a channel.")
    @app_commands.describe(channel="Channel to unlock (defaults to the current one)", reason="Reason for the unlock")
    @mod_checks("manage_channels", bot_perms=("manage_channels", "manage_roles"))
    async def cmd_unlock(self, ctx: commands.Context, channel: Optional[discord.TextChannel] = None,
                         *, reason: str = DEFAULT_REASON):
        reason = clip(reason)
        ch = channel or ctx.channel
        if not isinstance(ch, discord.TextChannel):
            raise ModError("Only text channels can be unlocked.")

        async def execute(_msg):
            role = ctx.guild.default_role
            ow = ch.overwrites_for(role)
            row = await self.store.query("SELECT previous FROM lock_state WHERE channel_id=?", (ch.id,), one=True)
            if ow.send_messages is not False and not row:
                raise ModError("This channel isn't locked.")
            ow.send_messages = True if (row and row["previous"] == "True") else None
            await ch.set_permissions(role, overwrite=None if ow.is_empty() else ow, reason=audit(ctx, reason))
            await self.store.query("DELETE FROM lock_state WHERE channel_id=?", (ch.id,))
            return f"Unlocked {ch.mention}."

        await self.run_action(ctx, ActionRequest(
            "UNLOCK", ch.mention, ch.id, reason,
            guard=lambda: self.guard(ctx, perms=("manage_channels",),
                                     bot_perms=("manage_channels", "manage_roles"), channel=ch),
            perms=("manage_channels",), channel=ch,
            execute=execute))

    @commands.hybrid_command(name="slowmode", aliases=["sm"], description="Set a channel's slowmode.")
    @app_commands.describe(seconds="Seconds between messages (0-21600, 0 to disable)",
                           channel="Channel to edit (defaults to the current one)", reason="Reason")
    @mod_checks("manage_channels")
    async def cmd_slowmode(self, ctx: commands.Context, seconds: commands.Range[int, 0, 21600],
                           channel: Optional[discord.TextChannel] = None, *, reason: str = DEFAULT_REASON):
        reason = clip(reason)
        ch = channel or ctx.channel
        if not isinstance(ch, discord.TextChannel):
            raise ModError("Slowmode can only be set on text channels.")

        async def execute(_msg):
            await ch.edit(slowmode_delay=seconds, reason=audit(ctx, reason))
            return f"Set slowmode of {ch.mention} to {seconds}s." if seconds else f"Disabled slowmode in {ch.mention}."

        await self.run_action(ctx, ActionRequest(
            "SLOWMODE", ch.mention, ch.id, reason, duration=f"{seconds}s",
            guard=lambda: self.guard(ctx, perms=("manage_channels",), channel=ch),
            perms=("manage_channels",), channel=ch,
            execute=execute))

    # ---------------- other member actions --------------------------------- #
    @commands.hybrid_command(name="nick", aliases=["nickname"], description="Change a member's nickname.")
    @app_commands.describe(member="Member to rename",
                           nickname="New nickname (leave empty to clear, max 32 characters)")
    @mod_checks("manage_nicknames")
    async def cmd_nick(self, ctx: commands.Context, member: discord.Member, *, nickname: Optional[str] = None):
        nickname = nickname.strip() if nickname else None
        if nickname and len(nickname) > 32:
            raise ModError("Nicknames are limited to 32 characters.")
        reason = f"Nickname change: {member.display_name} -> {nickname or '(cleared)'}"[:500]

        async def execute(_msg):
            target = ctx.guild.get_member(member.id) or member
            await target.edit(nick=nickname, reason=audit(ctx, "nickname change"))
            return f"Changed {member.mention}'s nickname to `{nickname}`." if nickname else f"Cleared {member.mention}'s nickname."

        await self.run_action(ctx, ActionRequest(
            "NICKNAME", member.mention, member.id, reason,
            guard=lambda: self.guard(ctx, perms=("manage_nicknames",), target=member, allow_self=True),
            perms=("manage_nicknames",),
            execute=execute))

    @commands.hybrid_command(name="softban", aliases=["sb"],
                             description="Ban then immediately unban to purge messages and kick a member.")
    @app_commands.describe(member="Member to softban",
                           delete_days="Delete messages from the last N days (1-7)", reason="Reason")
    @mod_checks("ban_members")
    async def cmd_softban(self, ctx: commands.Context, member: discord.Member,
                          delete_days: Optional[int] = None, *, reason: str = DEFAULT_REASON):
        reason = clip(reason)
        delete_days = 1 if delete_days is None else delete_days
        if not 1 <= delete_days <= 7:
            raise ModError("Message delete days must be between 1 and 7.")

        async def execute(_msg):
            await self.dm(member, ctx.guild, "YOU WERE SOFTBANNED", reason, "You can rejoin the server.")
            await ctx.guild.ban(member, reason=audit(ctx, f"[softban] {reason}"),
                                delete_message_seconds=delete_days * 86400)
            try:
                await ctx.guild.unban(member, reason=audit(ctx, "[softban] automatic unban"))
            except discord.HTTPException:
                raise ModError("Banned and deleted messages, but the unban failed. "
                               "The member is still banned; unban them manually.")
            return f"Softbanned {member.mention}. Messages deleted: {delete_days}d."

        await self.run_action(ctx, ActionRequest(
            "SOFTBAN", member.mention, member.id, reason, duration=f"Delete messages: {delete_days}d",
            guard=lambda: self.guard(ctx, perms=("ban_members",), target=member),
            perms=("ban_members",),
            execute=execute))

    # ---------------- log configuration ------------------------------------ #
    @commands.hybrid_command(name="setlogchannel", aliases=["modlog", "logchannel"],
                             description="Set this server's moderation log channel.")
    @app_commands.describe(channel="Log channel (leave empty to disable logging)")
    @mod_checks("manage_guild", bot_perms=())
    async def cmd_setlogchannel(self, ctx: commands.Context, channel: Optional[discord.TextChannel] = None):
        def check():
            error = self.guard(ctx, perms=("manage_guild",), bot_perms=())
            if error or channel is None:
                return error
            p = bot_role_perms(ctx.guild, channel)
            if p is None:
                return "The bot has no role of its own in this server."
            return None if (has_perm(p, "view_channel") and has_perm(p, "send_messages")) \
                else "Bot role can't send messages in that channel."

        async def execute(_msg):
            if channel is None:
                await self.store.query("DELETE FROM mod_config WHERE guild_id=?", (ctx.guild.id,))
                return "Moderation log disabled."
            await self.store.query(
                "INSERT INTO mod_config(guild_id, log_channel_id) VALUES (?,?) "
                "ON CONFLICT(guild_id) DO UPDATE SET log_channel_id=excluded.log_channel_id",
                (ctx.guild.id, channel.id))
            return f"Moderation log channel set to {channel.mention}."

        await self.run_action(ctx, ActionRequest(
            "SET LOG CHANNEL", channel.mention if channel else "Logging off", channel.id if channel else None,
            "Moderation log setup", guard=check, execute=execute,
            perms=("manage_guild",)))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Moderation(bot))
