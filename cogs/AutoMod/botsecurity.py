"""Bot security: permission scanner, behaviour monitor, trusted registry, ownership tracking.

Everything here is read-only analysis over data Discord actually exposes
(member permissions, audit-log ``bot_add`` entries, interaction counts observed by
the bot). No private tokens, no hidden endpoints.
"""
from __future__ import annotations

import collections
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import discord

from .config import WHITELIST_IDS, GuildState
from .database import Database

log = logging.getLogger("automod.botsecurity")

#: permission -> (weight, human reason)
CRITICAL_PERMS: dict[str, tuple[int, str]] = {
    "administrator": (40, "Full control over the server, bypasses every other permission"),
    "manage_guild": (15, "Can change server settings and integrations"),
    "manage_roles": (15, "Can grant itself or others any role below its own"),
    "manage_channels": (12, "Can create, delete and overwrite channels"),
    "manage_webhooks": (10, "Can create webhooks that impersonate users"),
    "ban_members": (10, "Can ban any member below its role"),
    "kick_members": (8, "Can kick any member below its role"),
    "manage_messages": (6, "Can read and purge message history"),
    "moderate_members": (6, "Can time out members"),
    "mention_everyone": (5, "Can mass-ping the server"),
    "manage_nicknames": (4, "Can rename members"),
    "manage_threads": (4, "Can manage and delete threads"),
    "create_instant_invite": (2, "Can create invite links"),
    "manage_expressions": (3, "Can delete emojis and stickers"),
    "manage_events": (3, "Can create and delete scheduled events"),
    "view_audit_log": (5, "Can read moderation history"),
}
HIGH_RISK_THRESHOLD = 45
MEDIUM_RISK_THRESHOLD = 25


@dataclass
class BotFinding:
    bot_id: int
    name: str
    risk: int
    severity: str
    perms: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def top_perms(self) -> str:
        return ", ".join(self.perms[:6]) or "none"


@dataclass
class BehaviourStat:
    messages: int = 0
    interactions: int = 0
    dms: int = 0
    first_seen: float = 0.0
    last_seen: float = 0.0


def scan_permissions(member: discord.Member) -> BotFinding:
    """Score one bot's effective guild permissions."""
    perms = member.guild_permissions
    risk = 0
    found: list[str] = []
    notes: list[str] = []
    for name, (weight, reason) in CRITICAL_PERMS.items():
        if getattr(perms, name, False):
            risk += weight
            found.append(name)
            if weight >= 15:
                notes.append(reason)
    risk = min(100, risk)
    if risk >= HIGH_RISK_THRESHOLD:
        severity = "critical" if risk >= 80 else "high"
    elif risk >= MEDIUM_RISK_THRESHOLD:
        severity = "medium"
    else:
        severity = "low"
    if member.id == member.guild.me.id:
        notes.append("This is the security bot itself")
    return BotFinding(member.id, str(member), risk, severity, found, notes)


def scan_guild_bots(guild: discord.Guild, st: GuildState | None) -> list[BotFinding]:
    out = []
    for m in guild.members:
        if m.bot:
            out.append(scan_permissions(m))
    out.sort(key=lambda f: -f.risk)
    return out


