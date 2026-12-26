"""Advanced AutoMod & server security cog (discord.py 2.6+, Components V2).

Load the package with:  await bot.load_extension("automod")
"""
from __future__ import annotations

import asyncio
import collections
import json
import logging
import re
import os
import time
from typing import Any

import discord
from discord.ext import commands, tasks

from .actions import apply_action, can_act_on
from .botsecurity import BotSecurity, scan_permissions
from .config import (
    ACTION_LABELS, MODULE_MAP, WHITELIST_IDS, ConfigStore, GuildState, module_severity,
)
from .database import Database
from .detectors import (
    INVITE_RE, Hit, MemberDetectors, MessageDetectors, StructuralDetectors, webhook_spoof_reason,
)
from .hierarchy import inspect as inspect_hierarchy
from .incidents import IncidentStore, render_incident
from .logging import LogEntry, LogManager, LogView, render
from .monitoring import Stats
from .notify import send_dm
from .quarantine import Quarantine
from .risk import AdaptiveRaid, Correlation, RiskEngine, combined_severity
from .setup_wizard import LOG_CHANNEL_NAME, TOTAL_STEPS, SetupWizard
from .ui import DashboardView, MonitorView, SecurityView

log = logging.getLogger("automod")
DB_PATH = os.path.join("data", "automod.db")
DANGEROUS_PERMS = {
    "administrator", "manage_guild", "manage_roles", "manage_channels", "ban_members", "kick_members",
    "manage_webhooks", "mention_everyone", "moderate_members", "manage_messages",
}
AA = discord.AuditLogAction
# Destructive modules: an untrusted bot is banned on its first action, with no threshold.
BOT_INSTANT_BAN = {
    "anti_channel_delete", "anti_channel_create", "anti_role_delete", "anti_role_create",
    "anti_webhook_create", "anti_webhook_update", "anti_server_settings", "anti_prune", "anti_perm_changes",
    "anti_mass_ban", "anti_mass_kick", "anti_mass_perm_change", "anti_emoji_delete", "anti_sticker_delete",
}
DANGER_ALERT_CHANNEL_ID = 1584855241634095174  # dangerous role grant alerts


