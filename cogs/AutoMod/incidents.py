"""Security incident management: records, timelines, search and report rendering.

Every incident is one row in ``security_incidents`` plus N rows in
``incident_timeline``. Incidents are created by the detectors (through the cog)
and never by the UI, so the write path stays single-source.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

import discord

from .config import SEVERITIES, SEVERITY_EMOJI, SEVERITY_RANK, module_severity
from .database import Database

log = logging.getLogger("automod.incidents")

CATEGORY_LABELS = {
    "message": "Message Abuse",
    "member": "Member / Join Abuse",
    "security": "Server Structure Abuse",
    "bot": "Bot Security",
    "raid": "Raid",
    "risk": "Risk Threshold",
    "correlation": "Correlated Activity",
    "config": "Configuration Weakness",
    "permission": "Permission Exposure",
    "quarantine": "Quarantine Violation",
}
STATUSES = ("open", "acknowledged", "resolved")


@dataclass
class Incident:
    id: int
    guild_id: int
    ts: int
    category: str
    detector: str | None
    severity: str
    risk_score: int
    actor_id: int | None
    target_id: int | None
    channel_id: int | None
    action: str | None
    result: str | None
    source: str | None
    status: str
    title: str
    details: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row) -> "Incident":
        try:
            details = json.loads(row["details"]) if row["details"] else {}
        except (TypeError, ValueError):
            details = {}
        return cls(
            id=row["id"], guild_id=row["guild_id"], ts=row["ts"], category=row["category"],
            detector=row["detector"], severity=row["severity"], risk_score=row["risk_score"],
            actor_id=row["actor_id"], target_id=row["target_id"], channel_id=row["channel_id"],
            action=row["action"], result=row["result"], source=row["source"], status=row["status"],
            title=row["title"], details=details if isinstance(details, dict) else {"detail": details},
        )

    @property
    def emoji(self) -> str:
        return SEVERITY_EMOJI.get(self.severity, "🟡")

    @property
    def label(self) -> str:
        return CATEGORY_LABELS.get(self.category, self.category.title())


class IncidentStore:
    """Thin data-access layer over the incident tables (no discord API calls)."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # ---------------------------------------------------------------- write
    async def create(
        self,
        guild_id: int,
        *,
        title: str,
        category: str = "security",
        detector: str | None = None,
        severity: str | None = None,
        risk_score: int = 0,
        actor_id: int | None = None,
        target_id: int | None = None,
        channel_id: int | None = None,
        action: str | None = None,
        result: str | None = None,
        source: str | None = None,
        details: dict[str, Any] | None = None,
        timeline: Iterable[tuple[str, int | None, int | None, str | None]] = (),
    ) -> int | None:
        sev = severity or (module_severity(detector) if detector else "medium")
        if sev not in SEVERITIES:
            sev = "medium"
        now = int(time.time())
        try:
            incident_id = await self.db.insert(
                "INSERT INTO security_incidents (guild_id, ts, category, detector, severity, risk_score, actor_id, "
                "target_id, channel_id, action, result, source, status, title, details, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (guild_id, now, category, detector, sev, int(risk_score), actor_id, target_id, channel_id,
                 action, result, source, "open", title[:300], json.dumps(details or {}, default=str), now),
            )
            if not incident_id:
                return None
            # ``timeline`` items are (event, actor_id, target_id, detail); the detected
            # entry is always first and shares the incident timestamp.
            entries = [("detected", actor_id, target_id, f"{title} ({sev})"), *timeline]
            if action:
                entries.append(("response", None, target_id, f"{action}: {result}" if result else action))
            await self.db.transaction([
                ("INSERT INTO incident_timeline (guild_id, incident_id, ts, event, actor_id, target_id, detail) "
                 "VALUES (?,?,?,?,?,?,?)",
                 (guild_id, incident_id, now, str(event)[:60], actor, tgt, (detail or "")[:500]))
                for event, actor, tgt, detail in entries
            ])
            return incident_id
        except Exception:  # noqa: BLE001 - incident logging must never break detection
            log.exception("Could not record incident %s in guild %s", title, guild_id)
            return None

    async def add_event(self, guild_id: int, incident_id: int, event: str, *, actor_id: int | None = None,
                        target_id: int | None = None, detail: str | None = None) -> None:
        try:
            await self.db.execute(
                "INSERT INTO incident_timeline (guild_id, incident_id, ts, event, actor_id, target_id, detail) "
                "VALUES (?,?,?,?,?,?,?)",
                (guild_id, incident_id, int(time.time()), event[:60], actor_id, target_id, (detail or "")[:500]),
            )
            await self.db.execute("UPDATE security_incidents SET updated_at=? WHERE id=?",
                                  (int(time.time()), incident_id))
        except Exception:  # noqa: BLE001
            log.exception("Could not append timeline event to incident %s", incident_id)

    async def set_status(self, guild_id: int, incident_id: int, status: str, *, actor_id: int | None = None) -> None:
        if status not in STATUSES:
            return
        await self.db.execute("UPDATE security_incidents SET status=?, updated_at=? WHERE guild_id=? AND id=?",
                              (status, int(time.time()), guild_id, incident_id))
        await self.add_event(guild_id, incident_id, f"status:{status}", actor_id=actor_id,
                             detail=f"Marked as {status}")

    async def bump_risk(self, guild_id: int, incident_id: int, score: int) -> None:
        await self.db.execute("UPDATE security_incidents SET risk_score=? WHERE guild_id=? AND id=?",
                              (int(score), guild_id, incident_id))

    # ----------------------------------------------------------------- read
    async def get(self, guild_id: int, incident_id: int) -> Incident | None:
        row = await self.db.fetchone("SELECT * FROM security_incidents WHERE guild_id=? AND id=?",
                                     (guild_id, incident_id))
        return Incident.from_row(row) if row else None

    async def timeline(self, guild_id: int, incident_id: int, limit: int = 25) -> list[Any]:
        return await self.db.fetchall(
            "SELECT * FROM incident_timeline WHERE guild_id=? AND incident_id=? ORDER BY ts, id LIMIT ?",
            (guild_id, incident_id, limit))

    async def search(
        self,
        guild_id: int,
        *,
        page: int = 0,
        per_page: int = 5,
        severity: str | None = None,
        category: str | None = None,
        status: str | None = None,
        query: str | None = None,
    ) -> tuple[list[Incident], int, int]:
        where = ["guild_id=?"]
        params: list[Any] = [guild_id]
        if severity and severity in SEVERITIES:
            where.append("severity=?")
            params.append(severity)
        if category and category in CATEGORY_LABELS:
            where.append("category=?")
            params.append(category)
        if status and status in STATUSES:
            where.append("status=?")
            params.append(status)
        if query:
            text = f"%{query.strip()[:80]}%"
            where.append("(title LIKE ? OR detector LIKE ? OR details LIKE ? OR CAST(actor_id AS TEXT) LIKE ?)")
            params += [text, text, text, text]
        clause = " AND ".join(where)
        row = await self.db.fetchone(f"SELECT COUNT(*) AS n FROM security_incidents WHERE {clause}", tuple(params))
        total = row["n"] if row else 0
        pages = max(1, -(-total // per_page))
        page = max(0, min(page, pages - 1))
        rows = await self.db.fetchall(
            f"SELECT * FROM security_incidents WHERE {clause} ORDER BY ts DESC, id DESC LIMIT ? OFFSET ?",
            tuple(params) + (per_page, page * per_page))
        return [Incident.from_row(r) for r in rows], total, pages

    async def counts(self, guild_id: int, since: int = 0) -> dict[str, int]:
        out = {s: 0 for s in SEVERITIES}
        rows = await self.db.fetchall(
            "SELECT severity, COUNT(*) AS n FROM security_incidents WHERE guild_id=? AND ts>=? GROUP BY severity",
            (guild_id, since))
        for r in rows:
            if r["severity"] in out:
                out[r["severity"]] = r["n"]
        out["total"] = sum(out.values())
        return out

    async def open_count(self, guild_id: int) -> int:
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS n FROM security_incidents WHERE guild_id=? AND status='open'", (guild_id,))
        return row["n"] if row else 0

    async def recent(self, guild_id: int, limit: int = 5) -> list[Incident]:
        rows = await self.db.fetchall(
            "SELECT * FROM security_incidents WHERE guild_id=? ORDER BY ts DESC, id DESC LIMIT ?", (guild_id, limit))
        return [Incident.from_row(r) for r in rows]

    async def top_actors(self, guild_id: int, since: int, limit: int = 5) -> list[Any]:
        return await self.db.fetchall(
            "SELECT actor_id, COUNT(*) AS n, MAX(severity) AS sev FROM security_incidents "
            "WHERE guild_id=? AND ts>=? AND actor_id IS NOT NULL GROUP BY actor_id ORDER BY n DESC LIMIT ?",
            (guild_id, since, limit))

    async def by_detector(self, guild_id: int, since: int, limit: int = 8) -> list[Any]:
        return await self.db.fetchall(
            "SELECT detector, COUNT(*) AS n FROM security_incidents "
            "WHERE guild_id=? AND ts>=? AND detector IS NOT NULL GROUP BY detector ORDER BY n DESC LIMIT ?",
            (guild_id, since, limit))

    async def prune(self, guild_id: int, keep_days: int) -> int:
        cutoff = int(time.time()) - max(1, keep_days) * 86400
        await self.db.execute(
            "DELETE FROM incident_timeline WHERE incident_id IN "
            "(SELECT id FROM security_incidents WHERE guild_id=? AND ts<?)", (guild_id, cutoff))
        return await self.db.execute("DELETE FROM security_incidents WHERE guild_id=? AND ts<?", (guild_id, cutoff))


# ---------------------------------------------------------------------------
# Rendering helpers (Components V2 text, English only)
# ---------------------------------------------------------------------------
def _user(uid: int | None) -> str:
    return f"<@{uid}>" if uid else "unknown"


def render_incident(inc: Incident) -> str:
    lines = [
        f"### {inc.emoji} {inc.title}",
        f"**Incident:** `#{inc.id}` • **Severity:** {inc.severity.upper()} • **Risk:** {inc.risk_score}/100",
        f"**Category:** {inc.label} • **Detector:** `{inc.detector or 'n/a'}`",
        f"**Actor:** {_user(inc.actor_id)} • **Target:** {_user(inc.target_id)}",
    ]
    if inc.channel_id:
        lines.append(f"**Channel:** <#{inc.channel_id}>")
    if inc.action:
        lines.append(f"**Response:** `{inc.action}`" + (f" — {inc.result}" if inc.result else ""))
    if inc.source:
        lines.append(f"**Detection source:** {inc.source}")
    lines.append(f"**Status:** {inc.status.title()} • <t:{inc.ts}:f> (<t:{inc.ts}:R>)")
    for key, value in list(inc.details.items())[:6]:
        lines.append(f"**{str(key).replace('_', ' ').title()}:** {str(value)[:200]}")
    return "\n".join(lines)[:3800]


def render_timeline(events: list[Any]) -> str:
    if not events:
        return "*No timeline events recorded.*"
    icons = {"detected": "🔍", "response": "⚡", "risk": "📈", "note": "📝", "resolved": "✅",
             "acknowledged": "👁️", "status:resolved": "✅", "status:acknowledged": "👁️", "status:open": "🔄"}
    out = []
    for e in events:
        icon = icons.get(e["event"], "•")
        detail = f" — {e['detail'][:140]}" if e["detail"] else ""
        who = f" by <@{e['actor_id']}>" if e["actor_id"] else ""
        out.append(f"{icon} <t:{e['ts']}:t> **{e['event']}**{who}{detail}")
    return "\n".join(out)[:3500]


def render_report(guild: discord.Guild, incidents: list[Incident], counts: dict[str, int],
                  detectors: list[Any], actors: list[Any], days: int = 7) -> str:
    """Automatic incident report (text only, no embeds)."""
    total = counts.get("total", 0)
    crit = counts.get("critical", 0) + counts.get("high", 0)
    health = 100 - min(100, crit * 12 + (counts.get("medium", 0) * 3) + counts.get("low", 0))
    verdict = "STABLE" if health >= 80 else "ELEVATED" if health >= 55 else "AT RISK"
    lines = [
        f"## 🧾 Security Incident Report — {guild.name}",
        f"**Window:** last {days} day(s) • generated <t:{int(time.time())}:f>",
        f"**Posture:** {verdict} ({health}/100) • **Incidents:** {total}",
        f"**Severity split:** 🔴 {counts.get('critical', 0)} critical • 🟠 {counts.get('high', 0)} high • "
        f"🟡 {counts.get('medium', 0)} medium • 🟢 {counts.get('low', 0)} low",
    ]
    if detectors:
        lines.append("**Top detectors:** " + ", ".join(
            f"`{d['detector']}` ({d['n']})" for d in detectors[:6]))
    if actors:
        lines.append("**Most active actors:** " + ", ".join(
            f"<@{a['actor_id']}> ({a['n']})" for a in actors[:5]))
    lines.append("")
    if not incidents:
        lines.append("*No incidents recorded in this window.*")
    for inc in incidents[:8]:
        lines.append(f"{inc.emoji} `#{inc.id}` **{inc.title}** — {inc.severity} • "
                     f"{_user(inc.actor_id)} • <t:{inc.ts}:R>")
    if len(incidents) > 8:
        lines.append(f"-# … and {len(incidents) - 8} more")
    return "\n".join(lines)[:3900]


def render_simulation(result: dict[str, Any]) -> str:
    """Non-destructive attack simulation report."""
    lines = [
        "## 🧪 Attack Simulation Report (non-destructive)",
        f"**Scenario:** {result['scenario']}",
        f"**Verdict:** {result['verdict']} • **Coverage:** {result['coverage']}%",
        f"**Detectors that would fire:** {result['fired'] or 'none'}",
        f"**Punishment path:** {result['path']}",
        "",
        "**Detector verdicts**",
    ]
    for name, ok, note in result["checks"]:
        lines.append(f"{'✅' if ok else '❌'} **{name}** — {note}")
    if result["gaps"]:
        lines += ["", "**Gaps found**"] + [f"• {g}" for g in result["gaps"]]
    lines.append("")
    lines.append("-# Nothing was created, deleted, punished or modified. This report only evaluates your configuration.")
    return "\n".join(lines)[:3900]


def worst_severity(sevs: Iterable[str]) -> str:
    best = "low"
    for s in sevs:
        if SEVERITY_RANK.get(s, 0) > SEVERITY_RANK.get(best, 0):
            best = s
    return best