class BotSecurity:
    """Behaviour monitor + trusted registry + ownership cache."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.behaviour: dict[tuple[int, int], BehaviourStat] = {}
        self._msg_window: dict[tuple[int, int], collections.deque] = {}
        self.owner_cache: dict[tuple[int, int], int | None] = {}
        self._int_cache: dict[tuple[int, int], Any] = {}
        self._int_window: dict[tuple[int, int], collections.deque] = {}

    # ------------------------------------------------------------ trusted
    @staticmethod
    def is_trusted(st: GuildState | None, guild: discord.Guild, bot_id: int) -> bool:
        if bot_id in WHITELIST_IDS or (guild.me and bot_id == guild.me.id):
            return True
        return bool(st and bot_id in st.trusted_bots)

    # ---------------------------------------------------------- behaviour
    def observe_message(self, guild_id: int, bot_id: int, channel_id: int) -> int:
        """Count bot messages in a 10s window; returns the window count."""
        now = time.monotonic()
        key = (guild_id, bot_id)
        dq = self._msg_window.setdefault(key, collections.deque(maxlen=400))
        dq.append((now, channel_id))
        while dq and now - dq[0][0] > 10:
            dq.popleft()
        stat = self.behaviour.setdefault(key, BehaviourStat(first_seen=now))
        stat.messages += 1
        stat.last_seen = now
        return len(dq)

    def observe_interaction(self, guild_id: int, bot_id: int) -> int:
        now = time.monotonic()
        key = (guild_id, bot_id)
        dq = self._int_window.setdefault(key, collections.deque(maxlen=400))
        dq.append((now, -1))
        while dq and now - dq[0][0] > 10:
            dq.popleft()
        stat = self.behaviour.setdefault(key, BehaviourStat(first_seen=now))
        stat.interactions += 1
        stat.last_seen = now
        return len(dq)

    def window_count(self, guild_id: int, bot_id: int) -> int:
        dq = self._msg_window.get((guild_id, bot_id))
        if not dq:
            return 0
        now = time.monotonic()
        return sum(1 for ts, _ in dq if now - ts <= 10)

    def stat(self, guild_id: int, bot_id: int) -> BehaviourStat:
        return self.behaviour.get((guild_id, bot_id), BehaviourStat())

    async def record(self, guild_id: int, bot_id: int, kind: str, amount: int = 1, detail: str = "") -> None:
        try:
            await self.db.execute(
                "INSERT INTO bot_activity (guild_id, bot_id, ts, kind, amount, detail) VALUES (?,?,?,?,?,?)",
                (guild_id, bot_id, int(time.time()), kind[:40], amount, detail[:200]))
        except Exception:  # noqa: BLE001
            log.exception("Could not record bot activity")

    async def activity(self, guild_id: int, since: int, limit: int = 10) -> list[Any]:
        return await self.db.fetchall(
            "SELECT bot_id, kind, SUM(amount) AS n, MAX(ts) AS last FROM bot_activity "
            "WHERE guild_id=? AND ts>=? GROUP BY bot_id, kind ORDER BY n DESC LIMIT ?",
            (guild_id, since, limit))

    # ---------------------------------------------------------- ownership
    async def owner_of(self, guild: discord.Guild, bot: discord.Member) -> int | None:
        """Who added this bot (best effort, audit log may be incomplete/expired)."""
        key = (guild.id, bot.id)
        if key in self.owner_cache:
            return self.owner_cache[key]
        adder: int | None = None
        if guild.me.guild_permissions.view_audit_log:
            try:
                async for entry in guild.audit_logs(limit=60, action=discord.AuditLogAction.bot_add):
                    if getattr(entry.target, "id", None) == bot.id:
                        adder = entry.user_id or (entry.user.id if entry.user else None)
                        break
            except (discord.Forbidden, discord.HTTPException):
                adder = None
        if adder is not None:  # the audit entry can lag behind the join: do not cache misses
            self.owner_cache[key] = adder
        return adder

    async def owner_history(self, guild: discord.Guild, bot_id: int, limit: int = 5) -> list[Any]:
        """Every ``bot_add`` entry for this bot that Discord still retains."""
        if not guild.me.guild_permissions.view_audit_log:
            return []
        out = []
        try:
            async for entry in guild.audit_logs(limit=100, action=discord.AuditLogAction.bot_add):
                if getattr(entry.target, "id", None) == bot_id:
                    out.append(entry)
                    if len(out) >= limit:
                        break
        except (discord.Forbidden, discord.HTTPException):
            pass
        return out

    # ------------------------------------------------- integration check
    async def integration_of(self, guild: discord.Guild, bot: discord.Member) -> discord.Integration | None:
        key = (guild.id, bot.id)
        if key in self._int_cache:
            return self._int_cache[key]
        if not guild.me.guild_permissions.manage_guild:
            self._int_cache[key] = None
            return None
        try:
            for integ in await guild.integrations():
                if getattr(getattr(integ, "application", None), "id", None) == bot.id:
                    self._int_cache[key] = integ
                    return integ
        except (discord.Forbidden, discord.HTTPException):
            pass
        self._int_cache[key] = None
        return None

    def prune(self) -> None:
        now = time.monotonic()
        for key in list(self._msg_window):
            dq = self._msg_window[key]
            while dq and now - dq[0][0] > 60:
                dq.popleft()
            if not dq:
                del self._msg_window[key]
        for key in [k for k, dq in self._int_window.items() if not dq or now - dq[-1][0] > 60]:
            del self._int_window[key]


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def render_bot_overview(guild: discord.Guild, findings: list[BotFinding], st: GuildState | None) -> str:
    bots = [m for m in guild.members if m.bot]
    trusted = sum(1 for m in bots if BotSecurity.is_trusted(st, guild, m.id))
    high = [f for f in findings if f.risk >= HIGH_RISK_THRESHOLD]
    unverified = [m for m in bots if not m.public_flags.verified_bot]
    lines = [
        "## 🤖 Bot Security",
        f"**Bots in server:** {len(bots)} • **Trusted:** {trusted} • **Untrusted:** {len(bots) - trusted}",
        f"**High-risk permission sets:** {len(high)} • **Unverified bots:** {len(unverified)}",
        "",
        "**Highest risk**",
    ]
    if not findings:
        lines.append("*No bots found.*")
    for f in findings[:8]:
        badge = "✅" if BotSecurity.is_trusted(st, guild, f.bot_id) else "⚠️"
        lines.append(f"{badge} **{f.name}** — risk **{f.risk}**/{100} ({f.severity}) • `{f.top_perms}`")
    if high:
        lines += ["", "**Recommended:** review permissions for " + ", ".join(f"<@{f.bot_id}>" for f in high[:5])]
    return "\n".join(lines)[:3800]


def render_finding(f: BotFinding, trusted: bool, added_by: int | None, verified: bool,
                   behaviour: BehaviourStat | None = None) -> str:
    lines = [
        f"## 🤖 {f.name}",
        f"**Bot ID:** `{f.bot_id}` • **Trusted:** {'yes' if trusted else 'no'} • "
        f"**Verified by Discord:** {'yes' if verified else 'no'}",
        f"**Permission risk:** {f.risk}/100 ({f.severity})",
        f"**Added by:** {f'<@{added_by}>' if added_by else 'unknown (audit log unavailable)'}",
    ]
    if f.perms:
        lines.append("**Elevated permissions:** " + ", ".join(f"`{p}`" for p in f.perms[:12]))
    else:
        lines.append("**Elevated permissions:** none")
    for note in f.notes[:4]:
        lines.append(f"-# {note}")
    if behaviour and (behaviour.messages or behaviour.interactions):
        lines.append(f"**Observed:** {behaviour.messages} messages • {behaviour.interactions} interactions")
    return "\n".join(lines)[:3500]


def dump_findings(findings: list[BotFinding]) -> str:
    return json.dumps([{"bot_id": f.bot_id, "name": f.name, "risk": f.risk, "perms": f.perms}
                       for f in findings], default=str)
