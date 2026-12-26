"""Quarantine system (extends the previous jail implementation).

Responsibilities
  * create/repair the exact role ``🔒 Quarantined`` and keep it directly below the
    bot's managed role,
  * lock every channel for that role while leaving the quarantine channel open,
  * persist full records (moderator, reason, expiry, previous roles, history),
  * restore only *eligible* roles on release,
  * detect tampering (role deleted / moved / members escaping) and repair it.

The legacy ``jail_config`` / ``jailed_members`` tables stay in place and keep being
written, so an older deployment can still read the data.
"""
from __future__ import annotations

import asyncio
import collections
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import discord

from .config import ConfigStore, GuildState
from .database import Database

log = logging.getLogger("automod.quarantine")

ROLE_NAME = "🔒 Quarantined"
LEGACY_ROLE_NAMES = ("Quarantine", "🔒 Quarantined", "Quarantined")
JAIL_NAME = "jail"
ACCESS_KEY = "quarantine_access_ids"
WHY = "[AutoMod] Quarantine setup"
MAX_RESTORE = 40          # never try to restore more roles than this in one call
RECOVERY_COOLDOWN = 30.0  # seconds between automatic repair attempts per guild


@dataclass
class QuarantineEntry:
    id: int
    guild_id: int
    user_id: int
    moderator_id: int | None
    reason: str | None
    created_at: int
    expires_at: int | None
    previous_roles: list[int]
    status: str
    removed_by: int | None
    removed_at: int | None
    action_source: str | None
    recovery: str | None


def _entry(row) -> QuarantineEntry:
    try:
        roles = json.loads(row["previous_roles"] or "[]")
    except (TypeError, ValueError):
        roles = []
    return QuarantineEntry(
        id=row["id"], guild_id=row["guild_id"], user_id=row["user_id"], moderator_id=row["moderator_id"],
        reason=row["reason"], created_at=row["created_at"], expires_at=row["expires_at"],
        previous_roles=[r for r in roles if isinstance(r, int)], status=row["status"],
        removed_by=row["removed_by"], removed_at=row["removed_at"], action_source=row["action_source"],
        recovery=row["recovery"],
    )


