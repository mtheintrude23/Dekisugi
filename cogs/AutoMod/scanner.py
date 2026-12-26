"""Security configuration scanner + permission risk analyzer (read-only audits).

Produces a list of findings with severity and a 0-100 score so admins can see how
exposed the server is *right now*. Never changes anything.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import discord

from .botsecurity import CRITICAL_PERMS, BotSecurity, scan_guild_bots
from .config import MODULES, SEVERITY_RANK, GuildState


@dataclass
class Finding:
    title: str
    detail: str
    severity: str          # low | medium | high | critical
    fix: str = ""
    weight: int = 0

    @property
    def icon(self) -> str:
        return {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}.get(self.severity, "🟡")


@dataclass
class ScanReport:
    kind: str
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    ts: int = field(default_factory=lambda: int(time.time()))

    def add(self, f: Finding) -> None:
        self.findings.append(f)

    def finalize(self) -> "ScanReport":
        self.findings.sort(key=lambda f: -SEVERITY_RANK.get(f.severity, 0))
        penalty = sum(f.weight for f in self.findings)
        self.score = max(0, min(100, 100 - penalty))
        return self

    @property
    def worst(self) -> str:
        if not self.findings:
            return "low"
        return self.findings[0].severity

    def count(self, severity: str) -> int:
        return sum(1 for f in self.findings if f.severity == severity)


DANGEROUS_EVERYONE = ("administrator", "manage_guild", "manage_roles", "manage_channels", "ban_members",
                      "kick_members", "manage_webhooks", "manage_messages", "moderate_members",
                      "mention_everyone", "manage_threads")


# ---------------------------------------------------------------------------
# Security configuration scanner
# ---------------------------------------------------------------------------
async def scan_configuration(guild: discord.Guild, st: GuildState, cog=None) -> ScanReport:
    """Audit Discord settings + AutoMod configuration against known weaknesses."""
    rep = ScanReport("config")
    me = guild.me
    perms = me.guild_permissions

    # --- Discord-level settings -------------------------------------------
    if guild.verification_level < discord.VerificationLevel.medium:
        rep.add(Finding("Low verification level", "Anyone can join and message instantly. "
                        f"Current: {guild.verification_level}.", "high",
                        "Set Server Settings → Moderation → Verification Level to at least Medium.", 12))
    if guild.explicit_content_filter is discord.ContentFilter.disabled:
        rep.add(Finding("Explicit content filter disabled",
                        "Media content is not filtered for members without roles.", "medium",
                        "Enable the explicit content filter for all members.", 8))
    if guild.mfa_level is discord.MFALevel.disabled:
        rep.add(Finding("2FA not required for moderation",
                        "A compromised moderator account can nuke the server without a second factor.", "high",
                        "Server Settings → Safety Setup → Require 2FA for moderation actions.", 14))
    if guild.default_notifications is discord.NotificationLevel.all_messages:
        rep.add(Finding("Default notifications: all messages",
                        "New members can be pinged constantly, which helps raid spam.", "low",
                        "Set default notifications to 'Only @mentions'.", 3))

    everyone = guild.default_role
    exposed = [p for p in DANGEROUS_EVERYONE if getattr(everyone.permissions, p, False)]
    if exposed:
        rep.add(Finding("@everyone has dangerous permissions", ", ".join(exposed), "critical",
                        "Remove these permissions from @everyone and grant them via roles.", 25))

    # Channels where @everyone can post (raid surface)
    open_channels = [c for c in guild.text_channels
                     if c.permissions_for(everyone).send_messages and not c.is_nsfw()]
    if len(open_channels) > 25:
        rep.add(Finding("Many channels open to @everyone",
                        f"{len(open_channels)} text channels accept messages from everyone.", "medium",
                        "Restrict posting to a few channels; lock the rest.", 6))

    # Dangerous roles (non-managed roles holding administrator)
    admin_roles = [r for r in guild.roles if not r.is_default() and not r.managed and r.permissions.administrator]
    if len(admin_roles) > 3:
        rep.add(Finding("Too many administrator roles",
                        f"{len(admin_roles)} roles grant Administrator: "
                        + ", ".join(r.name for r in admin_roles[:6]), "high",
                        "Consolidate admin roles and remove Administrator where not required.", 12))
    for role in admin_roles[:10]:
        members = [m for m in role.members if not m.bot]
        if len(members) > 10:
            rep.add(Finding(f"Role '{role.name}' grants Administrator to {len(members)} members",
                            "A single compromised account can destroy the server.", "high",
                            f"Split {role.name} into a small admin role and a normal staff role.", 10))
            break

    # --- Bot exposure ------------------------------------------------------
    findings = scan_guild_bots(guild, st)
    risky = [f for f in findings if f.risk >= 45 and not BotSecurity.is_trusted(st, guild, f.bot_id)]
    if risky:
        rep.add(Finding("Untrusted bots with high permissions",
                        ", ".join(f"{f.name} ({f.risk})" for f in risky[:5]), "critical",
                        "Review these bots in Bot Security and remove unnecessary permissions.", 20))
    for f in findings:
        if "administrator" in f.perms and not BotSecurity.is_trusted(st, guild, f.bot_id):
            rep.add(Finding(f"Bot '{f.name}' has Administrator", "Untrusted bot with full control.", "high",
                            "Replace Administrator with the specific permissions it needs.", 12))
            break

    # --- Webhooks ----------------------------------------------------------
    try:
        hooks = await guild.webhooks()
        risky_hooks = [h for h in hooks if h.user is None or h.token]
        if len(risky_hooks) > 5:
            rep.add(Finding("Many webhooks", f"{len(risky_hooks)} webhooks can post without being a member.",
                            "medium", "Delete unused webhooks; they bypass AutoMod message checks.", 7))
    except (discord.Forbidden, discord.HTTPException):
        rep.add(Finding("Cannot audit webhooks", "Missing Manage Webhooks permission.", "low",
                        "Grant Manage Webhooks so the scanner can check webhooks.", 2))

    # --- Integrations ------------------------------------------------------
    try:
        integrations = await guild.integrations()
        if integrations:
            rep.add(Finding("Third-party integrations installed",
                            f"{len(integrations)} integrations can act on the server.", "medium",
                            "Review each integration's scope in Server Settings → Integrations.", 5))
    except (discord.Forbidden, discord.HTTPException):
        pass

    # --- AutoMod configuration --------------------------------------------
    if not st.enabled:
        rep.add(Finding("AutoMod is disabled", "No automatic moderation is running.", "critical",
                        "Open Detector Configuration and enable the modules you need.", 25))
    active = set(st.active("message")) | set(st.active("member")) | set(st.active("security"))
    critical_modules = {
        "anti_raid": "Raid protection", "anti_spam": "Spam protection", "anti_link": "Link filtering",
        "anti_mass_ban": "Mass ban protection", "anti_perm_changes": "Permission change protection",
        "anti_bot_join": "Bot join protection",
    }
    missing = [label for key, label in critical_modules.items() if key not in active]
    if missing:
        rep.add(Finding("Core protections disabled", ", ".join(missing), "high",
                        "Enable these detectors in Detector Configuration.", min(18, 4 * len(missing))))

    log_channel = st.log_channels.get("security", [None])[0]
    if not log_channel:
        rep.add(Finding("No security log channel", "Security events are only stored in the database.", "medium",
                        "Run automatic setup or pick a channel in Log Channels.", 8))
    else:
        ch = guild.get_channel(log_channel)
        if ch is None:
            rep.add(Finding("Security log channel deleted", "Events are no longer delivered.", "medium",
                            "Choose a new log channel.", 7))

    if not perms.view_audit_log:
        rep.add(Finding("Missing View Audit Log", "Executor identification is impossible without it.", "critical",
                        "Grant View Audit Log to the bot role.", 20))
    if not perms.manage_roles:
        rep.add(Finding("Missing Manage Roles", "Quarantine and role restoration will fail.", "high",
                        "Grant Manage Roles and move the bot role above the quarantine role.", 12))
    if not perms.ban_members:
        rep.add(Finding("Missing Ban Members", "Mass-ban protection cannot punish.", "medium",
                        "Grant Ban Members if you want automatic bans.", 5))

    if st.enabled_count() == 0:
        rep.add(Finding("All detectors are off", "The bot is running but not protecting anything.", "critical",
                        "Use Enable All in Detector Configuration.", 20))
    if not st.trusted_users and not st.trusted_roles:
        rep.add(Finding("No trusted users or roles", "Every staff action counts as untrusted activity.", "medium",
                        "Add your staff roles to Trusted Roles to avoid false positives.", 6))

    if cog is not None:
        try:
            bots_above = [r for r in guild.roles if r.managed and r.position > me.top_role.position]
            if bots_above:
                rep.add(Finding("Other bot roles above this bot",
                                ", ".join(r.name for r in bots_above[:4]), "medium",
                                "Move the security bot's role to the highest position.", 6))
        except Exception:  # noqa: BLE001
            pass

    if not rep.findings:
        rep.add(Finding("No weaknesses found", "Configuration matches the recommended baseline.", "low", "", 0))
    return rep.finalize()


# ---------------------------------------------------------------------------
# Permission risk analyzer
# ---------------------------------------------------------------------------
@dataclass
class MemberRisk:
    member_id: int
    label: str
    risk: int
    perms: list[str]


async def analyze_permissions(guild: discord.Guild, st: GuildState) -> tuple[ScanReport, list[MemberRisk]]:
    """Who can do damage? Combines role permissions, channel overwrites and bot risk."""
    rep = ScanReport("permission")
    people: list[MemberRisk] = []

    for member in guild.members:
        if member.bot:
            continue
        p = member.guild_permissions
        risk = 0
        found: list[str] = []
        for name, (weight, _reason) in CRITICAL_PERMS.items():
            if getattr(p, name, False):
                risk += weight
                found.append(name)
        if risk == 0:
            continue
        trusted = member.id in st.trusted_users or bool({r.id for r in member.roles} & st.trusted_roles)
        if not trusted:
            risk = min(100, int(risk * 1.15))
        people.append(MemberRisk(member.id, str(member), min(100, risk), found))

    people.sort(key=lambda m: -m.risk)
    dangerous = [m for m in people if m.risk >= 70]
    if dangerous:
        rep.add(Finding("Members with near-unlimited power",
                        ", ".join(f"<@{m.member_id}>" for m in dangerous[:6]), "high",
                        "Confirm these accounts need Administrator; enable 2FA for moderation.", 14))
    if guild.owner_id and not any(m.member_id == guild.owner_id for m in people):
        rep.add(Finding("Owner not in the risk list", "Owner permissions are implicit and cannot be limited.",
                        "low", "Keep the owner account secured with 2FA.", 0))

    admin_count = sum(1 for m in people if "administrator" in m.perms)
    if admin_count > 5:
        rep.add(Finding("Administrator spread widely",
                        f"{admin_count} members hold Administrator.", "high",
                        "Reduce the admin group to the minimum necessary.", 12))

    bots = scan_guild_bots(guild, st)
    for f in bots:
        if f.risk >= 70 and not BotSecurity.is_trusted(st, guild, f.bot_id):
            rep.add(Finding(f"Bot '{f.name}' is over-privileged", f"Risk {f.risk}/100: {f.top_perms}", "critical",
                            "Reduce its permissions to the minimum required.", 16))

    # channel overwrite analysis: @everyone with manage_messages somewhere
    bad_overwrites = []
    for ch in guild.channels:
        ow = ch.overwrites_for(guild.default_role)
        if ow.manage_messages or ow.manage_channels or ow.manage_webhooks:
            bad_overwrites.append(ch.name)
    if bad_overwrites:
        rep.add(Finding("Channel overwrites grant moderation to @everyone",
                        ", ".join(bad_overwrites[:6]), "high",
                        "Remove those overwrites; grant them through staff roles instead.", 12))

    if not rep.findings:
        rep.add(Finding("No permission exposure found", "Role and channel permissions look healthy.", "low", "", 0))
    return rep.finalize(), people


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def render_scan(rep: ScanReport, title: str, limit: int = 8) -> str:
    head = {
        "config": "## 🧩 Security Configuration Scanner",
        "permission": "## 🔑 Permission Risk Analyzer",
    }.get(rep.kind, f"## {title}")
    grade = "A" if rep.score >= 90 else "B" if rep.score >= 75 else "C" if rep.score >= 60 else "D" if rep.score >= 40 else "F"
    lines = [head,
             f"**Security score:** {rep.score}/100 (grade {grade}) • **Findings:** {len(rep.findings)}",
             f"🔴 {rep.count('critical')} critical • 🟠 {rep.count('high')} high • "
             f"🟡 {rep.count('medium')} medium • 🟢 {rep.count('low')} low",
             ""]
    for f in rep.findings[:limit]:
        lines.append(f"{f.icon} **{f.title}**")
        if f.detail:
            lines.append(f"-# {f.detail[:180]}")
        if f.fix:
            lines.append(f"-# ↳ {f.fix[:160]}")
    if len(rep.findings) > limit:
        lines.append(f"-# … {len(rep.findings) - limit} more finding(s)")
    lines.append(f"\n-# Scanned <t:{rep.ts}:R> • read-only, nothing was changed")
    return "\n".join(lines)[:3800]


def render_member_risks(people: list[MemberRisk], limit: int = 8) -> str:
    if not people:
        return "*No members hold elevated permissions.*"
    lines = []
    for m in people[:limit]:
        lines.append(f"{'🔴' if m.risk >= 70 else '🟠' if m.risk >= 45 else '🟡'} **{m.label}** — "
                     f"risk **{m.risk}** • `{', '.join(m.perms[:4])}`")
    if len(people) > limit:
        lines.append(f"-# … {len(people) - limit} more")
    return "\n".join(lines)[:3500]
