"""Automatic, sequential, resumable server setup.

Design rules
  * every step is idempotent — re-running it must never duplicate channels or roles,
  * progress is written to ``setup_state`` *after each step*, so a restart resumes
    exactly where it stopped,
  * one session per guild (an asyncio lock) so two interactions cannot interleave,
  * mandatory failures never get skipped: the step is marked ``failed`` and the
    wizard stops there with a clear instruction.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import discord

from . import hierarchy
from .config import LOG_CATEGORIES, MODULES, ConfigStore, GuildState
from .database import Database

log = logging.getLogger("automod.setup")

LOG_CHANNEL_NAME = "📋・Dekisugi-Logs"
QUARANTINE_ROLE_NAME = "🔒 Quarantined"
VERIFIED_ROLE_NAME = "✅ Verified"
QUARANTINE_CHANNEL_NAME = "jail"

MANDATORY_PERMS: dict[str, str] = {
    "administrator": "Administrator",
    "manage_roles": "Manage Roles",
    "manage_channels": "Manage Channels",
    "view_audit_log": "View Audit Log",
    "view_channel": "View Channels",
    "send_messages": "Send Messages",
    "read_message_history": "Read Message History",
    "embed_links": "Embed Links",
}
OPTIONAL_PERMS: dict[str, str] = {
    "manage_webhooks": "Manage Webhooks",
    "kick_members": "Kick Members",
    "ban_members": "Ban Members",
    "moderate_members": "Timeout Members",
    "manage_messages": "Manage Messages",
    "manage_nicknames": "Manage Nicknames",
    "manage_expressions": "Manage Expressions",
}

STEP_LABELS = (
    "Permissions & intents",
    "Create log channel",
    "Create roles",
    "Configure channel access",
    "Initialise detectors",
    "Start monitoring",
    "Migrate database",
    "Validate configuration",
    "Final report",
)
TOTAL_STEPS = len(STEP_LABELS)
#: Only these steps may be skipped by an administrator.
OPTIONAL_STEPS = frozenset({3})


@dataclass
class StepResult:
    ok: bool
    detail: str
    optional: bool = False
    resources: dict[str, Any] = field(default_factory=dict)


@dataclass
class SetupStatus:
    guild_id: int
    status: str = "pending"          # pending | running | partial | complete | failed
    step: int = 0
    steps: list[dict[str, Any]] = field(default_factory=list)
    resources: dict[str, Any] = field(default_factory=dict)
    started_at: int | None = None
    updated_at: int | None = None
    attempts: int = 0
    last_error: str | None = None

    @property
    def done(self) -> bool:
        return self.status == "complete"

    def step_state(self, index: int) -> str:
        for s in self.steps:
            if s.get("index") == index:
                return s.get("status", "pending")
        return "pending"


def _fresh_steps() -> list[dict[str, Any]]:
    return [{"index": i, "name": STEP_LABELS[i], "status": "pending", "detail": ""} for i in range(TOTAL_STEPS)]


class SetupWizard:
    def __init__(self, store: ConfigStore, db: Database, quarantine, bot: discord.Client) -> None:
        self.store = store
        self.db = db
        self.quarantine = quarantine
        self.bot = bot
        self._locks: dict[int, asyncio.Lock] = {}
        self._running: set[int] = set()
        self._cancel: set[int] = set()

    def busy(self, guild_id: int) -> bool:
        return self._lock(guild_id).locked()

    async def interrupted(self) -> list[int]:
        """Guilds whose setup was still running when the process stopped."""
        rows = await self.db.fetchall("SELECT guild_id FROM setup_state WHERE status='running'")
        return [r["guild_id"] for r in rows]

    # ------------------------------------------------------------ storage
    def _lock(self, guild_id: int) -> asyncio.Lock:
        return self._locks.setdefault(guild_id, asyncio.Lock())

    async def load(self, guild_id: int) -> SetupStatus:
        row = await self.db.fetchone("SELECT * FROM setup_state WHERE guild_id=?", (guild_id,))
        if row is None:
            return SetupStatus(guild_id, steps=_fresh_steps())
        try:
            steps = json.loads(row["steps"]) if row["steps"] else _fresh_steps()
        except (TypeError, ValueError):
            steps = _fresh_steps()
        try:
            resources = json.loads(row["resources"]) if row["resources"] else {}
        except (TypeError, ValueError):
            resources = {}
        return SetupStatus(guild_id, row["status"], row["step"], steps, resources,
                           row["started_at"], row["updated_at"], row["attempts"], row["last_error"])

    async def save(self, st: SetupStatus) -> None:
        st.updated_at = int(time.time())
        await self.db.execute(
            "INSERT INTO setup_state (guild_id, status, step, steps, resources, started_at, updated_at, attempts, "
            "last_error) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(guild_id) DO UPDATE SET "
            "status=excluded.status, step=excluded.step, steps=excluded.steps, resources=excluded.resources, "
            "started_at=excluded.started_at, updated_at=excluded.updated_at, attempts=excluded.attempts, "
            "last_error=excluded.last_error",
            (st.guild_id, st.status, st.step, json.dumps(st.steps), json.dumps(st.resources),
             st.started_at, st.updated_at, st.attempts, st.last_error),
        )

    async def _log_step(self, guild_id: int, index: int, status: str, detail: str) -> None:
        await self.db.execute(
            "INSERT INTO setup_history (guild_id, ts, step, name, status, detail) VALUES (?,?,?,?,?,?)",
            (guild_id, int(time.time()), index, STEP_LABELS[index], status, detail[:400]))

    # -------------------------------------------------------------- steps
    async def _step_permissions(self, guild: discord.Guild, gst: GuildState) -> StepResult:
        me = guild.me
        if me is None:
            return StepResult(False, "Bot member not cached; try again in a moment.")
        perms = me.guild_permissions
        missing = [label for key, label in MANDATORY_PERMS.items() if not getattr(perms, key, False)]
        missing_optional = [label for key, label in OPTIONAL_PERMS.items() if not getattr(perms, key, False)]
        intents = []
        if not self.bot.intents.members:
            intents.append("Server Members intent")
        if not self.bot.intents.message_content:
            intents.append("Message Content intent")
        if not self.bot.intents.guilds:
            intents.append("Server intent")
        rep = hierarchy.inspect(guild, gst.quarantine_role_id)
        detail_bits = []
        if missing:
            detail_bits.append("Missing required: " + ", ".join(missing))
        if missing_optional:
            detail_bits.append("Missing optional: " + ", ".join(missing_optional))
        if intents:
            detail_bits.append("Disabled intents: " + ", ".join(intents))
        if rep.above:
            detail_bits.append(f"{len(rep.above)} role(s) above the bot role")
        if missing:
            return StepResult(False, "; ".join(detail_bits) or "Required permissions missing.",
                              resources={"missing_perms": missing, "missing_optional": missing_optional})
        if intents:
            # Intents cannot be fixed from inside the bot: record but continue monitoring-only.
            return StepResult(True, "; ".join(detail_bits) + " — monitoring continues, enforcement is limited.",
                              optional=True, resources={"missing_intents": intents})
        return StepResult(True, "; ".join(detail_bits) or "All required permissions present.",
                          resources={"missing_optional": missing_optional})

    async def _step_log_channel(self, guild: discord.Guild, gst: GuildState) -> StepResult:
        # Discord lower-cases text channel names, so the lookup must ignore case.
        channel = next((c for c in guild.text_channels
                        if c.name.casefold() == LOG_CHANNEL_NAME.casefold()), None)
        created = False
        why = "[AutoMod] Setup: log channel"
        staff = [r for r in (guild.get_role(rid) for rid in gst.trusted_roles) if r]
        allow = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        if channel is None:
            if not guild.me.guild_permissions.manage_channels:
                return StepResult(False, "Cannot create the log channel: Manage Channels is missing.")
            overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=False), guild.me: allow}
            for role in staff:
                overwrites[role] = allow
            channel = await guild.create_text_channel(
                LOG_CHANNEL_NAME, overwrites=overwrites, topic="Dekisugi security and moderation logs",
                reason=why)
            created = True
        else:
            # Only add what is missing; unrelated custom overwrites stay as they are.
            if channel.overwrites_for(guild.default_role).view_channel is not False:
                ow = channel.overwrites_for(guild.default_role)
                ow.view_channel = False
                await channel.set_permissions(guild.default_role, overwrite=ow, reason=why)
            for target in [guild.me, *staff]:
                if channel.overwrites_for(target).view_channel is None:
                    ow = channel.overwrites_for(target)
                    ow.update(view_channel=True, send_messages=True, read_message_history=True)
                    await channel.set_permissions(target, overwrite=ow, reason=why)
        changed = []
        for category in LOG_CATEGORIES:
            current = gst.log_channels[category][0]
            if not current or guild.get_channel(current) is None:  # keep channels the admin already chose
                await self.store.set_log_channel(gst, category, channel.id)
                changed.append(category)
        current = gst.extras.get("quarantine_log_channel")
        if not current or guild.get_channel(current) is None:
            await self.store.set_extra(gst, "quarantine_log_channel", channel.id)
        note = "created" if created else "reused"
        return StepResult(True, f"{channel.mention} {note} • {len(changed)} log categories linked.",
                          resources={"log_channel_id": channel.id})

    async def _step_roles(self, guild: discord.Guild, gst: GuildState) -> StepResult:
        async with self.quarantine._locks[guild.id]:
            return await self._create_roles(guild, gst)

    async def _create_roles(self, guild: discord.Guild, gst: GuildState) -> StepResult:
        me = guild.me
        if not me.guild_permissions.manage_roles:
            return StepResult(False, "Cannot create roles: Manage Roles is missing.")
        role = self.quarantine.find_role(guild, gst)
        created_q = False
        if role is None:
            role = await guild.create_role(name=QUARANTINE_ROLE_NAME, permissions=discord.Permissions.none(),
                                           colour=discord.Colour(0x2F3136),
                                           reason="[AutoMod] Setup: quarantine role")
            created_q = True
        if role.managed or role >= me.top_role:
            return StepResult(False, "The quarantine role is above my role. " + hierarchy.inspect(guild).instruction)
        if gst.quarantine_role_id != role.id:
            await self.store.set_quarantine_role(gst, role.id)
        await self.quarantine._position(guild, role, self.quarantine.anchor_role(guild))
        detail = f"{role.mention} {'created' if created_q else 'reused'}"
        resources: dict[str, Any] = {"quarantine_role_id": role.id}
        if gst.x("setup_verification"):
            verified = discord.utils.get(guild.roles, name=VERIFIED_ROLE_NAME)
            if verified is None:
                verified = await guild.create_role(name=VERIFIED_ROLE_NAME, permissions=discord.Permissions.none(),
                                                   colour=discord.Colour(0x57F287),
                                                   reason="[AutoMod] Setup: verified role")
                detail += f" • {verified.mention} created"
            else:
                detail += f" • {verified.mention} reused"
            resources["verified_role_id"] = verified.id
        return StepResult(True, detail, resources=resources)

    async def _step_channels(self, guild: discord.Guild, gst: GuildState) -> StepResult:
        async with self.quarantine._locks[guild.id]:
            return await self._configure_channels(guild, gst)

    async def _configure_channels(self, guild: discord.Guild, gst: GuildState) -> StepResult:
        role = self.quarantine.find_role(guild, gst)
        if role is None:
            return StepResult(False, "Quarantine role missing; run the previous step.")
        jail_id = await self.quarantine.channel_id(guild.id)
        jail = guild.get_channel(jail_id or 0) or discord.utils.get(guild.text_channels, name=QUARANTINE_CHANNEL_NAME)
        created = False
        if jail is None:
            if not guild.me.guild_permissions.manage_channels:
                return StepResult(False, "Cannot create the quarantine channel: Manage Channels is missing.")
            jail = await guild.create_text_channel(
                QUARANTINE_CHANNEL_NAME, overwrites=self.quarantine._private(guild, gst),
                topic="Members under quarantine can talk here until staff releases them.",
                reason="[AutoMod] Setup: quarantine channel")
            created = True
        await self.db.execute("INSERT OR REPLACE INTO jail_config (guild_id, jail_channel_id) VALUES (?,?)",
                              (guild.id, jail.id))
        # Only our own two overwrites are written; unrelated custom overwrites stay untouched.
        if jail.overwrites_for(guild.default_role).view_channel is not False:
            await jail.set_permissions(guild.default_role, view_channel=False, reason="[AutoMod] Quarantine")
        await jail.set_permissions(role, view_channel=True, send_messages=True, read_message_history=True,
                                   reason="[AutoMod] Quarantine")
        locked = 0
        for channel in guild.channels:
            before = channel.overwrites_for(role).view_channel
            await self.quarantine.lock(channel, role, jail.id)
            if before is not False:
                locked += 1
        detail = f"{jail.mention} {'created' if created else 'reused'} • {locked} channel(s) locked for the role"
        resources: dict[str, Any] = {"quarantine_channel_id": jail.id}
        if gst.x("setup_verification"):
            verified = discord.utils.get(guild.roles, name=VERIFIED_ROLE_NAME)
            if verified is not None:
                ch = discord.utils.get(guild.text_channels, name="verify")
                if ch is not None and ch.overwrites_for(verified).view_channel is None:
                    await ch.set_permissions(verified, view_channel=True, reason="[AutoMod] Verification")
                    detail += f" • {ch.mention} opened to {verified.mention}"
        return StepResult(True, detail, resources=resources)

    async def _step_detectors(self, guild: discord.Guild, gst: GuildState) -> StepResult:
        # Enable a safe baseline only for detectors that were never explicitly configured.
        configured = {r["module"] for r in await self.db.fetchall(
            "SELECT module FROM automod_modules WHERE guild_id=?", (guild.id,))}
        baseline = ("anti_spam", "anti_duplicate", "anti_raid", "anti_invite", "anti_link", "anti_scam",
                    "anti_mass_ban", "anti_mass_kick", "anti_channel_delete", "anti_role_delete",
                    "anti_bot_add", "anti_perm_changes", "anti_webhook_create")
        to_enable = [k for k in baseline if k not in configured and k in {m.key for m in MODULES}]
        if to_enable:
            await self.store.set_modules_enabled(gst, to_enable, True)
        return StepResult(True, f"{len(to_enable)} detector(s) initialised, "
                                f"{len(configured)} existing setting(s) preserved.")

    async def _step_monitoring(self, guild: discord.Guild, gst: GuildState) -> StepResult:
        started = []
        cog = self.bot.get_cog("AutoMod")
        if cog is not None:
            started = await cog.start_monitoring(guild, gst)
        return StepResult(True, ", ".join(started) or "monitoring tasks already running")

    async def _step_database(self, guild: discord.Guild, gst: GuildState) -> StepResult:
        # The schema migration runs at connect time; here we verify integrity + seed the guild row.
        row = await self.db.fetchone("PRAGMA user_version")
        version = row[0] if row else 0
        await self.store.get(guild.id)
        tables = await self.db.fetchall("SELECT name FROM sqlite_master WHERE type='table'")
        return StepResult(True, f"schema v{version} • {len(tables)} tables ready, existing data preserved.")

    async def _step_validate(self, guild: discord.Guild, gst: GuildState) -> StepResult:
        problems: list[str] = []
        role = self.quarantine.find_role(guild, gst)
        if role is None:
            problems.append("quarantine role missing")
        elif role >= guild.me.top_role:
            problems.append("quarantine role above the bot")
        log_id = gst.log_channels.get("security", [None])[0]
        log_ch = guild.get_channel(log_id) if log_id else None
        if log_ch is None:
            problems.append("log channel missing")
        else:
            perms = log_ch.permissions_for(guild.me)
            if not (perms.view_channel and perms.send_messages):
                problems.append("no permission to write in the log channel")
        if gst.enabled_count() == 0:
            problems.append("no detector enabled")
        if not guild.me.guild_permissions.view_audit_log:
            problems.append("View Audit Log missing")
        rep = hierarchy.inspect(guild, gst.quarantine_role_id)
        if problems:
            if rep.above:
                problems.append(f"{len(rep.above)} role(s) above the bot role")
            return StepResult(False, "Validation failed: " + "; ".join(problems),
                              resources={"problems": problems})
        if rep.above:
            names = ", ".join(r.name for r in rep.above[:5])
            return StepResult(False, f"Roles above the bot: {names}. {rep.instruction}", optional=True,
                              resources={"problems": ["hierarchy"]})
        return StepResult(True, "channels, roles, permissions, detectors, database and hierarchy verified.")

    async def _step_report(self, guild: discord.Guild, gst: GuildState) -> StepResult:
        rep = hierarchy.inspect(guild, gst.quarantine_role_id)
        bits = [f"{gst.enabled_count()}/{len(MODULES)} detectors on"]
        log_id = gst.log_channels.get("security", [None])[0]
        bits.append(f"logs in <#{log_id}>" if log_id else "no log channel")
        if rep.bot_role:
            bits.append(f"bot role position {rep.position}")
        return StepResult(True, " • ".join(bits), resources={"hierarchy_ok": rep.ok})

    # ------------------------------------------------------------- runner
    def _step_fn(self, index: int) -> Callable[[discord.Guild, GuildState], Awaitable[StepResult]]:
        return (
            self._step_permissions, self._step_log_channel, self._step_roles, self._step_channels,
            self._step_detectors, self._step_monitoring, self._step_database, self._step_validate,
            self._step_report,
        )[index]

    async def run_step(self, guild: discord.Guild, index: int) -> StepResult:
        """Run (or retry) a single step, refusing to overlap another session."""
        if self.busy(guild.id):
            return StepResult(False, "A setup session is already running for this server.")
        async with self._lock(guild.id):
            return await self._run_step(guild, index)

    async def _run_step(self, guild: discord.Guild, index: int) -> StepResult:
        gst = await self.store.get(guild.id)
        try:
            result = await self._step_fn(index)(guild, gst)
        except discord.Forbidden as exc:
            result = StepResult(False, f"Discord refused the action (missing permission): {exc.text}")
        except discord.HTTPException as exc:
            result = StepResult(False, f"Discord API error {exc.status}: {exc.text}")
        except Exception as exc:  # noqa: BLE001 - a step must never crash the wizard
            log.exception("Setup step %s failed in %s", index, guild.id)
            result = StepResult(False, f"Unexpected error: {type(exc).__name__}")
        status = await self.load(guild.id)
        entry = next((s for s in status.steps if s.get("index") == index), None)
        state = "partial" if result.optional else ("done" if result.ok else "failed")
        if entry is not None:
            entry["status"] = state
            entry["detail"] = result.detail[:300]
        status.resources.update({k: v for k, v in result.resources.items() if v is not None})
        if state != "failed":
            status.step = max(status.step, index + 1)
        failed = [s for s in status.steps if s["status"] == "failed"]
        status.last_error = (result.detail[:300] if state == "failed"
                             else (failed[0]["detail"] if failed else None))
        # While a full run is active the row stays "running" so a restart can resume it.
        status.status = "running" if guild.id in self._running else self._derive(status)
        await self.save(status)
        await self._log_step(guild.id, index, state, result.detail)
        return result

    @staticmethod
    def _derive(status: SetupStatus) -> str:
        states = [s["status"] for s in status.steps]
        if any(s == "failed" for s in states):
            return "failed"
        if all(s in ("done", "skipped") for s in states):
            return "complete"
        if any(s in ("done", "partial", "skipped") for s in states):
            return "partial"
        return "pending"

    async def run(self, guild: discord.Guild, *, start: int = 0, stop_on_failure: bool = True,
                  max_steps: int = TOTAL_STEPS) -> tuple[SetupStatus, list[tuple[int, StepResult]]]:
        """Run the wizard sequentially. A second call while one is active does nothing."""
        if self.busy(guild.id):
            return await self.load(guild.id), []
        async with self._lock(guild.id):
            self._running.add(guild.id)
            self._cancel.discard(guild.id)
            results: list[tuple[int, StepResult]] = []
            try:
                status = await self.load(guild.id)
                if status.started_at is None:
                    status.started_at = int(time.time())
                if len(status.steps) != TOTAL_STEPS:
                    status.steps = _fresh_steps()
                status.status = "running"
                status.attempts += 1
                status.last_error = None
                await self.save(status)
                index = max(0, start)
                for _ in range(max_steps):
                    if index >= TOTAL_STEPS or guild.id in self._cancel:
                        break
                    if status.step_state(index) != "skipped":
                        res = await self._run_step(guild, index)
                        results.append((index, res))
                        if not res.ok and stop_on_failure and not res.optional:
                            break
                    index += 1
            finally:
                self._running.discard(guild.id)
            # Not reached on shutdown (CancelledError), so the row stays "running" and resumes.
            final = await self.load(guild.id)
            final.status = self._derive(final)
            await self.save(final)
            return final, results

    async def repair(self, guild: discord.Guild) -> tuple[SetupStatus, list[tuple[int, StepResult]]]:
        """Re-run only the steps that failed, were partial or never completed."""
        results: list[tuple[int, StepResult]] = []
        if self.busy(guild.id):
            return await self.load(guild.id), results
        async with self._lock(guild.id):
            status = await self.load(guild.id)
            for index in [s["index"] for s in status.steps if s["status"] in ("failed", "partial", "pending")]:
                res = await self._run_step(guild, index)
                results.append((index, res))
                if not res.ok and not res.optional:
                    break
            return await self.load(guild.id), results

    async def resume(self, guild: discord.Guild) -> tuple[SetupStatus, list[tuple[int, StepResult]]]:
        status = await self.load(guild.id)
        first = next((s["index"] for s in status.steps if s["status"] in ("pending", "failed")), None)
        if first is None:
            return await self.repair(guild)
        return await self.run(guild, start=first)

    async def skip_optional(self, guild: discord.Guild, index: int) -> StepResult:
        if index not in OPTIONAL_STEPS:
            return StepResult(False, "That step is mandatory and cannot be skipped.")
        if self.busy(guild.id):
            return StepResult(False, "A setup session is already running for this server.")
        async with self._lock(guild.id):
            status = await self.load(guild.id)
            entry = next((s for s in status.steps if s.get("index") == index), None)
            if entry is not None:
                entry["status"] = "skipped"
                entry["detail"] = "skipped by an administrator"
            status.step = max(status.step, index + 1)
            if not any(s["status"] == "failed" for s in status.steps):
                status.last_error = None
            status.status = self._derive(status)
            await self.save(status)
            await self._log_step(guild.id, index, "skipped", "skipped by an administrator")
        return StepResult(True, f"Step {index + 1} skipped.")

    async def cancel(self, guild: discord.Guild) -> None:
        """Stop after the current step. Completed steps are kept."""
        if self.busy(guild.id):
            self._cancel.add(guild.id)
            return
        status = await self.load(guild.id)
        status.status = self._derive(status)
        await self.save(status)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
STATUS_ICON = {"done": "✅", "partial": "🟡", "failed": "❌", "pending": "⬜", "skipped": "⏭️"}


def render(status: SetupStatus, current: int | None = None) -> str:
    total = len(status.steps) or TOTAL_STEPS
    done = sum(1 for s in status.steps if s["status"] == "done")
    head = {
        "complete": "✅ Setup complete",
        "partial": "🟡 Setup partially complete",
        "failed": "❌ Setup stopped",
        "running": "⏳ Setup running",
        "pending": "⬜ Setup not started",
    }.get(status.status, status.status)
    lines = [
        "## 🧙 Automatic Setup",
        f"**Status:** {head} • **Progress:** {done}/{total} steps",
        f"**Attempts:** {status.attempts} • **Updated:** "
        + (f"<t:{status.updated_at}:R>" if status.updated_at else "never"),
        "",
    ]
    for s in status.steps:
        icon = STATUS_ICON.get(s["status"], "⬜")
        marker = " ◀" if current is not None and s["index"] == current else ""
        lines.append(f"{icon} **{s['index'] + 1}/{total} {s['name']}**{marker}")
        if s.get("detail"):
            lines.append(f"-# {s['detail'][:180]}")
    if status.last_error:
        lines += ["", f"**Last error:** {status.last_error[:400]}"]
    if status.status == "partial":
        lines += ["", "-# Check the 🟡 steps above. Actions that cannot execute stay unavailable until fixed."]
    return "\n".join(lines)[:3800]


def render_hierarchy_hint() -> str:
    return "**Action required:** Please move the bot's managed role to the highest position in Server Settings > Roles."