class Quarantine:
    def __init__(self, store: ConfigStore) -> None:
        self.store = store
        self.db: Database = store.db
        self._locks: dict[int, asyncio.Lock] = collections.defaultdict(asyncio.Lock)
        self._last_recovery: dict[int, float] = {}
        self._member_locks: dict[tuple[int, int], asyncio.Lock] = collections.defaultdict(asyncio.Lock)
        self.releasing: set[tuple[int, int]] = set()  # releases in progress: not an "escape"
        self.is_bot_owner = None  # async callback(user) -> bool, set by the cog
        self.on_change = None  # async callback(event, guild, st, user, moderator, reason, note), set by the cog

    async def _notify(self, *args) -> None:
        if self.on_change is None:
            return
        try:
            await self.on_change(*args)
        except Exception:  # noqa: BLE001 - logging must never undo a completed action
            log.exception("quarantine change callback failed")

    async def is_owner_level(self, guild: discord.Guild, user: Any) -> bool:
        """Server owner, or the application's owner."""
        if user is None:
            return False
        if user.id == guild.owner_id:
            return True
        if self.is_bot_owner is None:
            return False
        try:
            return bool(await self.is_bot_owner(user))
        except discord.HTTPException:
            return False

    async def granted_ids(self, guild_id: int) -> list[int]:
        st = await self.store.get(guild_id)
        return list(st.x(ACCESS_KEY) or [])

    async def set_access(self, guild_id: int, user_id: int, allowed: bool) -> bool:
        """Grant or remove quarantine access. False if nothing changed."""
        ids = await self.granted_ids(guild_id)
        if (user_id in ids) == allowed:
            return False
        ids = [*ids, user_id] if allowed else [i for i in ids if i != user_id]
        await self.store.set_extra(await self.store.get(guild_id), ACCESS_KEY, ids)
        return True

    async def can_manage(self, guild: discord.Guild, user: Any) -> bool:
        """Who may add, lift, inspect or configure quarantines: owners and granted users."""
        if await self.is_owner_level(guild, user):
            return True
        if user is None or user.id not in await self.granted_ids(guild.id):
            return False
        # Access is suspended while its holder is quarantined, so nobody releases themselves.
        return not await self.is_quarantined(guild.id, user.id)

    @staticmethod
    def anchor_role(guild: discord.Guild) -> discord.Role:
        """The bot's managed role (falls back to its top role)."""
        return getattr(guild, "self_role", None) or guild.me.top_role

    # ------------------------------------------------------------- channel
    async def channel_id(self, guild_id: int) -> int | None:
        row = await self.db.fetchone("SELECT jail_channel_id FROM jail_config WHERE guild_id=?", (guild_id,))
        return row["jail_channel_id"] if row else None

    # ---------------------------------------------------------------- role
    @staticmethod
    def find_role(guild: discord.Guild, st: GuildState | None) -> discord.Role | None:
        if st is not None and st.quarantine_role_id:
            role = guild.get_role(st.quarantine_role_id)
            if role is not None:
                return role
        for name in LEGACY_ROLE_NAMES:
            role = discord.utils.get(guild.roles, name=name)
            if role is not None:
                return role
        return None

    async def ensure(self, guild: discord.Guild, st: GuildState, *, position: bool = True) -> discord.Role | None:
        """Create or repair the role, the quarantine channel and the channel locks."""
        async with self._locks[guild.id]:
            me = guild.me
            if me is None or not (me.guild_permissions.manage_roles and me.guild_permissions.manage_channels):
                log.warning("Quarantine setup skipped in %s: need Manage Roles + Manage Channels", guild.id)
                return None
            try:
                role = self.find_role(guild, st)
                if role is None:
                    role = await guild.create_role(name=ROLE_NAME, permissions=discord.Permissions.none(),
                                                   colour=discord.Colour(0x2F3136), reason=WHY)
                elif role.name != ROLE_NAME and not role.managed:
                    try:
                        await role.edit(name=ROLE_NAME, reason=WHY)
                    except discord.HTTPException:
                        pass
                if role.managed:
                    log.warning("Quarantine role in %s is managed; cannot use it", guild.id)
                    return None
                if role >= me.top_role:
                    log.warning("Quarantine role in %s is above the bot role; cannot manage it", guild.id)
                    return None
                if st.quarantine_role_id != role.id:
                    await self.store.set_quarantine_role(st, role.id)
                if position:
                    await self._position(guild, role, self.anchor_role(guild))
                if role.permissions != discord.Permissions.none():
                    try:
                        await role.edit(permissions=discord.Permissions.none(), reason=WHY)
                    except discord.HTTPException:
                        pass

                jail = guild.get_channel(await self.channel_id(guild.id) or 0) \
                    or discord.utils.get(guild.text_channels, name=JAIL_NAME)
                if jail is None:
                    jail = await guild.create_text_channel(JAIL_NAME, overwrites=self._private(guild, st), reason=WHY)
                await self.db.execute("INSERT OR REPLACE INTO jail_config (guild_id, jail_channel_id) VALUES (?,?)",
                                      (guild.id, jail.id))
                # Only touch the two overwrites we own; other custom overwrites are preserved.
                if jail.overwrites_for(guild.default_role).view_channel is not False:
                    await jail.set_permissions(guild.default_role, view_channel=False, reason=WHY)
                await jail.set_permissions(role, view_channel=True, send_messages=True,
                                           read_message_history=True, add_reactions=False, reason=WHY)
                for channel in guild.channels:
                    await self.lock(channel, role, jail.id)
                return role
            except discord.HTTPException as exc:
                log.warning("Quarantine setup failed in %s: %s", guild.id, exc)
                return None

    @staticmethod
    async def _position(guild: discord.Guild, role: discord.Role, bot_top: discord.Role) -> None:
        """Keep the quarantine role directly below the bot's managed role."""
        target = max(1, bot_top.position - 1)
        if role.position != target and role.position < bot_top.position:
            try:
                await role.edit(position=target, reason="[AutoMod] Keep quarantine directly below the bot role")
            except discord.HTTPException:
                pass  # not fatal: the role is still below the bot, so it remains assignable

    async def lock(self, channel: discord.abc.GuildChannel, role: discord.Role, jail_id: int) -> None:
        if channel.id == jail_id or channel.overwrites_for(role).view_channel is False:
            return
        try:
            await channel.set_permissions(role, view_channel=False, reason=WHY)
        except discord.HTTPException as exc:
            log.warning("Could not lock channel %s: %s", channel.id, exc)

    @staticmethod
    def _private(guild: discord.Guild, st: GuildState) -> dict:
        out = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
               guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True)}
        for rid in st.trusted_roles:
            if r := guild.get_role(rid):
                out[r] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
        return out

    # ------------------------------------------------------------ queries
    async def active_count(self, guild_id: int) -> int:
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS n FROM quarantine_records WHERE guild_id=? AND status='active'", (guild_id,))
        return row["n"] if row else 0

    async def is_quarantined(self, guild_id: int, user_id: int) -> bool:
        row = await self.db.fetchone(
            "SELECT 1 FROM quarantine_records WHERE guild_id=? AND user_id=? AND status='active'",
            (guild_id, user_id))
        return row is not None

    #: Backwards-compatible alias used by older call sites.
    is_jailed = is_quarantined

    async def record_of(self, guild_id: int, user_id: int) -> QuarantineEntry | None:
        row = await self.db.fetchone(
            "SELECT * FROM quarantine_records WHERE guild_id=? AND user_id=? AND status='active' "
            "ORDER BY id DESC LIMIT 1", (guild_id, user_id))
        return _entry(row) if row else None

    async def history_of(self, guild_id: int, user_id: int, limit: int = 8) -> list[Any]:
        return await self.db.fetchall(
            "SELECT * FROM quarantine_history WHERE guild_id=? AND user_id=? ORDER BY ts DESC, id DESC LIMIT ?",
            (guild_id, user_id, limit))

    async def list_active(self, guild_id: int, limit: int = 200) -> list[QuarantineEntry]:
        rows = await self.db.fetchall(
            "SELECT * FROM quarantine_records WHERE guild_id=? AND status='active' ORDER BY created_at DESC LIMIT ?",
            (guild_id, limit))
        return [_entry(r) for r in rows]

    async def recent_actions(self, guild_id: int, limit: int = 6) -> list[Any]:
        return await self.db.fetchall(
            "SELECT * FROM quarantine_history WHERE guild_id=? ORDER BY ts DESC, id DESC LIMIT ?", (guild_id, limit))

    async def _event(self, guild_id: int, user_id: int, event: str, actor_id: int | None, detail: str) -> None:
        await self.db.execute(
            "INSERT INTO quarantine_history (guild_id, user_id, ts, event, actor_id, detail) VALUES (?,?,?,?,?,?)",
            (guild_id, user_id, int(time.time()), event[:60], actor_id, detail[:400]))

    # ---------------------------------------------------------- apply/remove
    async def apply(self, member: discord.Member, st: GuildState, **kwargs) -> tuple[bool, str]:
        """Quarantine a member. One operation per member at a time."""
        async with self._member_locks[(member.guild.id, member.id)]:
            ok, note = await self._apply(member, st, **kwargs)
        if ok:
            await self._notify("applied", member.guild, st, member, kwargs.get("moderator"),
                               kwargs.get("reason", "No reason provided"), note)
        return ok, note

    async def _apply(
        self,
        member: discord.Member,
        st: GuildState,
        *,
        reason: str = "No reason provided",
        moderator: discord.abc.User | None = None,
        source: str = "command",
        expires_in_hours: int | None = None,
    ) -> tuple[bool, str]:
        """Returns (ok, human readable result)."""
        guild = member.guild
        if not st.x("quarantine_enabled"):
            return False, "Quarantine is disabled in this server."
        # Detector punishments are the only quarantine that needs no owner behind it.
        if source != "automod" and not await self.can_manage(guild, moderator):
            return False, "You need quarantine access to quarantine members. Ask the server owner."
        if moderator is not None and moderator.id == member.id:
            return False, "You cannot quarantine yourself."
        if source != "automod" and not await self.is_owner_level(guild, moderator):
            rank = getattr(moderator, "top_role", None)
            if rank is None or member.top_role >= rank:
                return False, "That member's highest role is equal to or above yours."
        if await self.is_quarantined(guild.id, member.id):
            return False, "That member is already quarantined."
        if member.id == guild.owner_id:
            return False, "The server owner cannot be quarantined."
        me = guild.me
        if me is None:
            return False, "Bot member is not cached yet."
        if member.id == me.id:
            return False, "I cannot quarantine myself."
        if member.top_role >= me.top_role:
            return False, ("That member's highest role is above my role. Move my role higher in "
                           "Server Settings > Roles.")
        if not me.guild_permissions.manage_roles:
            return False, "I need the Manage Roles permission to quarantine members."
        role = await self.ensure(guild, st)
        if role is None:
            return False, "Quarantine role is unavailable (check Manage Roles and role position)."
        if role >= me.top_role:
            return False, "The quarantine role must sit below my highest role."

        removable = [r for r in member.roles
                     if not r.is_default() and not r.managed and r < me.top_role and r.id != role.id]
        keep = [r for r in member.roles if not r.is_default() and r not in removable and r.id != role.id]
        now = int(time.time())
        hours = expires_in_hours if expires_in_hours is not None else int(st.x("quarantine_expiration_hours") or 0)
        expires_at = now + hours * 3600 if hours and hours > 0 else None
        try:
            await member.edit(roles=[*keep, role], reason=f"[AutoMod] Quarantine: {reason}"[:500])
        except discord.Forbidden:
            return False, "Discord refused the role change (permission or hierarchy problem)."
        except discord.HTTPException as exc:
            return False, f"Discord error while quarantining: {exc.status}"

        await self.db.transaction([
            ("INSERT INTO quarantine_records (guild_id, user_id, moderator_id, reason, created_at, expires_at, "
             "previous_roles, status, action_source) VALUES (?,?,?,?,?,?,?,?,?)",
             (guild.id, member.id, moderator.id if moderator else None, reason[:400], now, expires_at,
              json.dumps([r.id for r in removable]), "active", source)),
            # legacy mirror so old tooling keeps working
            ("INSERT OR IGNORE INTO jailed_members (guild_id, user_id, roles, ts) VALUES (?,?,?,?)",
             (guild.id, member.id, json.dumps([r.id for r in removable]), now)),
        ])
        await self._event(guild.id, member.id, "quarantined", moderator.id if moderator else None,
                          f"{reason[:200]} • {len(removable)} role(s) saved • source={source}")
        return True, f"{len(removable)} role(s) saved and removed."

    async def remove(self, member: discord.abc.Snowflake, st: GuildState, *,
                     guild: discord.Guild | None = None, **kwargs) -> tuple[bool, str]:
        """Release a member (also works for members who already left)."""
        guild = guild or member.guild
        key = (guild.id, member.id)
        async with self._member_locks[key]:
            self.releasing.add(key)
            try:
                ok, note = await self._remove(guild, member, st, **kwargs)
            finally:
                self.releasing.discard(key)
        if ok:
            await self._notify("released", guild, st, member, kwargs.get("moderator"),
                               kwargs.get("reason", "No reason provided"), note)
        return ok, note

    async def _remove(
        self,
        guild: discord.Guild,
        member: discord.abc.Snowflake,
        st: GuildState,
        *,
        reason: str = "No reason provided",
        moderator: discord.abc.User | None = None,
        source: str = "command",
        restore: bool | None = None,
    ) -> tuple[bool, str]:
        """Restores only eligible, manageable roles."""
        # Expiry is the only automatic release; every other one needs an owner.
        if source != "expiry" and not await self.can_manage(guild, moderator):
            return False, "You need quarantine access to release a quarantine. Ask the server owner."
        record = await self.record_of(guild.id, member.id)
        if record is None:
            return False, "That member is not quarantined."
        target = guild.get_member(member.id)
        if target is None:
            # Left the server while quarantined: close the record without role edits.
            await self._close(record, moderator.id if moderator else None, "left the server", "released")
            return True, "Record closed (the member had already left the server)."
        role = self.find_role(guild, st)

        me = guild.me
        if not me.guild_permissions.manage_roles:
            return False, "I need the Manage Roles permission to release members."
        if target.top_role >= me.top_role and target.id != guild.owner_id:
            return False, "That member's highest role is above mine; I cannot change their roles."

        do_restore = st.x("quarantine_restore_roles") if restore is None else restore
        current = [r for r in target.roles if not r.is_default() and (role is None or r.id != role.id)]
        eligible: list[discord.Role] = []
        skipped = 0
        if do_restore:
            current_ids = {r.id for r in current}
            for rid in record.previous_roles:
                r = guild.get_role(rid)
                if r is None or r.managed or r.is_default() or r >= me.top_role or r.id in current_ids:
                    skipped += 1
                    continue
                eligible.append(r)
            # Never restore @everyone or roles that would exceed the bot's own position.
            eligible = eligible[:MAX_RESTORE]
        new_roles = [*current, *eligible]
        try:
            await target.edit(roles=new_roles, reason=f"[AutoMod] Release from quarantine: {reason}"[:500])
        except discord.Forbidden:
            return False, "Discord refused the role change (permission or hierarchy problem)."
        except discord.HTTPException as exc:
            return False, f"Discord error while releasing: {exc.status}"

        note = f"restored {len(eligible)} role(s)" + (f", skipped {skipped}" if skipped else "")
        await self._close(record, moderator.id if moderator else None, note, "released")
        await self._event(guild.id, member.id, "released", moderator.id if moderator else None,
                          f"{reason[:200]} • {note} • source={source}")
        return True, note

    async def _close(self, record: QuarantineEntry, actor_id: int | None, note: str, status: str) -> None:
        await self.db.transaction([
            ("UPDATE quarantine_records SET status=?, removed_by=?, removed_at=?, recovery=? WHERE id=?",
             (status, actor_id, int(time.time()), note[:300], record.id)),
            ("DELETE FROM jailed_members WHERE guild_id=? AND user_id=?", (record.guild_id, record.user_id)),
        ])

    # --------------------------------------------------------- expiry loop
    async def expire_due(self, guild: discord.Guild, st: GuildState) -> int:
        now = int(time.time())
        rows = await self.db.fetchall(
            "SELECT * FROM quarantine_records WHERE guild_id=? AND status='active' "
            "AND expires_at IS NOT NULL AND expires_at<=?", (guild.id, now))
        released = 0
        for row in rows:
            rec = _entry(row)
            member = guild.get_member(rec.user_id)
            if member is None:
                await self._close(rec, None, "expired while absent", "expired")
                continue
            ok, _ = await self.remove(member, st, reason="Quarantine expired", source="expiry")
            if ok:
                released += 1
        return released

    # ------------------------------------------------------------ recovery
    async def repair(self, guild: discord.Guild, st: GuildState) -> list[str]:
        """Re-apply the role to members who lost it while still quarantined."""
        now = time.monotonic()
        if now - self._last_recovery.get(guild.id, 0) < RECOVERY_COOLDOWN:
            return []
        self._last_recovery[guild.id] = now
        notes: list[str] = []
        if not st.x("quarantine_recovery"):
            return notes
        role = self.find_role(guild, st)
        if role is None:
            role = await self.ensure(guild, st)
            if role is None:
                return notes
            notes.append("recreated the quarantine role")
        records = await self.list_active(guild.id)
        for rec in records:
            member = guild.get_member(rec.user_id)
            if member is None or role in member.roles or (guild.id, rec.user_id) in self.releasing:
                continue
            try:
                await member.add_roles(role, reason="[AutoMod] Re-apply quarantine")
                notes.append(f"re-applied quarantine to <@{member.id}>")
                await self._event(guild.id, member.id, "quarantine-reapplied", guild.me.id,
                                  "role had been removed by someone else")
            except discord.HTTPException:
                pass
        return notes

    async def tamper_check(self, guild: discord.Guild, st: GuildState, *, role_deleted: bool = False,
                           actor_id: int | None = None) -> list[str]:
        """Called on role delete / role update to repair and log violations."""
        notes: list[str] = []
        if role_deleted:
            role = await self.ensure(guild, st)
            if role is not None:
                notes.append("quarantine role was deleted and has been recreated")
                await self._event(guild.id, 0, "role-recreated", actor_id,
                                  "quarantine role deleted; recreated automatically")
            return notes
        role = self.find_role(guild, st)
        if role is None:
            return await self.tamper_check(guild, st, role_deleted=True, actor_id=actor_id)
        anchor = self.anchor_role(guild)
        if role < anchor and role.position != anchor.position - 1:
            await self._position(guild, role, anchor)
            notes.append("quarantine role was moved and has been put back below the bot role")
        if role >= guild.me.top_role:
            notes.append("quarantine role was moved above the bot and cannot be used")
            await self._event(guild.id, 0, "role-too-high", actor_id, "role moved above the bot")
            return notes
        if role.permissions != discord.Permissions.none():
            try:
                await role.edit(permissions=discord.Permissions.none(), reason="[AutoMod] Quarantine role repair")
                notes.append("quarantine role permissions were reset")
            except discord.HTTPException:
                pass
        return notes


    # --------------------------------------------------------- diagnostics
    async def diagnostics(self, guild: discord.Guild, st: GuildState) -> list[str]:
        """Read-only health check of the role, its channel locks and active members."""
        role = self.find_role(guild, st)
        if role is None:
            return ["❌ The quarantine role does not exist. Run Automatic Setup."]
        anchor = self.anchor_role(guild)
        jail_id = await self.channel_id(guild.id)
        out = [f"{'✅' if role < guild.me.top_role and not role.managed else '❌'} Role can be assigned",
               f"{'✅' if role.position == anchor.position - 1 else '⚠️'} Position {role.position} "
               f"(expected {max(1, anchor.position - 1)})",
               f"{'✅' if role.permissions == discord.Permissions.none() else '⚠️'} Role has no server permissions"]
        unlocked = [c for c in guild.channels
                    if c.id != jail_id and c.overwrites_for(role).view_channel is not False]
        out.append(f"{'✅' if not unlocked else '⚠️'} {len(unlocked)} channel(s) not locked")
        out.append(f"{'✅' if jail_id and guild.get_channel(jail_id) else '❌'} Quarantine channel")
        lost = sum(1 for r in await self.list_active(guild.id)
                   if (m := guild.get_member(r.user_id)) is not None and role not in m.roles)
        out.append(f"{'✅' if not lost else '⚠️'} {lost} quarantined member(s) missing the role")
        out.append("-# Server owners and administrators can override role restrictions.")
        return out


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def render_overview(guild: discord.Guild, role: discord.Role | None, active: int,
                    recent: list[Any], recovery_ok: bool) -> str:
    lines = [
        "## 🔒 Quarantine Management",
        f"**Active members:** {active}",
        f"**Role:** {role.mention if role else 'not created'} "
        f"({'position ' + str(role.position) if role else 'run automatic setup'})",
        f"**Role assignable:** {'✅' if role and role < guild.me.top_role and not role.managed else '❌'}",
        f"**Automatic recovery:** {'enabled' if recovery_ok else 'disabled'}",
    ]
    if recent:
        lines += ["", "**Recent actions**"]
        icons = {"quarantined": "🔒", "released": "🔓", "quarantine-reapplied": "♻️",
                 "role-recreated": "🛠️", "role-too-high": "⚠️"}
        for r in recent[:6]:
            icon = icons.get(r["event"], "•")
            lines.append(f"{icon} <t:{r['ts']}:R> **{r['event']}** → <@{r['user_id']}>"
                         + (f" by <@{r['actor_id']}>" if r["actor_id"] else "")
                         + (f" — {r['detail'][:80]}" if r["detail"] else ""))
    else:
        lines += ["", "*No quarantine actions yet.*"]
    return "\n".join(lines)[:3600]