class AutoMod(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = Database(DB_PATH)
        self.store = ConfigStore(self.db)
        self.stats = Stats(self.db)
        self.logs = LogManager(self.db)
        self.jail = Quarantine(self.store)
        self.quarantine = self.jail  # explicit alias for new code
        self.jail.on_change = self._on_quarantine_change
        self.jail.is_bot_owner = bot.is_owner
        self.store.on_enable = self._schedule_quarantine
        self.incidents = IncidentStore(self.db)
        self.risk = RiskEngine(self.db)
        self.adaptive = AdaptiveRaid()
        self.correlation = Correlation()
        self.bots = BotSecurity(self.db)
        self.struct = StructuralDetectors()
        self.setup = SetupWizard(self.store, self.db, self.jail, bot)
        self._tasks: set[asyncio.Task] = set()
        self._messages: collections.OrderedDict[int, tuple[int, str, list[str]]] = collections.OrderedDict()
        self.msg_det = MessageDetectors()
        self.mem_det = MemberDetectors()
        self._ready = False
        self._seen: collections.deque[int] = collections.deque(maxlen=4000)
        self._seen_set: set[int] = set()
        self._bot_deleted: collections.deque[int] = collections.deque(maxlen=2000)
        self._bot_deleted_set: set[int] = set()
        self._viol: dict[tuple[int, int], collections.deque] = {}
        self._last_action: dict[tuple[int, str, int], float] = {}
        self._sec: dict[tuple[int, str, int], collections.deque] = {}
        self._audit_cache: dict[tuple[int, int], tuple[float, list]] = {}
        self._audit_used: collections.deque[int] = collections.deque(maxlen=500)
        self._cmd_cd: dict[int, float] = {}
        self._last_cleanup = 0.0
        self._risk_alerted: dict[tuple[int, int], float] = {}
        self._last_expiry: dict[int, float] = {}
        self._setup_queue: asyncio.Queue[int] | None = None
        self._monitoring: set[int] = set()
        self._hier_alerted: dict[int, tuple] = {}
        self._report_at: dict[int, float] = {}

    # ------------------------------------------------------------ lifecycle
    async def cog_load(self) -> None:
        await self.db.connect()
        await self.store.load_all()
        self.logs.start()
        self.flush_loop.start()
        self.maintenance.start()
        self.security_loop.start()
        self._setup_queue = asyncio.Queue(maxsize=200)
        self._setup_worker_task = asyncio.create_task(self._setup_worker(), name="automod-setup")
        self._ready = True
        log.info("AutoMod loaded: %d guild configs", len(self.store.states))
        if self.bot.is_ready():
            await self.on_ready()

    def _schedule_quarantine(self, st: GuildState) -> None:
        guild = self.bot.get_guild(st.guild_id)
        if guild is None:
            return
        task = asyncio.create_task(self.jail.ensure(guild, st))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    #: Backwards-compatible name used by older code paths.
    _schedule_jail = _schedule_quarantine

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        for st in list(self.store.states.values()):
            guild = self.bot.get_guild(st.guild_id)
            if guild is None:
                continue
            await self.start_monitoring(guild, st)  # reloads risk scores after a restart
            self.check_hierarchy(guild, st)
        await self._resume_setups()

    async def _resume_setups(self) -> None:
        """Resume interrupted setups and catch guilds that added the bot while it was offline."""
        pending = set(await self.setup.interrupted())
        now = discord.utils.utcnow()
        for guild in self.bot.guilds:
            joined = getattr(guild.me, "joined_at", None)
            if (self.store.peek(guild.id) is None and joined is not None
                    and (now - joined).total_seconds() < 86400):
                st = await self.store.get(guild.id)
                if st.x("setup_auto"):
                    pending.add(guild.id)
        for guild_id in pending:
            if self._setup_queue is not None and not self._setup_queue.full():
                self._setup_queue.put_nowait(guild_id)

    def check_hierarchy(self, guild: discord.Guild, st: GuildState) -> None:
        """Warn once each time the set of roles above the bot changes."""
        if guild.me is None:
            return
        rep = inspect_hierarchy(guild, st.quarantine_role_id)
        above = tuple(r.id for r in rep.above)
        if self._hier_alerted.get(guild.id, ()) == above:
            return
        self._hier_alerted[guild.id] = above
        if above:
            self.emit(guild, st, LogEntry(
                "security", "Bot role hierarchy needs attention", reason=rep.instruction,
                extra=[("Roles above the bot", ", ".join(r.name for r in rep.above[:8]))]))

    async def start_monitoring(self, guild: discord.Guild, st: GuildState) -> list[str]:
        """Start per-guild background work exactly once (no duplicate tasks)."""
        if guild.id in self._monitoring:
            return []
        self._monitoring.add(guild.id)
        await self.risk.load_guild(guild.id)
        if st.is_active():
            self._schedule_quarantine(st)
        return ["risk engine", "quarantine watchdog"]

    # ------------------------------------------------------ message memory
    def _remember(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        self._messages[message.id] = (message.author.id, message.content, self._files(message))
        self._messages.move_to_end(message.id)
        while len(self._messages) > 20000:
            self._messages.popitem(last=False)

    @staticmethod
    def _files(message: discord.Message) -> list[str]:
        return [f"{a.filename}: {a.url}" for a in message.attachments] + [f"sticker: {s.name}" for s in message.stickers]

    def _recall(self, message_id: int, cached: discord.Message | None = None):
        data = self._messages.get(message_id)
        if data is None and cached is not None and not cached.author.bot:
            data = (cached.author.id, cached.content, self._files(cached))
        return data

    def _log_deleted(self, guild: discord.Guild, st: GuildState, title: str, message_id: int, channel_id: int,
                     data) -> None:
        if data is None:
            author, blocks = None, [("Deleted content", "Not available (sent before the bot started or too old)")]
        else:
            author, content, files = data
            blocks = [("Deleted content", content)] + ([("Attachments", "\n".join(files))] if files else [])
        self.emit(guild, st, LogEntry("message", title, target=author, channel_id=channel_id,
                                      message_id=message_id, blocks=blocks))

    async def cog_unload(self) -> None:
        self._ready = False
        self.flush_loop.cancel()
        self.maintenance.cancel()
        self.security_loop.cancel()
        worker = getattr(self, "_setup_worker_task", None)
        if worker is not None:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        await self.logs.stop()
        try:
            await self.stats.flush()
        finally:
            await self.db.close()

    @tasks.loop(seconds=15)
    async def flush_loop(self) -> None:
        try:
            await self.stats.flush()
        except Exception:  # noqa: BLE001
            log.exception("stats flush failed")

    @tasks.loop(minutes=5)
    async def maintenance(self) -> None:
        try:
            self.msg_det.prune()
            self.mem_det.prune()
            self.struct.prune()
            self.logs.prune()
            self.bots.prune()
            self.correlation.prune()
            self.adaptive.prune()
            now = time.time()
            for k in [k for k, v in self._last_action.items() if now - v > 3600]:
                del self._last_action[k]
            for k in [k for k, dq in self._viol.items() if not dq]:
                del self._viol[k]
            for k in [k for k, dq in self._sec.items() if not dq or now - dq[-1] > 3600]:
                del self._sec[k]
            mono = time.monotonic()
            for k in [k for k, (t, _) in self._audit_cache.items() if mono - t > 60]:
                del self._audit_cache[k]
            if now - self._last_cleanup > 86400:
                self._last_cleanup = now
                cutoff = int(now) - 90 * 86400
                await self.db.execute("DELETE FROM moderation_logs WHERE ts < ?", (cutoff,))
                await self.db.execute("DELETE FROM violation_history WHERE ts < ?", (cutoff,))
                await self.stats.cleanup(90)
                for st in list(self.store.states.values()):
                    await self.risk.prune(st.guild_id, 60)
                    keep = int(st.x("incident_retention_days") or 180)
                    await self.incidents.prune(st.guild_id, keep)
                    for table in ("scan_results", "security_snapshots", "bot_activity"):
                        await self.db.execute(f"DELETE FROM {table} WHERE guild_id=? AND ts<?",
                                              (st.guild_id, int(now) - keep * 86400))
                    await self._snapshot(st)
        except Exception:  # noqa: BLE001
            log.exception("maintenance failed")

    async def _snapshot(self, st: GuildState) -> None:
        """Daily record of the security-relevant shape of a server."""
        guild = self.bot.get_guild(st.guild_id)
        if guild is None:
            return
        data = {"members": guild.member_count, "roles": len(guild.roles), "channels": len(guild.channels),
                "admin_roles": sum(1 for r in guild.roles if r.permissions.administrator),
                "bots": sum(1 for m in guild.members if m.bot), "detectors": st.enabled_count()}
        await self.db.execute("INSERT INTO security_snapshots (guild_id, ts, kind, data) VALUES (?,?,?,?)",
                              (guild.id, int(time.time()), "daily", json.dumps(data)))

    async def save_scan(self, guild_id: int, report) -> None:
        await self.db.execute(
            "INSERT INTO scan_results (guild_id, kind, ts, score, findings, summary) VALUES (?,?,?,?,?,?)",
            (guild_id, report.kind, report.ts, report.score, len(report.findings),
             "; ".join(f.title for f in report.findings[:10])[:900]))

    @tasks.loop(minutes=2)
    async def security_loop(self) -> None:
        """Quarantine expiry + tamper repair for every guild we are in."""
        if not self._ready:
            return
        for guild in list(self.bot.guilds):
            st = self.store.peek(guild.id)
            if st is None:
                continue
            try:
                if st.x("quarantine_enabled"):
                    last = self._last_expiry.get(guild.id, 0)
                    if time.time() - last > 55:
                        self._last_expiry[guild.id] = time.time()
                        released = await self.jail.expire_due(guild, st)
                        if released:
                            log.info("Released %d expired quarantine(s) in %s", released, guild.id)
                    if st.x("quarantine_recovery") and await self.jail.active_count(guild.id):
                        notes = await self.jail.repair(guild, st)
                        for note in notes:
                            self.emit(guild, st, LogEntry("security", "Quarantine recovered", extra=[
                                ("Detail", note)], reason="Automatic quarantine recovery"))
            except Exception:  # noqa: BLE001
                log.exception("security loop failed for guild %s", guild.id)

    # ------------------------------------------------------------ setup queue
    async def _setup_worker(self) -> None:
        while True:
            guild_id = await self._setup_queue.get()
            try:
                guild = self.bot.get_guild(guild_id)
                if guild is None:
                    continue
                await asyncio.sleep(3)  # let Discord settle after the join
                status, results = await self.setup.resume(guild)
                st = self.store.peek(guild_id)
                if st is not None:
                    ok = status.status == "complete"
                    self.emit(guild, st, LogEntry(
                        "security", "Automatic setup " + ("completed" if ok else "partially completed"),
                        extra=[("Progress", f"{sum(1 for s in status.steps if s['status'] == 'done')}/{TOTAL_STEPS}"),
                               ("Status", status.status)] +
                              ([("Error", status.last_error[:200])] if status.last_error else []),
                        reason="Run the Automatic Setup page to review or repair"))
            except Exception:  # noqa: BLE001
                log.exception("automatic setup failed for guild %s", guild_id)
            finally:
                self._setup_queue.task_done()

    # ------------------------------------------------------------- helpers
    def _once(self, message_id: int) -> bool:
        """True the first time a message id is seen (protects against double processing)."""
        if message_id in self._seen_set:
            return False
        if len(self._seen) == self._seen.maxlen:
            self._seen_set.discard(self._seen[0])
        self._seen.append(message_id)
        self._seen_set.add(message_id)
        return True

    def _mark_deleted(self, *ids: int) -> None:
        for i in ids:
            if len(self._bot_deleted) == self._bot_deleted.maxlen:
                self._bot_deleted_set.discard(self._bot_deleted[0])
            self._bot_deleted.append(i)
            self._bot_deleted_set.add(i)

    def emit(self, guild: discord.Guild, st: GuildState, entry: LogEntry) -> None:
        if not self.logs.submit(guild, st, entry):
            self.stats.incr(guild.id, "logs_suppressed")

    def watch(self, guild: discord.Guild | None, category: str) -> GuildState | None:
        """Returns the guild state only if configured AND this monitoring category is enabled."""
        if not self._ready or guild is None:
            return None
        st = self.store.peek(guild.id)
        return st if st is not None and st.log_on(category) else None

    async def dashboard_data(self, guild: discord.Guild) -> dict[str, int]:
        await self.stats.flush()
        t = await self.stats.day(guild.id)
        row = await self.db.fetchone(
            "SELECT COUNT(DISTINCT target_id) AS n FROM moderation_logs WHERE guild_id=? AND action='warn'", (guild.id,))
        counts = await self.incidents.counts(guild.id)
        return {"violations": t.get("violations", 0), "actions": t.get("mod_actions", 0),
                "warned": row["n"] if row else 0, "incidents": counts.get("total", 0),
                "critical": counts.get("critical", 0), "security": t.get("security_events", 0)}

    # --------------------------------------------------- incident + risk glue
    async def raise_incident(
        self,
        guild: discord.Guild,
        st: GuildState,
        *,
        title: str,
        category: str,
        detector: str | None = None,
        severity: str | None = None,
        actor: discord.abc.Snowflake | None = None,
        target: discord.abc.Snowflake | None = None,
        channel_id: int | None = None,
        action: str | None = None,
        result: str | None = None,
        source: str | None = None,
        details: dict[str, Any] | None = None,
        bump_risk: bool = True,
        weight: int = 1,
    ) -> int | None:
        """Record an incident, apply the risk delta and detect cross-event correlation."""
        sev = severity or module_severity(detector)
        actor_id = actor.id if actor is not None else None
        risk_score = 0
        if actor_id and st.x("risk_enabled") and bump_risk:
            risk_score = await self.risk.add(guild.id, actor_id, self.risk.weight_for(st, detector, weight),
                                             f"{title}", per_hour=st.xint("risk_decay_per_hour"))
            await self._check_risk_threshold(guild, st, actor_id, risk_score)
        incident_id = await self.incidents.create(
            guild.id, title=title, category=category, detector=detector, severity=sev, risk_score=risk_score,
            actor_id=actor_id, target_id=target.id if target is not None else None, channel_id=channel_id,
            action=action, result=result, source=source, details=details)
        if incident_id and sev == "critical" and st.x("auto_reports"):
            await self._auto_report(guild, st, incident_id)
        if actor_id and st.x("cross_correlation"):
            signals = self.correlation.record(guild.id, actor_id, detector or category, title, sev)
            distinct = {s.detector for s in signals}
            if len(distinct) >= 3:
                combined = combined_severity(signals)
                self.correlation.clear(guild.id, actor_id)
                await self.incidents.create(
                    guild.id, title=f"Correlated activity: {len(distinct)} detectors fired",
                    category="correlation", detector=None, severity=combined,
                    risk_score=self.risk.score_of(guild.id, actor_id),
                    actor_id=actor_id, target_id=target.id if target is not None else None,
                    source="cross-event correlation",
                    details={"detectors": ", ".join(sorted(distinct)),
                             "window": f"{int(Correlation.WINDOW)}s"})
                self.emit(guild, st, LogEntry(
                    "security", "Correlated suspicious activity", executor=actor_id,
                    reason="Multiple independent detectors fired for the same actor",
                    action="log", extra=[("Detectors", ", ".join(sorted(distinct))),
                                         ("Risk score", str(self.risk.score_of(guild.id, actor_id)))]))
        return incident_id

    async def _auto_report(self, guild: discord.Guild, st: GuildState, incident_id: int) -> None:
        now = time.monotonic()
        if now - self._report_at.get(guild.id, -300.0) < 60:  # do not flood during an attack
            return
        self._report_at[guild.id] = now
        record = await self.incidents.get(guild.id, incident_id)
        if record is not None:
            body = render_incident(record).split("\n", 1)[-1]
            self.emit(guild, st, LogEntry("security", f"Automatic incident report #{record.id}",
                                          extra=[("Report", "\n" + body)]))

    async def _check_risk_threshold(self, guild: discord.Guild, st: GuildState, user_id: int, score: int) -> None:
        threshold = int(st.x("risk_alert_threshold") or 60)
        if score < threshold:
            return
        key = (guild.id, user_id)
        now = time.monotonic()
        if now - self._risk_alerted.get(key, 0) < 900:  # one alert per 15 min per member
            return
        self._risk_alerted[key] = now
        self.emit(guild, st, LogEntry(
            "security", "Risk threshold reached", executor=user_id, action="notify",
            reason=f"Behavioural risk score {score}/100 (threshold {threshold})",
            extra=[("Recent reasons", "; ".join(r.split("|", 2)[-1] for r in self.risk.reasons_of(guild.id, user_id)[-3:])[:300])],
            ping_roles=list(st.trusted_roles)[:5]))

    @staticmethod
    def is_channel_exempt(st: GuildState, channel: Any) -> bool:
        ids = {getattr(channel, "id", None), getattr(channel, "category_id", None), getattr(channel, "parent_id", None)}
        parent = getattr(channel, "parent", None)
        if parent is not None:
            ids.add(getattr(parent, "category_id", None))
        return bool(ids & (st.exempt_channels | st.whitelist | WHITELIST_IDS))

    def is_exempt(self, st: GuildState, member: discord.Member, channel: Any = None) -> bool:
        if member.id == member.guild.owner_id or member.id in st.trusted_users or member.id in st.exempt_members:
            return True
        if st.exempt_admins:
            p = member.guild_permissions
            if p.administrator or p.manage_guild:
                return True
        role_ids = {r.id for r in member.roles}
        if ({member.id} | role_ids) & (st.whitelist | WHITELIST_IDS):
            return True
        if role_ids & st.trusted_roles or role_ids & st.exempt_roles:
            return True
        return channel is not None and self.is_channel_exempt(st, channel)

    def is_trusted_actor(self, st: GuildState, guild: discord.Guild, actor: discord.abc.Snowflake) -> bool:
        if actor.id in (guild.owner_id, self.bot.user.id) or actor.id in st.trusted_users:
            return True
        if BotSecurity.is_trusted(st, guild, actor.id):
            return True
        member = guild.get_member(actor.id)
        role_ids = {r.id for r in member.roles} if member else set()
        allowed = st.whitelist | WHITELIST_IDS
        return actor.id in allowed or bool(role_ids & (st.trusted_roles | allowed))

    # ------------------------------------------------------------- commands
    async def _gate(self, ctx: commands.Context) -> bool:
        perms = ctx.author.guild_permissions
        if not (perms.administrator or perms.manage_guild):
            await ctx.reply("❌ You need **Administrator** or **Manage Server**.", mention_author=False, ephemeral=True)
            return False
        now = time.monotonic()
        if now - self._cmd_cd.get(ctx.author.id, 0) < 3:
            if ctx.interaction:
                await ctx.reply("⏳ Slow down, try again in a few seconds.", ephemeral=True)
            return False
        self._cmd_cd[ctx.author.id] = now
        if not self._ready:
            await ctx.reply("⏳ AutoMod is starting, try again shortly.", mention_author=False, ephemeral=True)
            return False
        return True

    async def _open(self, ctx: commands.Context, view) -> None:
        if ctx.interaction and not ctx.interaction.response.is_done():
            await ctx.defer()
        await view.load()
        view.build()
        view.message = await ctx.send(view=view)

    @commands.hybrid_command(name="automod", description="Open the AutoMod dashboard")
    @commands.guild_only()
    async def automod_command(self, ctx: commands.Context) -> None:
        """Open the AutoMod dashboard (Components V2)."""
        if not await self._gate(ctx):
            return
        await self.store.get(ctx.guild.id)
        await self._open(ctx, DashboardView(self, ctx.author.id, ctx.guild, ctx.clean_prefix))

    @commands.hybrid_command(name="monitor", description="Open the server monitoring dashboard")
    @commands.guild_only()
    async def monitor_command(self, ctx: commands.Context) -> None:
        """Open the server monitoring dashboard."""
        if not await self._gate(ctx):
            return
        await self.store.get(ctx.guild.id)
        await self._open(ctx, MonitorView(self, ctx.author.id, ctx.guild, ctx.clean_prefix, page="overview"))

    async def _clear_violations(self, st: GuildState, user_id: int) -> None:
        await self.db.flush()
        await self.db.execute("DELETE FROM violation_history WHERE guild_id=? AND user_id=?", (st.guild_id, user_id))
        self._viol.pop((st.guild_id, user_id), None)

    # ------------------------------------------------------------ quarantine
    async def _mod_gate(self, ctx: commands.Context, *, quiet: bool = False) -> bool:
        """Moderator gate for quarantine commands (Manage Roles or Administrator)."""
        perms = getattr(ctx.author, "guild_permissions", None)
        if ctx.guild is None or perms is None:
            if not quiet:
                await ctx.reply("❌ This command only works in a server.", mention_author=False)
            return False
        if not (perms.administrator or perms.manage_roles or perms.moderate_members):
            if not quiet:
                await ctx.reply("❌ You need **Manage Roles**, **Moderate Members** or **Administrator**.",
                                mention_author=False)
            return False
        if not self._ready:
            if not quiet:
                await ctx.reply("⏳ AutoMod is starting, try again shortly.", mention_author=False)
            return False
        return True

    async def _owner_gate(self, ctx: commands.Context, what: str) -> bool:
        """Quarantine access only; server permissions are deliberately not required."""
        if ctx.guild is None or not await self.jail.can_manage(ctx.guild, ctx.author):
            await ctx.reply(f"❌ You need quarantine access to {what}. Ask the server owner.", mention_author=False)
            return False
        if not self._ready:
            await ctx.reply("⏳ AutoMod is starting, try again shortly.", mention_author=False)
            return False
        return True

    async def _quarantine_apply(self, ctx: commands.Context, member: discord.Member, reason: str) -> None:
        if not await self._owner_gate(ctx, "quarantine members"):
            return
        st = await self.store.get(ctx.guild.id)
        if not st.x("quarantine_enabled"):
            await ctx.reply("❌ Quarantine is disabled in this server (Settings → Quarantine).", mention_author=False)
            return
        if member.id == ctx.author.id:
            await ctx.reply("❌ You cannot quarantine yourself.", mention_author=False)
            return
        ok, note = await self.jail.apply(member, st, reason=reason, moderator=ctx.author, source="command")
        if not ok:
            await ctx.reply(f"❌ {note}", mention_author=False, allowed_mentions=discord.AllowedMentions.none())
            return
        await ctx.reply(f"🔒 Quarantined {member.mention} — {note}\n**Reason:** {reason[:300]}",
                        allowed_mentions=discord.AllowedMentions.none())

    async def _quarantine_release(self, ctx: commands.Context, member: discord.Member | discord.User,
                                  reason: str) -> None:
        if not await self._owner_gate(ctx, "release a quarantine"):
            return
        st = await self.store.get(ctx.guild.id)
        ok, note = await self.jail.remove(member, st, guild=ctx.guild, reason=reason,
                                          moderator=ctx.author, source="command")
        if not ok:
            await ctx.reply(f"❌ {note}", mention_author=False, allowed_mentions=discord.AllowedMentions.none())
            return
        await ctx.reply(f"🔓 Released {member.mention} — {note}\n**Reason:** {reason[:300]}",
                        allowed_mentions=discord.AllowedMentions.none())

    async def _on_quarantine_change(self, event: str, guild: discord.Guild, st: GuildState,
                                    user: discord.abc.Snowflake, moderator: discord.abc.User | None,
                                    reason: str, note: str) -> None:
        if event == "released":
            await self._clear_violations(st, user.id)
        self.emit(guild, st, LogEntry(
            "security", "Quarantined" if event == "applied" else "Released from quarantine",
            executor=moderator.id if moderator else None, target=user.id,
            action="quarantine" if event == "applied" else "release", reason=reason,
            extra=[("Detail", note)], route_channel_id=st.x("quarantine_log_channel")))

    @commands.hybrid_group(name="quarantine", aliases=["q"], fallback="overview",
                           description="Quarantine management (add, remove, list, info)")
    @commands.guild_only()
    async def quarantine_group(self, ctx: commands.Context) -> None:
        """Show the list of quarantined members."""
        await self._quarantine_list(ctx, 0)

    @quarantine_group.command(name="add",
                              description="Quarantine a member (removes their roles, saves them)")
    @commands.guild_only()
    async def quarantine_add(self, ctx: commands.Context, member: discord.Member, *,
                             reason: str = "No reason provided") -> None:
        await self._quarantine_apply(ctx, member, reason)

    @quarantine_group.command(name="remove", aliases=["release", "unjail", "uq", "unquarantine"],
                              description="Release a member from quarantine and restore eligible roles")
    @commands.guild_only()
    async def quarantine_remove(self, ctx: commands.Context, member: discord.Member | discord.User, *,
                                reason: str = "No reason provided") -> None:
        await self._quarantine_release(ctx, member, reason)

    @quarantine_group.command(name="list",
                              description="List quarantined members")
    @commands.guild_only()
    async def quarantine_list(self, ctx: commands.Context, page: int = 1,
                              moderator: discord.Member | None = None) -> None:
        await self._quarantine_list(ctx, max(0, page - 1), moderator)

    async def _quarantine_list(self, ctx: commands.Context, page: int,
                               moderator: discord.Member | None = None) -> None:
        # Viewing the list is the one thing moderators may do.
        if not (ctx.guild and await self.jail.can_manage(ctx.guild, ctx.author)) \
                and not await self._mod_gate(ctx, quiet=True):
            return
        st = await self.store.get(ctx.guild.id)
        entries = await self.jail.list_active(ctx.guild.id)
        if moderator is not None:
            entries = [e for e in entries if e.moderator_id == moderator.id]
        per_page = 8
        pages = max(1, -(-len(entries) // per_page))
        page = min(page, pages - 1)
        chunk = entries[page * per_page:(page + 1) * per_page]
        role = self.jail.find_role(ctx.guild, st)
        lines = [f"**🔒 Quarantined members** — {len(entries)} active • page {page + 1}/{pages}",
                 f"Role: {role.mention if role else '*not created*'}"]
        for e in chunk:
            expires = f"<t:{e.expires_at}:R>" if e.expires_at else "never"
            lines.append(f"• <@{e.user_id}> `{e.user_id}` — by "
                         f"{f'<@{e.moderator_id}>' if e.moderator_id else 'system'} "
                         f"<t:{e.created_at}:R> • expires {expires}\n-# {(e.reason or 'no reason')[:100]}")
        if not chunk:
            lines.append("*Nobody is quarantined.*")
        await ctx.reply("\n".join(lines)[:1900], mention_author=False,
                        allowed_mentions=discord.AllowedMentions.none())

    @quarantine_group.command(name="grant", description="Give a member quarantine access (server owner)")
    @commands.guild_only()
    async def quarantine_grant(self, ctx: commands.Context, member: discord.Member) -> None:
        await self._set_quarantine_access(ctx, member, True)

    @quarantine_group.command(name="revoke", description="Remove a member's quarantine access (server owner)")
    @commands.guild_only()
    async def quarantine_revoke(self, ctx: commands.Context, member: discord.Member | discord.User) -> None:
        await self._set_quarantine_access(ctx, member, False)

    @quarantine_group.command(name="access", description="List who has been given quarantine access")
    @commands.guild_only()
    async def quarantine_access(self, ctx: commands.Context) -> None:
        if not await self._owner_gate(ctx, "view the access list"):
            return
        ids = await self.jail.granted_ids(ctx.guild.id)
        text = "\n".join(f"• <@{i}> (`{i}`)" for i in ids) or "*Only the server owner.*"
        await ctx.reply(f"**Quarantine access**\n{text}"[:1900], mention_author=False,
                        allowed_mentions=discord.AllowedMentions.none())

    async def _set_quarantine_access(self, ctx: commands.Context, member: discord.Member | discord.User,
                                     allowed: bool) -> None:
        if ctx.guild is None or ctx.author.id != ctx.guild.owner_id:
            await ctx.reply("❌ Only the server owner can change quarantine access.", mention_author=False)
            return
        if not self._ready:
            await ctx.reply("⏳ AutoMod is starting, try again shortly.", mention_author=False)
            return
        if member.id == ctx.guild.owner_id or member.bot:
            await ctx.reply("❌ Choose a person other than the server owner.", mention_author=False)
            return
        if not await self.jail.set_access(ctx.guild.id, member.id, allowed):
            note = "already has" if allowed else "does not have"
            await ctx.reply(f"ℹ️ {member.mention} {note} quarantine access.", mention_author=False,
                            allowed_mentions=discord.AllowedMentions.none())
            return
        st = await self.store.get(ctx.guild.id)
        self.emit(ctx.guild, st, LogEntry(
            "security", "Quarantine access granted" if allowed else "Quarantine access removed",
            executor=ctx.author.id, target=member.id, route_channel_id=st.x("quarantine_log_channel")))
        await ctx.reply(f"✅ Quarantine access {'granted to' if allowed else 'removed from'} {member.mention}.",
                        mention_author=False, allowed_mentions=discord.AllowedMentions.none())

    @quarantine_group.command(name="info",
                              description="Show the quarantine record and history of a member")
    @commands.guild_only()
    async def quarantine_info(self, ctx: commands.Context, member: discord.Member | discord.User) -> None:
        await self._render_quarantine_info(ctx, member)

    async def _render_quarantine_info(self, ctx: commands.Context, member: discord.Member | discord.User) -> None:
        if not await self._owner_gate(ctx, "view quarantine records"):
            return
        st = await self.store.get(ctx.guild.id)
        record = await self.jail.record_of(ctx.guild.id, member.id)
        history = await self.jail.history_of(ctx.guild.id, member.id)
        if record is None and not history:
            await ctx.reply(f"ℹ️ {member.mention} has no quarantine history.", mention_author=False,
                            allowed_mentions=discord.AllowedMentions.none())
            return
        lines = [f"**Quarantine info — {member}** (`{member.id}`)"]
        if record:
            roles = [ctx.guild.get_role(r) for r in record.previous_roles]
            lines += [
                f"**Status:** {record.status}",
                f"**Moderator:** {f'<@{record.moderator_id}>' if record.moderator_id else 'unknown'}",
                f"**Reason:** {record.reason or '—'}",
                f"**Since:** <t:{record.created_at}:f> • **Expires:** "
                + (f"<t:{record.expires_at}:f>" if record.expires_at else "never"),
                f"**Saved roles ({len(record.previous_roles)}):** "
                + (", ".join(r.name for r in roles if r) or "none")
                + (f" • {sum(1 for r in roles if r is None)} deleted" if any(r is None for r in roles) else ""),
            ]
        else:
            lines.append(f"**Status:** not quarantined (last event <t:{history[0]['ts']}:R>)")
        if history:
            lines.append("**History:**")
            for h in history[:6]:
                lines.append(f"• <t:{h['ts']}:R> {h['event']}"
                             + (f" by <@{h['actor_id']}>" if h["actor_id"] else "")
                             + (f" — {h['detail'][:80]}" if h["detail"] else ""))
        await ctx.reply("\n".join(lines)[:1900], mention_author=False,
                        allowed_mentions=discord.AllowedMentions.none())

    @commands.hybrid_command(name="unjail", description="Release a member from quarantine")
    @commands.guild_only()
    async def unjail_command(self, ctx: commands.Context, member: discord.Member | discord.User, *,
                             reason: str = "No reason provided") -> None:
        """Backward-compatible alias that routes to the same implementation."""
        await self._quarantine_release(ctx, member, reason)

    # Top-level aliases (quarantine-add / q add style) route to the SAME handlers.
    @commands.hybrid_command(name="qadd", aliases=["quarantine-add", "jail", "ja"],
                             description="Quarantine a member (alias of quarantine add)")
    @commands.guild_only()
    async def qadd_command(self, ctx: commands.Context, member: discord.Member, *,
                           reason: str = "No reason provided") -> None:
        await self._quarantine_apply(ctx, member, reason)

    @commands.hybrid_command(name="qremove", aliases=["quarantine-remove", "release", "uq", "unquarantine"],
                             description="Release a member from quarantine (alias of quarantine remove)")
    @commands.guild_only()
    async def qremove_command(self, ctx: commands.Context, member: discord.Member | discord.User, *,
                              reason: str = "No reason provided") -> None:
        await self._quarantine_release(ctx, member, reason)

    @commands.hybrid_command(name="qlist", aliases=["quarantine-list", "jailed", "quarantined"],
                             description="List quarantined members (alias of quarantine list)")
    @commands.guild_only()
    async def qlist_command(self, ctx: commands.Context, page: int = 1,
                            moderator: discord.Member | None = None) -> None:
        await self._quarantine_list(ctx, max(0, page - 1), moderator)

    @commands.hybrid_command(name="qinfo", aliases=["quarantine-info"],
                             description="Show a quarantine record (alias of quarantine info)")
    @commands.guild_only()
    async def qinfo_command(self, ctx: commands.Context, member: discord.Member | discord.User) -> None:
        await self._quarantine_info_body(ctx, member)

    async def _quarantine_info_body(self, ctx: commands.Context, member: discord.Member | discord.User) -> None:
        await self._render_quarantine_info(ctx, member)

    # --------------------------------------------------------------- setup
    @commands.hybrid_command(name="setup", description="Run the automatic security setup wizard")
    @commands.guild_only()
    async def setup_command(self, ctx: commands.Context) -> None:
        if not await self._gate(ctx):
            return
        await self.store.get(ctx.guild.id)
        view = SecurityView(self, ctx.author.id, ctx.guild, ctx.clean_prefix, page="setup")
        await self._open(ctx, view)

    # ------------------------------------------------------------- whitelist
    @commands.hybrid_group(name="whitelist", fallback="list", description="Show the AutoMod whitelist")
    @commands.guild_only()
    async def whitelist_group(self, ctx: commands.Context) -> None:
        if not await self._gate(ctx):
            return
        st = await self.store.get(ctx.guild.id)
        g = ctx.guild
        groups: dict[str, list[str]] = {"Channels": [], "Roles": [], "Members": [], "Webhooks / other IDs": []}
        for i in sorted(st.whitelist | WHITELIST_IDS):
            tag = " (built-in)" if i in WHITELIST_IDS else ""
            if g.get_channel_or_thread(i):
                groups["Channels"].append(f"<#{i}> `{i}`{tag}")
            elif g.get_role(i):
                groups["Roles"].append(f"<@&{i}> `{i}`{tag}")
            elif g.get_member(i):
                groups["Members"].append(f"<@{i}> `{i}`{tag}")
            else:
                groups["Webhooks / other IDs"].append(f"`{i}`{tag}")
        for name, key in (("Domains", "anti_link"), ("Invite codes", "anti_invite")):
            groups[name] = [f"`{v}`" for v in st.settings(key)["whitelist"]]
        text = "\n".join(f"**{name}:**\n" + "\n".join(rows) for name, rows in groups.items() if rows)
        await ctx.send(text[:2000], allowed_mentions=discord.AllowedMentions.none())

    @whitelist_group.command(name="add", description="Whitelist channels, roles, members, webhooks, links or invites")
    async def whitelist_add(self, ctx: commands.Context, *, targets: str) -> None:
        await self._edit_whitelist(ctx, targets, add=True)

    @whitelist_group.command(name="remove", description="Remove entries from the whitelist (many at once)")
    async def whitelist_remove(self, ctx: commands.Context, *, targets: str) -> None:
        await self._edit_whitelist(ctx, targets, add=False)

    async def _edit_whitelist(self, ctx: commands.Context, targets: str, *, add: bool) -> None:
        if ctx.guild is None or not await self._gate(ctx):
            return
        items: dict[tuple[str, int | str], None] = {}  # ordered, no duplicates
        bad = 0
        for part in targets.replace(",", " ").split():
            item = self._parse_target(part)
            if item:
                items[item] = None
            else:
                bad += 1
        if not items:
            await ctx.send("❌ Give channels, roles, members, IDs, webhook URLs, domains or invite links.")
            return
        st = await self.store.get(ctx.guild.id)
        done, skipped = [], []
        for kind, value in items:
            label = f"`{value}`"
            if kind == "id":
                if (value in st.whitelist) == add or (not add and value in WHITELIST_IDS):
                    skipped.append(label)
                    continue
                await self.store.toggle_id(st, "whitelist", value)
            else:
                key = "anti_link" if kind == "domain" else "anti_invite"
                current = list(st.settings(key)["whitelist"])
                exists = value.lower() in (v.lower() for v in current)
                if exists == add:
                    skipped.append(label)
                    continue
                new = [*current, value] if add else [v for v in current if v.lower() != value.lower()]
                await self.store.update_settings(st, key, {"whitelist": new})
            done.append(label)
        lines = []
        if done:
            lines.append(f"✅ {'Added' if add else 'Removed'}: {', '.join(done)}")
        if skipped:
            lines.append(f"ℹ️ Skipped: {', '.join(skipped)}")
        if bad:
            lines.append(f"❌ Invalid entries: {bad}")
        await ctx.send("\n".join(lines)[:2000], allowed_mentions=discord.AllowedMentions.none())

    @staticmethod
    def _parse_target(part: str) -> tuple[str, int | str] | None:
        part = part.strip("`")
        if hook := re.search(r"/webhooks/(\d{15,20})", part):  # keep only the ID, never the token
            return "id", int(hook.group(1))
        if invite := INVITE_RE.search(part):
            return "invite", invite.group(1)
        raw = part.strip("<@!&#>")
        if raw.isdigit() and 15 <= len(raw) <= 20:
            return "id", int(raw)
        host = re.sub(r"^[a-z]+://", "", part.strip("<>").lower()).split("/")[0].split("?")[0]
        host = host.removeprefix("www.")
        if re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]+", host):
            return "domain", host
        return None

    # ============================================================ ENGINE ===
    async def record_violation(self, st: GuildState, user_id: int, module: str, reason: str) -> int:
        window = st.escalation["window_minutes"] * 60
        key = (st.guild_id, user_id)
        now = int(time.time())
        dq = self._viol.get(key)
        if dq is None:
            rows = await self.db.fetchall(
                "SELECT ts FROM violation_history WHERE guild_id=? AND user_id=? AND ts>=? ORDER BY ts",
                (st.guild_id, user_id, now - window))
            dq = self._viol[key] = collections.deque(r["ts"] for r in rows)
        dq.append(now)
        while dq and now - dq[0] > window:
            dq.popleft()
        self.db.queue("INSERT INTO violation_history (guild_id, user_id, module, ts, reason) VALUES (?,?,?,?,?)",
                      (st.guild_id, user_id, module, now, reason[:300]))
        return len(dq)

    async def violate(
        self, guild: discord.Guild, st: GuildState, key: str, target: discord.abc.Snowflake, *, reason: str,
        message: discord.Message | None = None, extra_ids: list[int] | None = None,
        fields: list[tuple[str, str]] | None = None, channel_id: int | None = None,
    ) -> None:
        """Single entry point for every punishment: cooldown, escalation, hierarchy, logging, stats."""
        try:
            if target.id in WHITELIST_IDS or target.id in st.whitelist:
                return
            mod = MODULE_MAP[key]
            s = st.settings(key)
            ignored = {str(i) for i in s.get("ignored_ids", [])}
            if ignored:
                ids = {target.id, *(r.id for r in getattr(target, "roles", []))}
                if message is not None:
                    ids.add(message.channel.id)
                if ignored & {str(i) for i in ids}:
                    return
            base = s["action"]
            deleted = False  # only Anti Link deletes messages
            if key == "anti_link" and message is not None:
                if time.time() - self._last_action.get((guild.id, key, target.id), 0) >= s["cooldown"]:
                    self._mark_deleted(message.id)  # the violation log already has the content
                try:
                    await message.delete()  # before the cooldown so every link is removed
                    deleted = True
                except discord.HTTPException:
                    log.warning("Could not delete link message %s (need Manage Messages)", message.id)
            now = time.time()
            ck = (guild.id, key, target.id)
            if now - self._last_action.get(ck, 0) < s["cooldown"]:
                return
            self._last_action[ck] = now
            count = await self.record_violation(st, target.id, key, reason)
            act, minutes = base, s["timeout_minutes"]
            if key == "anti_link":
                act = "warn"  # always warn, never the ladder
            elif key == "anti_perm_changes":
                act = "quarantine"  # immediately, whatever the saved action is
            elif base == "escalate":
                steps = st.escalation["steps"]
                step = steps[min(count, len(steps)) - 1]
                act, minutes = step["action"], step.get("minutes", minutes)
            rogue = await self._rogue_bot(st, guild, target) if mod.category == "security" else None
            if rogue is not None:
                target, act = guild.get_member(rogue.id) or rogue, "ban"
            channel = message.channel if message is not None else None
            dm = dict(rule=mod.name, reason=reason, minutes=minutes, count=count, deleted=deleted,
                      content=message.content if message is not None else None)
            dm_note = ""
            if act in ("kick", "ban") and can_act_on(guild, target)[0]:
                dm_note = await send_dm(target, guild, action=act, **dm)  # before they leave the server
            res = await apply_action(guild, target, act, reason=f"{mod.name}: {reason}", minutes=minutes,
                                     state=st, channel=channel, jail=self.jail)
            if not dm_note:
                done = res.action if res.action in ("warn", "timeout", "quarantine") else ("delete" if deleted else None)
                if done:
                    dm_note = await send_dm(target, guild, action=done, **dm)
            punished = res.action in ("warn", "timeout", "kick", "ban", "quarantine")
            if punished and deleted:
                action_text = f"{res.action} + delete"
            elif punished:
                action_text = res.action
            else:
                action_text = "delete" if deleted else "log"
            if act == "notify":
                action_text = "notify (review required)"
            extra = list(fields or [])
            extra.append(("Module", mod.name))
            if res.note:
                extra.append(("Note", res.note))
            if dm_note:
                extra.append(("DM", dm_note))
            security = mod.category == "security"
            entry = LogEntry(
                category="security" if security else "automod",
                title=f"{mod.name} • Review Required" if act == "notify" else f"{mod.name} triggered",
                executor=target.id if security else self.bot.user.id,
                target=None if security else target.id,
                channel_id=channel_id or (message.channel.id if message is not None else None),
                reason=reason, action=action_text,
                message_id=message.id if message is not None else None,
                violations=count, extra=extra,
                blocks=[("Message content", message.content)] if message is not None else [],
                ping_roles=list(st.trusted_roles)[:5] if act == "notify" else [],
            )
            self.emit(guild, st, entry)
            if rogue is not None:
                await self._send_danger_alert(guild, st, entry)
            self.stats.incr(guild.id, "violations")
            if mod.category == "message":
                self.stats.incr(guild.id, "violations_message")
            if security:
                self.stats.incr(guild.id, "security_events")
            if punished or deleted:
                self.stats.incr(guild.id, "mod_actions")
            if count == 1 or punished:
                # One incident per first hit (or whenever something actually happened),
                # so repeat spam does not flood the incident history.
                await self.raise_incident(
                    guild, st, title=f"{mod.name}: {reason}"[:200],
                    category=mod.category if mod.category in ("message", "member", "security") else "security",
                    detector=key, actor=target, target=target, channel_id=channel_id,
                    action=action_text, result=res.note or None,
                    source="automod detector" if security else "message/member detector",
                    details={"violations_in_window": count,
                             "message_id": message.id if message is not None else None,
                             "note": res.note or ""})
        except Exception:  # noqa: BLE001
            log.exception("violate() failed for %s in %s", key, guild.id)

    # ------------------------------------------------------------ audit log
    async def _recent_audit(self, guild: discord.Guild, action: AA, force: bool) -> list[discord.AuditLogEntry]:
        key = (guild.id, action.value)
        cached = self._audit_cache.get(key)
        if cached and not force and time.monotonic() - cached[0] < 1.5:
            return cached[1]
        entries = [e async for e in guild.audit_logs(limit=25, action=action)]
        self._audit_cache[key] = (time.monotonic(), entries)
        return entries

    async def find_audit(self, guild: discord.Guild, action: AA, target_id: int | None = None, *,
                         retries: int = 2, consume: bool = False) -> discord.AuditLogEntry | None:
        if not guild.me.guild_permissions.view_audit_log:
            return None
        for attempt in range(retries + 1):
            try:
                entries = await self._recent_audit(guild, action, force=attempt > 0)
            except (discord.Forbidden, discord.HTTPException):
                return None
            now = discord.utils.utcnow()
            for e in entries:
                if (now - e.created_at).total_seconds() > 20 or e.id in self._audit_used:
                    continue
                if target_id is not None and getattr(e.target, "id", None) != target_id:
                    continue
                if consume:
                    self._audit_used.append(e.id)
                return e
            if attempt < retries:
                await asyncio.sleep(1.2)
        return None

    @staticmethod
    def _entry_actor(guild: discord.Guild, entry: discord.AuditLogEntry | None) -> discord.abc.Snowflake | None:
        if entry is None:
            return None
        if entry.user is not None:
            return entry.user
        if entry.user_id:
            return guild.get_member(entry.user_id) or discord.Object(entry.user_id)
        return None

    async def _rogue_bot(self, st: GuildState, guild: discord.Guild,
                         actor: discord.abc.Snowflake | None) -> discord.abc.User | None:
        """The actor as a user object if it is an untrusted bot, else None."""
        if actor is None or self.is_trusted_actor(st, guild, actor):
            return None
        user = guild.get_member(actor.id) or actor
        if not hasattr(user, "bot"):  # bare id: ask Discord what it is
            try:
                user = await self.bot.fetch_user(actor.id)
            except discord.HTTPException:
                return None
        return user if user.bot else None

    async def security_event(self, guild: discord.Guild, key: str, action: AA, *, target_id: int | None, title: str,
                             fields: list[tuple[str, str]] | None = None, consume: bool = False, retries: int = 2,
                             entry: discord.AuditLogEntry | None = None, revert=None) -> None:
        st = self.store.peek(guild.id)
        if st is None or not st.on(key):
            return
        try:
            entry = entry or await self.find_audit(guild, action, target_id, retries=retries, consume=consume)
            actor = self._entry_actor(guild, entry)
            fields = fields or []
            self.stats.incr(guild.id, "security_events")
            if actor is None:
                self.emit(guild, st, LogEntry(
                    "security", f"{title} (executor unknown)", extra=fields,
                    reason="Audit log gave no reliable executor; no punishment applied"))
                await self.raise_incident(
                    guild, st, title=f"{title} (executor unknown)", category="security", detector=key,
                    actor=None, target=discord.Object(target_id) if target_id else None,
                    source="audit log", action="log",
                    details={k: v for k, v in (fields or [])[:6]}, bump_risk=False)
                return
            if self.is_trusted_actor(st, guild, actor):
                return
            if key.startswith("anti_webhook") and \
                    getattr(entry.target, "id", None) in st.whitelist | WHITELIST_IDS:
                return  # whitelisted webhook
            s = st.settings(key)
            if revert is not None and s.get("revert", True):
                fields = [*fields, ("Auto-delete", await revert(entry))]
            dq = self._sec.setdefault((guild.id, key, actor.id), collections.deque())
            now = time.time()
            dq.append(now)
            while dq and now - dq[0] > s["interval"]:
                dq.popleft()
            instant = key in BOT_INSTANT_BAN and await self._rogue_bot(st, guild, actor) is not None
            if len(dq) < s["threshold"] and not instant:
                self.emit(guild, st, LogEntry(
                    "security", title, executor=actor.id, extra=fields,
                    reason=f"{len(dq)}/{s['threshold']} within {s['interval']}s (warning, repeat will be punished)"))
                await self.raise_incident(
                    guild, st, title=f"{title} (below threshold)", category="security", detector=key,
                    actor=actor, target=discord.Object(target_id) if target_id else None,
                    source="audit log", action="log",
                    details={**{k: v for k, v in (fields or [])[:5]},
                             "progress": f"{len(dq)}/{s['threshold']} in {s['interval']}s"})
                return
            count = len(dq)
            dq.clear()
            target = guild.get_member(actor.id) or actor
            await self.violate(guild, st, key, target, reason=f"{title}: {count} action(s) in {s['interval']}s",
                               fields=fields)
        except Exception:  # noqa: BLE001
            log.exception("security_event %s failed", key)

    # ------------------------------------------------------- server logging
    async def _by(self, g: discord.Guild, actions, target_id: int | None = None) -> int | None:
        """Who did it? Looks the audit log up (cached); returns the executor id or None."""
        if isinstance(actions, AA):
            actions = (actions,)
        for action in actions:
            try:
                entry = await self.find_audit(g, action, target_id, retries=1)
            except Exception:  # noqa: BLE001
                return None
            actor = self._entry_actor(g, entry)
            if actor is not None:
                return actor.id
        return None

    async def server_log(self, g: discord.Guild, category: str, title: str, *, audit=(), target_id: int | None = None,
                         extra: list[tuple[str, str]] | None = None, channel_id: int | None = None,
                         stat: str = "server_events", executor: int | None = None) -> None:
        st = self.watch(g, category)
        if not st:
            return
        self.stats.incr(g.id, stat)
        if executor is None and audit:
            executor = await self._by(g, audit, target_id)
        self.emit(g, st, LogEntry(category, title, executor=executor, channel_id=channel_id, extra=extra or []))

    @staticmethod
    def _v(x: Any) -> str:
        if x is None:
            return "None"
        if isinstance(x, (discord.abc.GuildChannel, discord.Role)):
            return x.mention
        if isinstance(x, discord.Asset):
            return "changed"
        if isinstance(x, discord.Colour):
            return str(x)
        if hasattr(x, "name") and not isinstance(x, str):
            return str(x.name)
        return str(x)

    # ---------------------------------------------------------- auto revert
    async def _rv_delete(self, obj, why: str) -> str:
        try:
            await obj.delete(reason=f"[AutoMod] {why}")
            return "✅ Deleted"
        except discord.NotFound:
            return "✅ Already deleted"
        except discord.Forbidden:
            return "❌ Missing permission / item is above the bot's role"
        except discord.HTTPException as e:
            return f"❌ Delete failed: {e.status}"

    async def _rv_webhook(self, entry: discord.AuditLogEntry | None) -> str:
        wid = getattr(getattr(entry, "target", None), "id", None)
        if not wid:
            return "❌ Unknown webhook"
        try:
            wh = await self.bot.fetch_webhook(wid)
        except discord.NotFound:
            return "✅ Already deleted"
        except discord.HTTPException:
            return "❌ Could not fetch webhook (missing Manage Webhooks?)"
        return await self._rv_delete(wh, "Anti-Webhook Create")

    # ======================================================= MESSAGE EVENTS ==
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if not self._ready or message.guild is None or not self._once(message.id):
            return
        self._remember(message)
        st = self.store.peek(message.guild.id)
        if st is None:
            return
        if st.log_on("message"):
            self.stats.incr(message.guild.id, "messages")
        await self.process_message(message, st)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
        after = payload.message
        if not self._ready or after.guild is None:
            return
        old = self._recall(payload.message_id, payload.cached_message)
        if old is not None and old[1] == after.content:
            return  # pin / embed preview, text did not change
        if old is None and "edited_timestamp" not in payload.data:
            return
        if old is None and after.edited_at is None:
            return
        self._remember(after)
        st = self.store.peek(after.guild.id)
        if st is None:
            return
        if st.log_on("message") and not after.author.bot:
            self.stats.incr(after.guild.id, "messages_edited")
            before = old[1] if old else "Not available (sent before the bot started or too old)"
            self.emit(after.guild, st, LogEntry("message", "Message Edited", target=after.author.id,
                                                channel_id=after.channel.id, message_id=after.id,
                                                blocks=[("Before", before), ("After", after.content)]))
        await self.process_message(after, st, edited=True)

    async def process_message(self, message: discord.Message, st: GuildState, edited: bool = False) -> None:
        try:
            guild = message.guild
            # Slash-command replies carry a webhook id too; treat those as ordinary bot messages.
            is_webhook = bool(message.webhook_id) and getattr(message, "interaction_metadata", None) is None
            if is_webhook:
                exempt = (self.is_channel_exempt(st, message.channel)
                          or message.webhook_id in st.whitelist | WHITELIST_IDS)
                if exempt:
                    return
                # Webhook spoof detection runs independently of the spam detector.
                if st.on("anti_webhook_spoof") and not edited:
                    reason = webhook_spoof_reason(message, guild, st)
                    if reason:
                        await self.handle_webhook_spoof(message, st, reason)
                        return
                if not st.on("anti_webhook_spam"):
                    return
                keys = ["anti_webhook_spam"]
            else:
                if message.author.bot:
                    if not edited:  # embed/progress edits are not new messages
                        await self._bot_message(message, st)
                    return
                if not isinstance(message.author, discord.Member):
                    return
                keys = [k for k in st.active("message") if k != "anti_webhook_spam"]
                if not keys or self.is_exempt(st, message.author, message.channel):
                    return
            for key in keys:
                hit = self.msg_det.check(key, message, st.settings(key), st, edited)
                if hit is None:
                    continue
                if is_webhook:
                    await self.handle_webhook_hit(message, st, hit)
                else:
                    await self.violate(guild, st, key, message.author, reason=hit.reason, message=message,
                                       extra_ids=hit.extra_messages)
                return
        except Exception:  # noqa: BLE001
            log.exception("process_message failed")

    async def _bot_message(self, message: discord.Message, st: GuildState) -> None:
        """Bot behaviour monitor: mass-message and interaction abuse by untrusted bots."""
        if not st.x("bot_monitor_enabled") or message.author.id == self.bot.user.id:
            return
        guild = message.guild
        if self.is_trusted_actor(st, guild, message.author) or message.channel.id in st.exempt_channels:
            return
        if message.mention_everyone:
            await self._ban_spam_bot(message, st, "Untrusted bot pinged @everyone/@here")
            return
        interaction = getattr(message, "interaction_metadata", None) is not None
        if interaction:
            count = self.bots.observe_interaction(guild.id, message.author.id)
            limit, kind, label = st.xint("bot_interaction_threshold"), "interaction_abuse", "interaction replies"
        else:
            count = self.bots.observe_message(guild.id, message.author.id, message.channel.id)
            limit, kind, label = st.xint("bot_message_threshold"), "mass_message", "messages"
        if count != max(3, limit):  # fire exactly once per burst
            return
        if not interaction:  # interaction bursts come from members using commands: alert only
            await self._ban_spam_bot(message, st, f"Untrusted bot sent {count} messages in 10s")
            return
        await self.bots.record(guild.id, message.author.id, kind, count, f"channel={message.channel.id}")
        self.emit(guild, st, LogEntry(
            "security", f"Bot {label} burst", executor=message.author.id,
            channel_id=message.channel.id, action="review",
            reason=f"{count} {label} in 10s from an untrusted bot",
            extra=[("Bot", f"{message.author} (`{message.author.id}`)")],
            ping_roles=list(st.trusted_roles)[:5]))
        await self.raise_incident(
            guild, st, title=f"Bot {kind.replace('_', ' ')}: {message.author.name}", category="bot",
            detector=f"bot_{kind}", severity="high", actor=message.author, channel_id=message.channel.id,
            source="behaviour monitor", action="monitor",
            details={"count_10s": count, "channel": message.channel.id})

    async def _ban_spam_bot(self, message: discord.Message, st: GuildState, reason: str) -> None:
        guild, bot = message.guild, message.author
        key = (guild.id, "spam_bot_ban", bot.id)
        if time.time() - self._last_action.get(key, 0) < 30:
            return  # already handled this burst
        self._last_action[key] = time.time()
        res = await apply_action(guild, bot, "ban", reason=reason, minutes=0, state=st)
        entry = LogEntry("security", "Dangerous bot", executor=bot.id, channel_id=message.channel.id,
                         action=res.action, reason=reason, extra=[("Result", res.note or "OK")])
        self.emit(guild, st, entry)
        await self._send_danger_alert(guild, st, entry)
        await self.raise_incident(guild, st, title=f"Dangerous bot: {bot.name}", category="bot",
                                  detector="bot_mass_message", severity="high", actor=bot,
                                  channel_id=message.channel.id, action=res.action, result=res.note or None,
                                  source="behaviour monitor")

    async def handle_webhook_spoof(self, message: discord.Message, st: GuildState, reason: str) -> None:
        guild = message.guild
        s = st.settings("anti_webhook_spoof")
        if str(message.channel.id) in s.get("ignored_ids", []) or str(message.webhook_id) in s.get("ignored_ids", []):
            return
        # Count and delete every spoofed message; the cooldown only limits the log noise.
        count = self.struct.hit("webhook_spoof", (guild.id, message.webhook_id), s["interval"])
        deleted = False
        if message.channel.permissions_for(guild.me).manage_messages:
            try:
                self._mark_deleted(message.id)
                await message.delete()
                deleted = True
            except discord.HTTPException:
                pass
        removed = False
        if count >= s["threshold"] and s["action"] != "log" and guild.me.guild_permissions.manage_webhooks:
            # A webhook has no member to punish: the only possible response is deleting it.
            try:
                webhook = await self.bot.fetch_webhook(message.webhook_id)
                await webhook.delete(reason="[AutoMod] Webhook spoofing")
                removed = True
                self.struct.reset("webhook_spoof", (guild.id, message.webhook_id))
            except discord.HTTPException:
                pass
        now = time.time()
        ck = (guild.id, "anti_webhook_spoof", message.webhook_id or 0)
        if not removed and now - self._last_action.get(ck, 0) < s["cooldown"]:
            return
        self._last_action[ck] = now
        action = " + ".join(filter(None, ["delete" if deleted else "", "webhook deleted" if removed else ""])) or "log"
        self.emit(guild, st, LogEntry(
            "security", "Webhook message spoof", channel_id=message.channel.id, message_id=message.id,
            reason=reason, action=action,
            extra=[("Webhook ID", f"`{message.webhook_id}`"), ("Display name", message.author.name),
                   ("Events in window", str(count))],
            blocks=[("Message content", message.content)] if message.content else []))
        self.stats.incr(guild.id, "security_events")
        await self.raise_incident(
            guild, st, title="Webhook message spoofing", category="security", detector="anti_webhook_spoof",
            severity="high", channel_id=message.channel.id, action=action, source="webhook monitor",
            details={"webhook_id": message.webhook_id, "display_name": message.author.name, "reason": reason})

    async def handle_webhook_hit(self, message: discord.Message, st: GuildState, hit: Hit) -> None:
        guild, s = message.guild, st.settings("anti_webhook_spam")
        note = ""
        if s["delete_webhook"] and guild.me.guild_permissions.manage_webhooks:
            try:
                wh = await self.bot.fetch_webhook(message.webhook_id)
                await wh.delete(reason="[AutoMod] Webhook spam")
                note = "webhook deleted"
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                note = "could not delete webhook"
        if time.time() - self._last_action.get((guild.id, "anti_webhook_spam", message.webhook_id), 0) < s["cooldown"]:
            return
        self._last_action[(guild.id, "anti_webhook_spam", message.webhook_id)] = time.time()
        self.emit(guild, st, LogEntry(
            "automod", "Anti-Webhook Spam triggered", executor=self.bot.user.id, channel_id=message.channel.id,
            reason=hit.reason, action="log", message_id=message.id,
            extra=[("Webhook ID", f"`{message.webhook_id}`")] + ([("Note", note)] if note else [])))
        self.stats.incr(guild.id, "violations")
        self.stats.incr(guild.id, "violations_message")

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        if payload.guild_id is None or not self._ready:
            return
        guild = self.bot.get_guild(payload.guild_id)
        st = self.watch(guild, "message")
        if st is None:
            return
        if payload.message_id in self._bot_deleted_set:
            return  # deleted by AutoMod itself, already logged as violation
        cached = payload.cached_message
        if cached is not None and cached.author.bot:
            return
        self.stats.incr(guild.id, "messages_deleted")
        self._log_deleted(guild, st, "Message Deleted", payload.message_id, payload.channel_id,
                          self._recall(payload.message_id, cached))

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent) -> None:
        if payload.guild_id is None or not self._ready:
            return
        guild = self.bot.get_guild(payload.guild_id)
        st = self.watch(guild, "message")
        if st is None:
            return
        ids = [i for i in payload.message_ids if i not in self._bot_deleted_set]
        if not ids:
            return
        self.stats.incr(guild.id, "messages_deleted", len(ids))
        cached = {m.id: m for m in payload.cached_messages}
        self.emit(guild, st, LogEntry("message", "Bulk Message Delete", channel_id=payload.channel_id,
                                      extra=[("Messages", str(len(ids)))]))
        for mid in sorted(ids):
            data = self._recall(mid, cached.get(mid))
            if data:
                self._log_deleted(guild, st, "Bulk Deleted Message", mid, payload.channel_id, data)

    # ========================================================= MEMBER EVENTS ==
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if not self._ready:
            return
        st = self.store.peek(member.guild.id)
        if st is None:
            return
        if st.log_on("member"):
            self.stats.incr(member.guild.id, "members_joined")
            self.emit(member.guild, st, LogEntry(
                "member", "Bot Joined" if member.bot else "Member Joined", target=member.id,
                extra=[("Account created", f"<t:{int(member.created_at.timestamp())}:R>")]))
        role = self.jail.find_role(member.guild, st)
        if role is not None and await self.jail.is_quarantined(member.guild.id, member.id):
            try:
                await member.add_roles(role, reason="[AutoMod] Rejoined while quarantined")
            except discord.HTTPException:
                log.warning("Could not re-apply quarantine to %s", member.id)
        try:
            await self.process_join(member, st)
        except Exception:  # noqa: BLE001
            log.exception("process_join failed")

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        """New guild: create the config row and queue the automatic setup."""
        try:
            st = await self.store.get(guild.id)
            await self.start_monitoring(guild, st)
            if st.x("setup_auto") and self._setup_queue is not None:
                try:
                    self._setup_queue.put_nowait(guild.id)
                    log.info("Queued automatic setup for guild %s", guild.id)
                except asyncio.QueueFull:
                    log.warning("Setup queue full, skipping %s", guild.id)
            else:
                self._schedule_quarantine(st)
        except Exception:  # noqa: BLE001
            log.exception("on_guild_join failed for %s", guild.id)

    async def process_join(self, member: discord.Member, st: GuildState) -> None:
        guild = member.guild
        if not st.enabled:
            return
        if member.bot:
            await self._bot_joined(member, st)
            return
        if self.is_exempt(st, member):
            return
        d = self.mem_det
        if st.on("anti_raid"):
            s = st.settings("anti_raid")
            self.adaptive.observe(guild.id)
            threshold = s["join_threshold"]
            if st.x("adaptive_raid"):
                threshold = self.adaptive.threshold(guild.id, threshold,
                                                    int(st.x("adaptive_raid_sensitivity") or 50))
            reason, ids = d.raid_check(member, {**s, "join_threshold": threshold})
            if reason:
                if len(ids) > 1:
                    self.emit(guild, st, LogEntry("security", "Raid detected", reason=reason,
                                                  extra=[("Affected members", str(len(ids))),
                                                         ("Effective threshold", f"{threshold} joins")]))
                    await self.raise_incident(
                        guild, st, title="Raid detected", category="raid", detector="anti_raid",
                        severity="critical", target=member, source="join monitor", action="kick",
                        details={"joins": len(ids), "threshold": threshold,
                                 "window": f"{s['interval']}s", "lockdown": f"{s['lockdown_seconds']}s"},
                        bump_risk=False)
                for uid in ids:
                    target = guild.get_member(uid)
                    if target:
                        await self.violate(guild, st, "anti_raid", target, reason=reason)
                return
        if st.on("join_flood"):
            reason, ids = d.flood_check(member, st.settings("join_flood"))
            if reason:
                for uid in ids:
                    target = guild.get_member(uid)
                    if target:
                        await self.violate(guild, st, "join_flood", target, reason=reason)
                return
        checks = (
            ("account_age", lambda s: d.account_age(member, s)),
            ("avatar_check", lambda s: d.avatar(member, s)),
            ("anti_alt", lambda s: d.alt(member, s)),
            ("suspicious_account", lambda s: d.suspicious(member, s)),
            ("username_filter", lambda s: d.username(member, s, st)),
            ("nickname_filter", lambda s: d.nickname(member, s, st)),
        )
        for key, fn in checks:
            if not st.on(key):
                continue
            reason = fn(st.settings(key))
            if reason:
                await self.violate(guild, st, key, member, reason=reason)
                if key == "nickname_filter":
                    await self._reset_nick(member, st)
                return

    async def _bot_joined(self, member: discord.Member, st: GuildState) -> None:
        guild = member.guild
        finding = scan_permissions(member)
        adder = await self.bots.owner_of(guild, member)
        trusted = self.bots.is_trusted(st, guild, member.id) or member.id in st.trusted_users
        if st.on("anti_bot_join"):
            s = st.settings("anti_bot_join")
            if str(member.id) not in s["allowed_bots"] and not trusted:
                entry = await self.find_audit(guild, AA.bot_add, member.id, retries=2)
                actor = self._entry_actor(guild, entry) or (discord.Object(adder) if adder else None)
                if actor is None or not self.is_trusted_actor(st, guild, actor):
                    await self.violate(guild, st, "anti_bot_join", member, reason="Bot is not on the allow list",
                                       fields=[("Added by", f"<@{actor.id}>" if actor else "unknown"),
                                               ("Permission risk", f"{finding.risk}/100 ({finding.severity})")])
        await self.security_event(guild, "anti_bot_add", AA.bot_add, target_id=member.id, title="Bot added",
                                  fields=[("Bot", f"{member} (`{member.id}`)"),
                                          ("Permission risk", f"{finding.risk}/100 ({finding.severity})")])
        # Always record a bot-security incident so the Bot Security page has history.
        adder_trusted = adder is not None and self.is_trusted_actor(st, guild, discord.Object(adder))
        await self.raise_incident(
            guild, st, bump_risk=not (trusted or adder_trusted), title=f"Bot added: {member.name}", category="bot", detector="bot_add",
            severity=finding.severity, actor=guild.get_member(adder) if adder else None, target=member,
            source="audit log" if adder else "join event",
            action="monitor", result="trusted" if trusted else "untrusted",
            details={"risk": finding.risk, "permissions": ", ".join(finding.perms[:8]) or "none",
                     "added_by": adder or "unknown", "verified": bool(member.public_flags.verified_bot)})
        if finding.risk >= 45 and not trusted:
            self.emit(guild, st, LogEntry(
                "security", "High-permission bot joined", target=member.id, action="review",
                reason=f"Permission risk {finding.risk}/100", extra=[
                    ("Permissions", ", ".join(finding.perms[:10]) or "none"),
                    ("Added by", f"<@{adder}>" if adder else "unknown"),
                    ("Trusted", "no")], ping_roles=list(st.trusted_roles)[:5]))
        await self.bots.record(guild.id, member.id, "join", 1, f"risk={finding.risk}")

    async def _reset_nick(self, member: discord.Member, st: GuildState) -> None:
        if not st.settings("nickname_filter")["reset_nickname"] or not member.nick:
            return
        ok, _ = can_act_on(member.guild, member)
        if ok and member.guild.me.guild_permissions.manage_nicknames:
            try:
                await member.edit(nick=None, reason="[AutoMod] Nickname filter")
            except (discord.Forbidden, discord.HTTPException):
                pass

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        if not self._ready:
            return
        guild = member.guild
        st = self.store.peek(guild.id)
        if st is None:
            return
        if st.log_on("member"):
            self.stats.incr(guild.id, "members_left")
            self.emit(guild, st, LogEntry("member", "Member Left", target=member.id,
                                          extra=[("Joined", f"<t:{int(member.joined_at.timestamp())}:R>")] if member.joined_at else []))
        try:
            if st.on("anti_mass_kick"):
                entry = await self.find_audit(guild, AA.kick, member.id, retries=1)
                if entry:
                    actor = self._entry_actor(guild, entry)
                    self.emit(guild, st, LogEntry("moderation", "Member Kicked", executor=actor.id if actor else None,
                                                  target=member.id, reason=entry.reason, moderator_id=actor.id if actor else None))
                    await self.security_event(guild, "anti_mass_kick", AA.kick, target_id=member.id,
                                              title="Member kicked", entry=entry,
                                              fields=[("Kicked", f"{member} (`{member.id}`)")])
                    return
            if st.on("anti_prune"):
                entry = await self.find_audit(guild, AA.member_prune, None, retries=0, consume=True)
                if entry:
                    removed = getattr(entry.extra, "members_removed", "?")
                    await self.security_event(guild, "anti_prune", AA.member_prune, target_id=None,
                                              title="Member prune", entry=entry,
                                              fields=[("Members removed", str(removed))])
        except Exception:  # noqa: BLE001
            log.exception("member_remove security check failed")

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.abc.User) -> None:
        if not self._ready:
            return
        st = self.store.peek(guild.id)
        if st is None:
            return
        if st.log_on("member"):
            self.stats.incr(guild.id, "members_banned")
        need_entry = st.log_on("moderation") or st.on("anti_mass_ban")
        entry = await self.find_audit(guild, AA.ban, user.id, retries=1) if need_entry else None
        actor = self._entry_actor(guild, entry)
        self.emit(guild, st, LogEntry("moderation", "Member Banned", executor=actor.id if actor else None, target=user.id,
                                      reason=entry.reason if entry else None, action="ban",
                                      moderator_id=actor.id if actor else None))
        if entry and actor and actor.id != self.bot.user.id:
            await self.security_event(guild, "anti_mass_ban", AA.ban, target_id=user.id, title="Member banned",
                                      entry=entry, fields=[("Banned", f"{user} (`{user.id}`)")])

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User) -> None:
        st = self.watch(guild, "member")
        if st is None:
            return
        self.stats.incr(guild.id, "members_unbanned")
        entry = await self.find_audit(guild, AA.unban, user.id, retries=0) if st.log_on("moderation") else None
        actor = self._entry_actor(guild, entry)
        self.emit(guild, st, LogEntry("moderation", "Member Unbanned", executor=actor.id if actor else None,
                                      target=user.id, action="unban", moderator_id=actor.id if actor else None))

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        if not self._ready:
            return
        guild = after.guild
        st = self.store.peek(guild.id)
        if st is None:
            return
        try:
            member_log = st.log_on("member")
            if member_log and (before.roles != after.roles or before.nick != after.nick or
                               before.timed_out_until != after.timed_out_until):
                self.stats.incr(guild.id, "member_updates")
            if before.nick != after.nick:
                if member_log:
                    self.stats.incr(guild.id, "nickname_changes")
                    self.emit(guild, st, LogEntry("member", "Nickname Changed", target=after.id,
                                                  extra=[("Before", before.nick or "—"), ("After", after.nick or "—")]))
                if st.on("nickname_filter") and not self.is_exempt(st, after):
                    reason = self.mem_det.nickname(after, st.settings("nickname_filter"), st)
                    if reason:
                        await self.violate(guild, st, "nickname_filter", after, reason=reason)
                        await self._reset_nick(after, st)
            q_role = self.jail.find_role(guild, st)
            if q_role is not None and q_role in before.roles and q_role not in after.roles:
                await self._on_quarantine_escape(guild, st, after)
            elif q_role is not None and q_role not in before.roles and q_role in after.roles:
                await self._on_manual_quarantine(guild, st, after, q_role)
            if member_log and before.guild_avatar != after.guild_avatar:
                images = [(label, asset.url) for label, asset in
                          (("Before", before.guild_avatar), ("After", after.guild_avatar)) if asset]
                title = "Server Avatar " + ("Added" if not before.guild_avatar else
                                            "Removed" if not after.guild_avatar else "Changed")
                self.emit(after.guild, st, LogEntry("member", title, target=after.id, images=images))
            if before.roles != after.roles:
                added = [r for r in after.roles if r not in before.roles]
                removed = [r for r in before.roles if r not in after.roles]
                if member_log:
                    if added:
                        self.stats.incr(guild.id, "roles_added", len(added))
                        self.emit(guild, st, LogEntry("member", "Role Added", target=after.id,
                                                      extra=[("Roles", ", ".join(r.mention for r in added))]))
                    if removed:
                        self.stats.incr(guild.id, "roles_removed", len(removed))
                        self.emit(guild, st, LogEntry("member", "Role Removed", target=after.id,
                                                      extra=[("Roles", ", ".join(r.mention for r in removed))]))
                await self._check_mass_role_update(guild, st, after, added)
                risky = [r for r in added if any(getattr(r.permissions, p) for p in DANGEROUS_PERMS)]
                if risky:
                    await self._on_dangerous_role_grant(guild, st, after, risky)
            if before.timed_out_until != after.timed_out_until and member_log:
                now = discord.utils.utcnow()
                added_to = after.timed_out_until is not None and after.timed_out_until > now
                self.stats.incr(guild.id, "timeouts_added" if added_to else "timeouts_removed")
                entry = await self.find_audit(guild, AA.member_update, after.id, retries=0) if st.log_on("moderation") else None
                actor = self._entry_actor(guild, entry)
                extra = [("Until", f"<t:{int(after.timed_out_until.timestamp())}:R>")] if added_to else []
                self.emit(guild, st, LogEntry("moderation", "Timeout Added" if added_to else "Timeout Removed",
                                              executor=actor.id if actor else None, target=after.id,
                                              action="timeout" if added_to else "untimeout",
                                              reason=entry.reason if entry else None,
                                              moderator_id=actor.id if actor else None, extra=extra))
        except Exception:  # noqa: BLE001
            log.exception("on_member_update failed")

    @commands.Cog.listener()
    async def on_user_update(self, before: discord.User, after: discord.User) -> None:
        if not self._ready or (before.name == after.name and before.avatar == after.avatar
                               and before.global_name == after.global_name):
            return
        for guild in after.mutual_guilds:
            st = self.store.peek(guild.id)
            if st is None:
                continue
            try:
                member = guild.get_member(after.id)
                if st.log_on("member"):
                    if before.name != after.name or before.global_name != after.global_name:
                        self.stats.incr(guild.id, "username_changes")
                        self.emit(guild, st, LogEntry("member", "Username Changed", target=after.id, extra=[
                            ("Before", f"{before.name} / {before.global_name or '—'}"),
                            ("After", f"{after.name} / {after.global_name or '—'}")]))
                    if before.avatar != after.avatar:
                        self.stats.incr(guild.id, "avatar_changes")
                        self.emit(guild, st, LogEntry("member", "Avatar Changed", target=after.id, images=[
                            ("Before", (before.avatar or before.default_avatar).url),
                            ("After", (after.avatar or after.default_avatar).url)]))
                if (member and before.name != after.name and st.on("username_filter")
                        and not self.is_exempt(st, member)):
                    reason = self.mem_det.username(member, st.settings("username_filter"), st)
                    if reason:
                        await self.violate(guild, st, "username_filter", member, reason=reason)
            except Exception:  # noqa: BLE001
                log.exception("on_user_update failed")

    # ------------------------------------------------- quarantine enforcement
    async def _on_manual_quarantine(self, guild: discord.Guild, st: GuildState,
                                    member: discord.Member, role: discord.Role) -> None:
        """Take back a quarantine role that someone other than an owner handed out."""
        key = (guild.id, member.id)
        if key in self.jail.releasing or self.jail._member_locks[key].locked():
            return  # the bot is changing this member's roles right now
        if await self.jail.record_of(guild.id, member.id) is not None:
            return
        actor = None
        if guild.me.guild_permissions.view_audit_log:
            try:
                entry = await self.find_audit(guild, AA.member_role_update, member.id, retries=1)
                actor = self._entry_actor(guild, entry)
            except Exception:  # noqa: BLE001
                actor = None
        if actor is not None and (actor.id == self.bot.user.id or await self.jail.can_manage(guild, actor)):
            return
        current = guild.get_member(member.id)
        if current is None or role not in current.roles or role >= guild.me.top_role:
            return
        try:
            await current.remove_roles(role, reason="[AutoMod] Quarantine role added without authorization")
        except discord.HTTPException:
            return
        self.emit(guild, st, LogEntry(
            "security", "Unauthorized quarantine reverted", executor=actor.id if actor else None,
            target=member.id, reason="Added by someone without quarantine access",
            route_channel_id=st.x("quarantine_log_channel")))

    async def _on_quarantine_escape(self, guild: discord.Guild, st: GuildState,
                                    member: discord.Member) -> None:
        """The quarantine role was removed from a member who is still quarantined."""
        if (guild.id, member.id) in self.jail.releasing:
            return  # our own release is editing the roles right now
        record = await self.jail.record_of(guild.id, member.id)
        if record is None:
            return  # legitimate release: the record is already closed
        actor_id = None
        if guild.me.guild_permissions.view_audit_log:
            try:
                entry = await self.find_audit(guild, AA.member_role_update, member.id, retries=1)
                actor = self._entry_actor(guild, entry)
                actor_id = actor.id if actor else None
            except Exception:  # noqa: BLE001
                actor_id = None
        # Re-apply unless someone with quarantine access did it on purpose.
        if actor_id and actor_id != self.bot.user.id:
            actor = guild.get_member(actor_id)
            if actor is not None and await self.jail.can_manage(guild, actor):
                await self.jail._close(record, actor_id, "quarantine role removed by authorized user", "released")
                await self.jail._event(guild.id, member.id, "released", actor_id,
                                       "quarantine role removed by authorized user")
                return
        role = self.jail.find_role(guild, st)
        reapplied = False
        if role is not None and st.x("quarantine_recovery") and role < guild.me.top_role:
            try:
                await member.add_roles(role, reason="[AutoMod] Quarantine role removed without authorization")
                reapplied = True
            except discord.HTTPException:
                pass
        detail = ("quarantine role removed" + (" and re-applied" if reapplied else "; re-apply failed"))
        await self.jail._event(guild.id, member.id, "quarantine-escape", actor_id, detail)
        self.emit(guild, st, LogEntry(
            "security", "Quarantine role removed", executor=actor_id, target=member.id, action="quarantine",
            reason=detail, extra=[("Re-applied", "yes" if reapplied else "no")]))
        await self.raise_incident(
            guild, st, title="Quarantine role removed from a quarantined member", category="quarantine",
            detector="quarantine_escape", severity="high",
            actor=guild.get_member(actor_id) if actor_id else None, target=member,
            action="quarantine" if reapplied else "log", result=detail,
            source="quarantine watchdog", details={"record": record.id, "reapplied": reapplied})
        offender = guild.get_member(actor_id) if actor_id else None
        if (actor_id and reapplied and st.on("anti_perm_changes")
                and not (offender and not offender.bot and offender.guild_permissions.administrator)
                and not self.is_trusted_actor(st, guild, discord.Object(actor_id))):
            await self.violate(guild, st, "anti_perm_changes", guild.get_member(actor_id) or discord.Object(actor_id),
                               reason="Removed a quarantine role without authorization")

    # ------------------------------------------------- dangerous role grants
    async def _find_role_grant(self, guild: discord.Guild, member_id: int,
                               role_ids: set[int]) -> discord.AuditLogEntry | None:
        """The audit entry that added one of these roles to this member (not just any recent role edit)."""
        if not guild.me.guild_permissions.view_audit_log:
            return None
        for attempt in range(3):
            try:
                entries = await self._recent_audit(guild, AA.member_role_update, force=attempt > 0)
            except (discord.Forbidden, discord.HTTPException):
                return None
            now = discord.utils.utcnow()
            for e in entries:
                if (now - e.created_at).total_seconds() > 20 or getattr(e.target, "id", None) != member_id:
                    continue
                if role_ids & {r.id for r in getattr(e.after, "roles", None) or []}:
                    return e
            if attempt < 2:
                await asyncio.sleep(1.2)
        return None

    async def _on_dangerous_role_grant(self, guild: discord.Guild, st: GuildState,
                                       member: discord.Member, risky: list[discord.Role]) -> None:
        """Punish whoever granted a dangerous role, at once: humans are quarantined, bots are banned."""
        key = "anti_perm_changes"
        if not st.on(key):
            return
        entry = await self._find_role_grant(guild, member.id, {r.id for r in risky})
        actor = self._entry_actor(guild, entry)
        fields = [("Member", f"<@{member.id}>"), ("Roles", ", ".join(r.name for r in risky))]
        if actor is not None:
            ignored = {str(i) for i in st.settings(key).get("ignored_ids", [])}
            ids = {actor.id, *(r.id for r in getattr(guild.get_member(actor.id), "roles", []))}
            if self.is_trusted_actor(st, guild, actor) or ignored & {str(i) for i in ids}:
                return

        reason = "Granted a dangerous role without authorization"
        action, result, dm_note = "log", "Audit log gave no reliable executor; nobody was punished", ""
        if actor is not None:
            target = guild.get_member(actor.id)
            try:
                if target is None:
                    target = await guild.fetch_member(actor.id)
            except discord.NotFound:
                try:
                    target = await self.bot.fetch_user(actor.id)  # already left: a bot can still be banned
                except discord.HTTPException:
                    target = None
            except discord.HTTPException:
                target = None
            if target is None:
                result = "Could not look up the executor; nobody was punished"
            else:
                wanted = "ban" if target.bot else "quarantine"
                res = await apply_action(guild, target, wanted, reason=reason, minutes=0,
                                         state=st, jail=self.jail)
                action = res.action
                result = res.note or ("OK" if res.ok else "failed")
                self.stats.incr(guild.id, "violations")
                await self.record_violation(st, actor.id, key, reason)
                if res.ok:
                    self.stats.incr(guild.id, "mod_actions")
                    if wanted == "quarantine":
                        dm_note = await send_dm(target, guild, action="quarantine", rule=MODULE_MAP[key].name,
                                                reason=reason, minutes=0, count=1, content=None)

        self.stats.incr(guild.id, "security_events")
        alert = LogEntry(
            "security", "Privileged role granted", executor=actor.id if actor else None, target=member.id,
            action=action, reason=reason,
            extra=[*fields, ("Result", result), *([("DM", dm_note)] if dm_note else [])])
        self.emit(guild, st, alert)
        await self._send_danger_alert(guild, st, alert)
        await self.raise_incident(
            guild, st, title="Privileged role granted", category="security", detector=key,
            actor=actor, target=member, action=action, result=result, source="audit log",
            details=dict(fields), bump_risk=actor is not None)

    async def _send_danger_alert(self, guild: discord.Guild, st: GuildState, entry: LogEntry) -> None:
        """Always post to the alert channel, even if security logging is off."""
        if st.log_on("security") and st.log_channels["security"][0] == DANGER_ALERT_CHANNEL_ID:
            return  # emit() already posted it there
        channel = guild.get_channel(DANGER_ALERT_CHANNEL_ID)
        if channel is None:
            log.warning("Danger alert channel %s not found in guild %s", DANGER_ALERT_CHANNEL_ID, guild.id)
            return
        try:
            await channel.send(view=LogView(entry, render(entry)),
                               allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as exc:
            log.warning("Danger alert delivery failed in %s: %s", guild.id, exc)

    # -------------------------------------------- mass role update detection
    async def _check_mass_role_update(self, guild: discord.Guild, st: GuildState,
                                      member: discord.Member, added: list[discord.Role]) -> None:
        if not st.on("anti_mass_role_update") or not added:
            return
        s = st.settings("anti_mass_role_update")
        entry = await self.find_audit(guild, AA.member_role_update, member.id, retries=1)
        actor = self._entry_actor(guild, entry)
        if actor is not None and self.is_trusted_actor(st, guild, actor):
            return
        key = (guild.id, actor.id if actor else None)
        count = self.struct.hit("roles", key, s["interval"])
        if count < s["threshold"]:
            return
        self.struct.reset("roles", key)
        fields = [("Member", f"<@{member.id}>"),
                  ("Roles added", ", ".join(r.name for r in added[:8])),
                  ("Events in window", str(count))]
        if actor is None:
            self.emit(guild, st, LogEntry("security", "Mass role update (executor unknown)", target=member.id,
                                          extra=fields, reason="Audit log gave no reliable executor"))
            await self.raise_incident(guild, st, title="Mass role update (executor unknown)", category="security",
                                      detector="anti_mass_role_update", target=member, source="role events",
                                      action="log", details=dict(fields), bump_risk=False)
            return
        await self.violate(guild, st, "anti_mass_role_update", guild.get_member(actor.id) or actor,
                           reason=f"{count} role updates within {s['interval']}s", fields=fields)

    # =========================================================== VOICE EVENTS ==
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState,
                                    after: discord.VoiceState) -> None:
        st = self.watch(member.guild, "voice")
        if st is None:
            return
        g = member.guild
        if before.channel != after.channel:
            if before.channel is None:
                self.stats.incr(g.id, "voice_joins")
                entry = LogEntry("voice", "Voice Join", target=member.id, channel_id=after.channel.id)
            elif after.channel is None:
                self.stats.incr(g.id, "voice_leaves")
                entry = LogEntry("voice", "Voice Leave", target=member.id, channel_id=before.channel.id)
            else:
                self.stats.incr(g.id, "voice_moves")
                entry = LogEntry("voice", "Voice Move", target=member.id, channel_id=after.channel.id,
                                 extra=[("From", before.channel.mention), ("To", after.channel.mention)])
            self.emit(g, st, entry)
            return
        channel = after.channel
        if channel is None:
            return
        if before.self_mute != after.self_mute or before.mute != after.mute:
            muted = after.self_mute or after.mute
            self.stats.incr(g.id, "voice_mutes")
            self.emit(g, st, LogEntry("voice", "Muted" if muted else "Unmuted", target=member.id, channel_id=channel.id,
                                      extra=[("Type", "server" if before.mute != after.mute else "self")]))
        if before.self_deaf != after.self_deaf or before.deaf != after.deaf:
            deaf = after.self_deaf or after.deaf
            self.stats.incr(g.id, "voice_deafens")
            self.emit(g, st, LogEntry("voice", "Deafened" if deaf else "Undeafened", target=member.id,
                                      channel_id=channel.id,
                                      extra=[("Type", "server" if before.deaf != after.deaf else "self")]))

    # ============================================= CHANNEL / ROLE / SERVER ==
    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        if not self._ready:
            return
        g = channel.guild
        st = self.store.peek(g.id)
        role = g.get_role(st.quarantine_role_id or 0) if st else None
        if role:
            jail_id = await self.jail.channel_id(g.id)
            if jail_id and channel.name != "jail":
                await self.jail.lock(channel, role, jail_id)
        await self.server_log(g, "channel", "Channel Created", audit=AA.channel_create, target_id=channel.id,
                              channel_id=channel.id, stat="channel_events",
                              extra=[("Name", channel.name), ("Type", str(channel.type)),
                                     ("Category", self._v(getattr(channel, "category", None)))])
        if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            v_st = self.watch(g, "voice")
            if v_st:
                self.stats.incr(g.id, "voice_channels_created")
                self.emit(g, v_st, LogEntry("voice", "Voice Channel Created", channel_id=channel.id))
        async def _rv(_e, ch=channel):
            return await self._rv_delete(ch, "Anti-Channel Create")

        await self.security_event(g, "anti_channel_create", AA.channel_create, target_id=channel.id,
                                  title="Channel created", fields=[("Channel", f"#{channel.name} (`{channel.id}`)")],
                                  revert=_rv)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if not self._ready:
            return
        g = channel.guild
        await self.server_log(g, "channel", "Channel Deleted", audit=AA.channel_delete, target_id=channel.id,
                              stat="channel_events",
                              extra=[("Name", channel.name), ("ID", f"`{channel.id}`"), ("Type", str(channel.type)),
                                     ("Category", self._v(getattr(channel, "category", None)))])
        if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            v_st = self.watch(g, "voice")
            if v_st:
                self.stats.incr(g.id, "voice_channels_deleted")
                self.emit(g, v_st, LogEntry("voice", "Voice Channel Deleted", extra=[("Name", channel.name)]))
        await self.security_event(g, "anti_channel_delete", AA.channel_delete, target_id=channel.id,
                                  title="Channel deleted", fields=[("Channel", f"#{channel.name} (`{channel.id}`)")])

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role) -> None:
        if not self._ready:
            return
        g = role.guild
        await self.server_log(g, "role", "Role Created", audit=AA.role_create, target_id=role.id, stat="role_events",
                              extra=[("Role", f"{role.mention} (`{role.id}`)"), ("Color", str(role.colour)),
                                     ("Managed (bot/integration)", str(role.managed))])
        if (cfg := self.store.peek(g.id)) is not None:
            self.check_hierarchy(g, cfg)
        if role.managed:  # bot/integration roles are created by Discord, never auto-delete
            return

        async def _rv(_e, r=role):
            return await self._rv_delete(r, "Anti-Role Create")

        await self.security_event(g, "anti_role_create", AA.role_create, target_id=role.id, title="Role created",
                                  fields=[("Role", f"{role.name} (`{role.id}`)")], revert=_rv)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        if not self._ready:
            return
        g = role.guild
        await self.server_log(g, "role", "Role Deleted", audit=AA.role_delete, target_id=role.id, stat="role_events",
                              extra=[("Role", f"{role.name} (`{role.id}`)"), ("Color", str(role.colour))])
        st = self.store.peek(g.id)
        is_quarantine = st is not None and st.quarantine_role_id == role.id
        await self.security_event(g, "anti_role_delete", AA.role_delete, target_id=role.id, title="Role deleted",
                                  fields=[("Role", f"{role.name} (`{role.id}`)")])
        if is_quarantine and st is not None:
            # Someone deleted the quarantine role: recreate it and log the violation.
            actor = await self._by(g, AA.role_delete, role.id)
            notes = await self.jail.tamper_check(g, st, role_deleted=True, actor_id=actor)
            self.emit(g, st, LogEntry("security", "Quarantine role deleted", executor=actor,
                                      action="restore", reason="; ".join(notes) or "recreated",
                                      extra=[("Role", role.name)]))
            await self.raise_incident(g, st, title="Quarantine role deleted", category="quarantine",
                                      detector="quarantine_tamper", severity="critical",
                                      actor=g.get_member(actor) if actor else None,
                                      action="restore", result="; ".join(notes) or "recreated",
                                      source="quarantine watchdog")

    @commands.Cog.listener()
    async def on_guild_role_update(self, before: discord.Role, after: discord.Role) -> None:
        if not self._ready:
            return
        g = after.guild
        changes = [n for n, a, b in (("name", before.name, after.name), ("color", before.colour, after.colour),
                                     ("permissions", before.permissions, after.permissions),
                                     ("hoist", before.hoist, after.hoist),
                                     ("mentionable", before.mentionable, after.mentionable)) if a != b]
        cfg = self.store.peek(g.id)
        if cfg is not None and before.position != after.position:
            self.check_hierarchy(g, cfg)
            if cfg.quarantine_role_id == after.id and cfg.x("quarantine_recovery"):
                moved = await self.jail.tamper_check(g, cfg)
                if moved:
                    self.emit(g, cfg, LogEntry("security", "Quarantine role moved", extra=[
                        ("Detail", "; ".join(moved))], executor=await self._by(g, AA.role_update, after.id),
                        route_channel_id=cfg.x("quarantine_log_channel")))
        if not changes:
            return
        detail: list[tuple[str, str]] = [("Role", f"{after.mention} (`{after.id}`)")]
        if before.name != after.name:
            detail.append(("Name", f"{before.name} → {after.name}"))
        if before.colour != after.colour:
            detail.append(("Color", f"{before.colour} → {after.colour}"))
        if before.hoist != after.hoist:
            detail.append(("Hoist", f"{before.hoist} → {after.hoist}"))
        if before.mentionable != after.mentionable:
            detail.append(("Mentionable", f"{before.mentionable} → {after.mentionable}"))
        if before.permissions != after.permissions:
            on = [n for n, v in after.permissions if v and not getattr(before.permissions, n)]
            off = [n for n, v in before.permissions if v and not getattr(after.permissions, n)]
            if on:
                detail.append(("Permissions added", ", ".join(on)))
            if off:
                detail.append(("Permissions removed", ", ".join(off)))
        await self.server_log(g, "role", "Role Updated", audit=AA.role_update, target_id=after.id,
                              stat="role_events", extra=detail)
        gained = [n for n, v in after.permissions if v and not getattr(before.permissions, n) and n in DANGEROUS_PERMS]
        if gained:
            await self.security_event(g, "anti_perm_changes", AA.role_update, target_id=after.id,
                                      title="Dangerous permissions granted to role",
                                      fields=[("Role", f"{after.name} (`{after.id}`)"), ("Permissions", ", ".join(gained))])
        st = self.store.peek(g.id)
        if st is not None and before.permissions != after.permissions:
            if st.on("anti_mass_perm_change"):
                await self._structural_event(g, st, "anti_mass_perm_change", "perm", 1, AA.role_update, after.id,
                                             "Role permission changed",
                                             [("Role", f"{after.name} (`{after.id}`)"),
                                              ("Permissions", ", ".join(gained or ["reduced"]))],
                                             consume=False)
            # Quarantine role was moved or given permissions: repair and log.
            if st.quarantine_role_id == after.id:
                notes = await self.jail.tamper_check(g, st, actor_id=await self._by(g, AA.role_update, after.id))
                if notes:
                    self.emit(g, st, LogEntry("security", "Quarantine role repaired",
                                              extra=[("Detail", "; ".join(notes))],
                                              reason="Quarantine role permissions were modified"))

    @commands.Cog.listener()
    async def on_webhook_update(self, channel: discord.abc.GuildChannel) -> None:
        if not self._ready:
            return
        g = channel.guild
        st = self.store.peek(g.id)
        if st is None:
            return
        for key, action, title in (("anti_webhook_create", AA.webhook_create, "Webhook created"),
                                   ("anti_webhook_update", AA.webhook_update, "Webhook updated")):
            if st.on(key):
                await self.security_event(g, key, action, target_id=None, title=title, consume=True, retries=1,
                                          fields=[("Channel", f"<#{channel.id}>")],
                                          revert=self._rv_webhook if key == "anti_webhook_create" else None)

    @commands.Cog.listener()
    async def on_guild_update(self, before: discord.Guild, after: discord.Guild) -> None:
        if not self._ready:
            return
        names = ("name", "icon", "banner", "splash", "verification_level", "default_notifications",
                 "explicit_content_filter", "afk_channel", "afk_timeout", "system_channel", "owner_id", "mfa_level",
                 "preferred_locale", "rules_channel", "public_updates_channel")
        changes = [n for n in names if getattr(before, n, None) != getattr(after, n, None)]
        if not changes:
            return
        detail = []
        for n in changes:
            if n == "owner_id":
                detail.append(("Owner", f"<@{before.owner_id}> → <@{after.owner_id}>"))
            else:
                detail.append((n.replace("_", " ").title(),
                               f"{self._v(getattr(before, n, None))} → {self._v(getattr(after, n, None))}"))
        await self.server_log(after, "server", "Server Settings Changed", audit=AA.guild_update,
                              target_id=after.id, extra=detail)
        await self.security_event(after, "anti_server_settings", AA.guild_update, target_id=after.id,
                                  title="Server settings changed", consume=True,
                                  fields=[("Changed", ", ".join(changes))])


    # ===================================================== EXTRA SERVER LOGS ==
    @commands.Cog.listener()
    async def on_guild_channel_update(self, before: discord.abc.GuildChannel, after: discord.abc.GuildChannel) -> None:
        if not self._ready:
            return
        if before.overwrites != after.overwrites:
            await self._on_overwrites_changed(before, after)
        if self.watch(after.guild, "channel") is None:
            return
        ch: list[tuple[str, str]] = [("Channel", f"<#{after.id}> (`{after.id}`)")]

        def diff(label: str, a: Any, b: Any) -> None:
            if a != b:
                ch.append((label, f"{self._v(a)} → {self._v(b)}"))

        diff("Name", before.name, after.name)
        diff("Category", getattr(before, "category", None), getattr(after, "category", None))
        for attr, label in (("topic", "Topic"), ("nsfw", "NSFW"), ("slowmode_delay", "Slowmode"),
                            ("bitrate", "Bitrate"), ("user_limit", "User limit")):
            if hasattr(before, attr):
                diff(label, getattr(before, attr), getattr(after, attr))
        if before.overwrites != after.overwrites:
            targets = [t for t in {*before.overwrites, *after.overwrites}
                       if before.overwrites.get(t) != after.overwrites.get(t)]
            ch.append(("Permission overwrites", "changed for " + (", ".join(t.mention for t in targets[:6]) or "?")))
        if len(ch) == 1:
            return
        await self.server_log(after.guild, "channel", "Channel Updated",
                              audit=(AA.channel_update, AA.overwrite_update, AA.overwrite_create, AA.overwrite_delete),
                              target_id=after.id, channel_id=after.id, stat="channel_events", extra=ch)

    async def _on_overwrites_changed(self, before: discord.abc.GuildChannel,
                                     after: discord.abc.GuildChannel) -> None:
        g = after.guild
        st = self.store.peek(g.id)
        if st is None:
            return
        role = g.get_role(st.quarantine_role_id or 0)
        if role is not None and st.x("quarantine_recovery") and after.overwrites_for(role).view_channel is not False \
                and before.overwrites_for(role).view_channel is False:
            jail_id = await self.jail.channel_id(g.id)
            if jail_id and after.id != jail_id:
                await self.jail.lock(after, role, jail_id)
                self.emit(g, st, LogEntry(
                    "security", "Quarantine channel lock restored", channel_id=after.id,
                    executor=await self._by(g, (AA.overwrite_update, AA.overwrite_delete), after.id),
                    route_channel_id=st.x("quarantine_log_channel")))
        if st.on("anti_mass_perm_change"):
            entry = None
            for action in (AA.overwrite_update, AA.overwrite_create, AA.overwrite_delete):
                entry = await self.find_audit(g, action, after.id, retries=0)
                if entry:
                    break
            actor = self._entry_actor(g, entry)
            if actor is not None:
                await self._structural_event(g, st, "anti_mass_perm_change", "perm", 1, entry.action, after.id,
                                             "Permission overwrite changed", [("Channel", f"<#{after.id}>")],
                                             consume=False, actor_id=actor.id)

    @commands.Cog.listener()
    async def on_guild_emojis_update(self, guild: discord.Guild, before: tuple[discord.Emoji, ...],
                                     after: tuple[discord.Emoji, ...]) -> None:
        if not self._ready:
            return
        st = self.store.peek(guild.id)
        old, new = {e.id: e for e in before}, {e.id: e for e in after}
        if self.watch(guild, "server") is not None:
            for eid, e in new.items():
                if eid not in old:
                    await self.server_log(guild, "server", "Emoji Created", audit=AA.emoji_create, target_id=eid,
                                          extra=[("Emoji", f"{e} `:{e.name}:` (`{eid}`)"), ("Animated", str(e.animated))])
                elif old[eid].name != e.name:
                    await self.server_log(guild, "server", "Emoji Renamed", audit=AA.emoji_update, target_id=eid,
                                          extra=[("Emoji", f"{e} (`{eid}`)"), ("Name", f"{old[eid].name} → {e.name}")])
            for eid, e in old.items():
                if eid not in new:
                    await self.server_log(guild, "server", "Emoji Deleted", audit=AA.emoji_delete, target_id=eid,
                                          extra=[("Name", f":{e.name}:"), ("ID", f"`{eid}`")])
        deleted = [e for eid, e in old.items() if eid not in new]
        if deleted and st is not None and st.on("anti_emoji_delete"):
            await self._structural_event(guild, st, "anti_emoji_delete", "emoji", len(deleted),
                                         AA.emoji_delete, deleted[0].id,
                                         "Emoji deleted", [("Emoji", ", ".join(f":{e.name}:" for e in deleted[:5]))])

    @commands.Cog.listener()
    async def on_guild_stickers_update(self, guild: discord.Guild, before: tuple[discord.GuildSticker, ...],
                                       after: tuple[discord.GuildSticker, ...]) -> None:
        if not self._ready:
            return
        st = self.store.peek(guild.id)
        old, new = {s_.id: s_ for s_ in before}, {s_.id: s_ for s_ in after}
        if self.watch(guild, "server") is not None:
            for sid, s_ in new.items():
                if sid not in old:
                    await self.server_log(guild, "server", "Sticker Created", audit=AA.sticker_create, target_id=sid,
                                          extra=[("Sticker", f"{s_.name} (`{sid}`)")])
                elif old[sid].name != s_.name:
                    await self.server_log(guild, "server", "Sticker Renamed", audit=AA.sticker_update, target_id=sid,
                                          extra=[("Name", f"{old[sid].name} → {s_.name}"), ("ID", f"`{sid}`")])
            for sid, s_ in old.items():
                if sid not in new:
                    await self.server_log(guild, "server", "Sticker Deleted", audit=AA.sticker_delete, target_id=sid,
                                          extra=[("Name", s_.name), ("ID", f"`{sid}`")])
        deleted = [s_ for sid, s_ in old.items() if sid not in new]
        if deleted and st is not None and st.on("anti_sticker_delete"):
            await self._structural_event(guild, st, "anti_sticker_delete", "sticker", len(deleted),
                                         AA.sticker_delete, deleted[0].id, "Sticker deleted",
                                         [("Sticker", ", ".join(s_.name for s_ in deleted[:5]))])

    # ------------------------------------------------- structural detectors
    async def _structural_event(self, guild: discord.Guild, st: GuildState, key: str, bucket: str,
                                amount: int, action: AA, target_id: int | None, title: str,
                                fields: list[tuple[str, str]], *, consume: bool = True,
                                actor_id: int | None = None) -> None:
        """Count structural events per executor and punish once that executor crosses the threshold."""
        s = st.settings(key)
        if actor_id:  # the gateway event already says who did it
            actor = guild.get_member(actor_id) or discord.Object(actor_id)
        else:
            entry = await self.find_audit(guild, action, target_id, retries=1, consume=consume)
            actor = self._entry_actor(guild, entry)
        if actor is not None and self.is_trusted_actor(st, guild, actor):
            return
        window = (guild.id, actor.id if actor else None)
        count = 0
        for _ in range(max(1, amount)):
            count = self.struct.hit(bucket, window, s["interval"])
        instant = key in BOT_INSTANT_BAN and await self._rogue_bot(st, guild, actor) is not None
        if count < s["threshold"] and not instant:
            return
        self.struct.reset(bucket, window)
        full = [*fields, ("Events in window", f"{count} / {s['interval']}s")]
        if actor is None:
            self.emit(guild, st, LogEntry("security", f"{title} (executor unknown)", extra=full,
                                          reason="Audit log gave no reliable executor; no punishment applied"))
            await self.raise_incident(guild, st, title=f"{title} (executor unknown)", category="security",
                                      detector=key, target=discord.Object(target_id) if target_id else None,
                                      source="structural monitor", action="log", details=dict(full), bump_risk=False)
            return
        await self.violate(guild, st, key, guild.get_member(actor.id) or actor,
                           reason=f"{count} {title.lower()} event(s) within {s['interval']}s", fields=full)

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite) -> None:
        g = self.bot.get_guild(invite.guild.id) if invite.guild else None
        if not self._ready or g is None:
            return
        await self.server_log(g, "server", "Invite Created", executor=invite.inviter.id if invite.inviter else None,
                              extra=[("Code", f"`{invite.code}`"), ("Channel", self._v(invite.channel)),
                                     ("Max uses", str(invite.max_uses or "unlimited")),
                                     ("Expires", f"{invite.max_age}s" if invite.max_age else "never")])
        st = self.store.peek(g.id)
        if st is not None and st.on("anti_invite_abuse") and invite.inviter is not None:
            await self._structural_event(g, st, "anti_invite_abuse", "invite", 1, AA.invite_create, None,
                                         "Invite created", [("Code", f"`{invite.code}`"),
                                                            ("Channel", self._v(invite.channel))],
                                         consume=False, actor_id=invite.inviter.id)

    @commands.Cog.listener()
    async def on_invite_delete(self, invite: discord.Invite) -> None:
        g = self.bot.get_guild(invite.guild.id) if invite.guild else None
        if not self._ready or g is None:
            return
        await self.server_log(g, "server", "Invite Deleted", audit=AA.invite_delete,
                              extra=[("Code", f"`{invite.code}`"), ("Channel", self._v(invite.channel))])

    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread) -> None:
        if not self._ready:
            return
        await self.server_log(thread.guild, "channel", "Thread Created", executor=thread.owner_id,
                              channel_id=thread.id, stat="channel_events",
                              extra=[("Name", thread.name), ("Parent", self._v(thread.parent))])
        st = self.store.peek(thread.guild.id)
        if st is not None and st.on("anti_thread_abuse") and thread.owner_id:
            await self._structural_event(thread.guild, st, "anti_thread_abuse", "thread", 1, AA.thread_create,
                                         thread.id, "Thread created",
                                         [("Thread", f"#{thread.name}"), ("Parent", self._v(thread.parent))],
                                         consume=False, actor_id=thread.owner_id)

    @commands.Cog.listener()
    async def on_thread_delete(self, thread: discord.Thread) -> None:
        if not self._ready:
            return
        await self.server_log(thread.guild, "channel", "Thread Deleted", audit=AA.thread_delete, target_id=thread.id,
                              stat="channel_events",
                              extra=[("Name", thread.name), ("Parent", self._v(thread.parent))])
        st = self.store.peek(thread.guild.id)
        if st is not None and st.on("anti_thread_abuse"):
            await self._structural_event(thread.guild, st, "anti_thread_abuse", "thread", 1, AA.thread_delete,
                                         thread.id, "Thread deleted",
                                         [("Thread", f"#{thread.name}"), ("Parent", self._v(thread.parent))])

    @commands.Cog.listener()
    async def on_thread_update(self, before: discord.Thread, after: discord.Thread) -> None:
        if not self._ready or self.watch(after.guild, "channel") is None:
            return
        ch: list[tuple[str, str]] = [("Thread", f"<#{after.id}>")]
        for attr, label in (("name", "Name"), ("archived", "Archived"), ("locked", "Locked"),
                            ("slowmode_delay", "Slowmode")):
            a, b = getattr(before, attr), getattr(after, attr)
            if a != b:
                ch.append((label, f"{a} → {b}"))
        if len(ch) == 1:
            return
        await self.server_log(after.guild, "channel", "Thread Updated", audit=AA.thread_update, target_id=after.id,
                              channel_id=after.id, stat="channel_events", extra=ch)

    @commands.Cog.listener()
    async def on_scheduled_event_create(self, event: discord.ScheduledEvent) -> None:
        if not self._ready:
            return
        await self.server_log(event.guild, "server", "Event Created", executor=event.creator_id,
                              extra=[("Name", event.name), ("Starts", f"<t:{int(event.start_time.timestamp())}:F>")])
        st = self.store.peek(event.guild.id)
        if st is not None and st.on("anti_event_abuse"):
            await self._structural_event(event.guild, st, "anti_event_abuse", "event", 1, AA.scheduled_event_create,
                                         event.id, "Event created", [("Event", event.name)], consume=False,
                                         actor_id=event.creator_id)

    @commands.Cog.listener()
    async def on_scheduled_event_delete(self, event: discord.ScheduledEvent) -> None:
        if not self._ready:
            return
        await self.server_log(event.guild, "server", "Event Deleted", audit=AA.scheduled_event_delete,
                              target_id=event.id, extra=[("Name", event.name)])
        st = self.store.peek(event.guild.id)
        if st is not None and st.on("anti_event_abuse"):
            await self._structural_event(event.guild, st, "anti_event_abuse", "event", 1, AA.scheduled_event_delete,
                                         event.id, "Event deleted", [("Event", event.name)])

    @commands.Cog.listener()
    async def on_scheduled_event_update(self, before: discord.ScheduledEvent, after: discord.ScheduledEvent) -> None:
        if not self._ready or self.watch(after.guild, "server") is None:
            return
        ch: list[tuple[str, str]] = [("Event", f"{after.name} (`{after.id}`)")]
        for attr, label in (("name", "Name"), ("description", "Description"), ("status", "Status"),
                            ("location", "Location")):
            a, b = getattr(before, attr, None), getattr(after, attr, None)
            if a != b:
                ch.append((label, f"{self._v(a)} → {self._v(b)}"))
        if before.start_time != after.start_time:
            ch.append(("Start", f"<t:{int(before.start_time.timestamp())}:f> → <t:{int(after.start_time.timestamp())}:f>"))
        if len(ch) == 1:
            return
        await self.server_log(after.guild, "server", "Event Updated", audit=AA.scheduled_event_update,
                              target_id=after.id, extra=ch)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AutoMod(bot))