def render_entry(guild: discord.Guild, rec: QuarantineEntry, history: list[Any]) -> str:
    roles = [guild.get_role(r) for r in rec.previous_roles]
    role_text = ", ".join(r.name for r in roles if r) or "none"
    missing = sum(1 for r in roles if r is None)
    lines = [
        f"## 🔒 Quarantine — <@{rec.user_id}>",
        f"**Status:** {rec.status.title()} • **Case:** `#{rec.id}`",
        f"**Moderator:** {f'<@{rec.moderator_id}>' if rec.moderator_id else 'unknown'}",
        f"**Reason:** {rec.reason or '—'}",
        f"**Quarantined:** <t:{rec.created_at}:f> (<t:{rec.created_at}:R>)",
        f"**Expires:** " + (f"<t:{rec.expires_at}:f>" if rec.expires_at else "never"),
        f"**Saved roles ({len(rec.previous_roles)}):** {role_text[:400]}"
        + (f" • {missing} no longer exist" if missing else ""),
    ]
    if rec.removed_at:
        lines.append(f"**Released:** <t:{rec.removed_at}:f> by "
                     f"{f'<@{rec.removed_by}>' if rec.removed_by else 'system'} — {rec.recovery or ''}")
    if history:
        lines += ["", "**History**"]
        for h in history[:6]:
            lines.append(f"• <t:{h['ts']}:R> **{h['event']}**"
                         + (f" by <@{h['actor_id']}>" if h["actor_id"] else "")
                         + (f" — {h['detail'][:90]}" if h["detail"] else ""))
    return "\n".join(lines)[:3600]


def render_list(entries: list[QuarantineEntry], page: int, pages: int, total: int) -> str:
    lines = [f"## 🔒 Quarantined Members\n-# {total} active • page {page + 1}/{pages}"]
    if not entries:
        lines.append("*Nobody is quarantined.*")
    for e in entries:
        expires = f"<t:{e.expires_at}:R>" if e.expires_at else "never"
        lines.append(f"🔒 <@{e.user_id}> (`{e.user_id}`) • by {f'<@{e.moderator_id}>' if e.moderator_id else 'system'} "
                     f"• <t:{e.created_at}:R> • expires {expires}\n-# {(e.reason or 'no reason')[:110]}")
    return "\n".join(lines)[:3600]
