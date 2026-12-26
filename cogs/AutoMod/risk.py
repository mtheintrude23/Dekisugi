"""Behavioral risk scoring, adaptive anti-raid thresholds and cross-event correlation.

The risk engine is intentionally *advisory*: it raises scores, records history and
produces correlation incidents. It never punishes on its own — the cog decides
whether a threshold crossing should trigger an action, so a single weak signal can
never escalate to a punishment.
"""
from __future__ import annotations

import collections
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from .config import SEVERITY_RANK, GuildState, module_severity
from .database import Database

log = logging.getLogger("automod.risk")

MAX_SCORE = 100


@dataclass
class RiskState:
    score: int = 0
    reasons: collections.deque = field(default_factory=lambda: collections.deque(maxlen=12))
    updated_at: float = 0.0

    def snapshot(self) -> dict[str, Any]:
        return {"score": self.score, "reasons": list(self.reasons)}


class RiskEngine:
    """Per-guild, per-user behavioural score with time decay and persisted history."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._cache: dict[tuple[int, int], RiskState] = {}
        self._loaded: set[int] = set()

    # ------------------------------------------------------------- loading
    async def load_guild(self, guild_id: int) -> None:
        if guild_id in self._loaded:
            return
        self._loaded.add(guild_id)
        try:
            rows = await self.db.fetchall(
                "SELECT user_id, score, reasons, updated_at FROM risk_scores WHERE guild_id=?", (guild_id,))
        except Exception:  # noqa: BLE001
            log.exception("Could not load risk scores for guild %s", guild_id)
            return
        now = time.time()
        for r in rows:
            st = RiskState(score=int(r["score"] or 0), updated_at=float(r["updated_at"] or now))
            try:
                for item in json.loads(r["reasons"] or "[]")[-12:]:
                    st.reasons.append(item)
            except (TypeError, ValueError):
                pass
            self._cache[(guild_id, r["user_id"])] = st

    # ---------------------------------------------------------------- core
    def _get(self, guild_id: int, user_id: int) -> RiskState:
        st = self._cache.get((guild_id, user_id))
        if st is None:
            st = self._cache[(guild_id, user_id)] = RiskState(updated_at=time.time())
        return st

    @staticmethod
    def _decay(st: RiskState, per_hour: int, now: float) -> None:
        if per_hour <= 0 or st.updated_at <= 0:
            return
        hours = int((now - st.updated_at) // 3600)
        if hours >= 1:
            st.score = max(0, st.score - hours * per_hour)
            st.updated_at += hours * 3600  # keep the unfinished hour so frequent reads still decay

    async def add(self, guild_id: int, user_id: int, delta: int, reason: str, *,
                  per_hour: int = 2) -> int:
        """Add (or subtract) risk points and persist a history row. Returns the new score."""
        if not delta:
            return self._get(guild_id, user_id).score
        st = self._get(guild_id, user_id)
        now = time.time()
        self._decay(st, per_hour, now)
        st.score = max(0, min(MAX_SCORE, st.score + int(delta)))
        st.updated_at = now
        st.reasons.append(f"{int(time.time())}|{delta:+d}|{reason[:120]}")
        try:
            await self.db.transaction([
                ("INSERT INTO risk_scores (guild_id, user_id, score, reasons, updated_at) VALUES (?,?,?,?,?) "
                 "ON CONFLICT(guild_id, user_id) DO UPDATE SET score=excluded.score, "
                 "reasons=excluded.reasons, updated_at=excluded.updated_at",
                 (guild_id, user_id, st.score, json.dumps(list(st.reasons)), int(now))),
                ("INSERT INTO risk_history (guild_id, user_id, ts, delta, score, reason) VALUES (?,?,?,?,?,?)",
                 (guild_id, user_id, int(now), int(delta), st.score, reason[:200])),
            ])
        except Exception:  # noqa: BLE001
            log.exception("Could not persist risk score for %s/%s", guild_id, user_id)
        return st.score

    def score_of(self, guild_id: int, user_id: int, per_hour: int = 2) -> int:
        st = self._cache.get((guild_id, user_id))
        if st is None:
            return 0
        self._decay(st, per_hour, time.time())
        return st.score

    def reasons_of(self, guild_id: int, user_id: int) -> list[str]:
        st = self._cache.get((guild_id, user_id))
        return list(st.reasons) if st else []

    async def history(self, guild_id: int, user_id: int, limit: int = 10) -> list[Any]:
        return await self.db.fetchall(
            "SELECT ts, delta, score, reason FROM risk_history WHERE guild_id=? AND user_id=? "
            "ORDER BY ts DESC, id DESC LIMIT ?", (guild_id, user_id, limit))

    async def leaderboard(self, guild_id: int, limit: int = 8, per_hour: int = 2) -> list[tuple[int, int]]:
        """Live ranking of the highest scores held in memory (already decayed)."""
        now = time.time()
        rows: list[tuple[int, int]] = []
        for (gid, uid), st in self._cache.items():
            if gid != guild_id:
                continue
            hours = (now - st.updated_at) / 3600
            score = max(0, st.score - int(hours) * per_hour) if hours >= 1 else st.score
            if score > 0:
                rows.append((uid, score))
        rows.sort(key=lambda x: -x[1])
        return rows[:limit]

    def weight_for(self, st: GuildState, detector: str | None, base: int = 1) -> int:
        """Severity weight from the guild's configurable risk weights."""
        weights = st.x("risk_weights") or {}
        sev = module_severity(detector) if detector else "medium"
        try:
            w = int(weights.get(sev, {"low": 4, "medium": 10, "high": 20, "critical": 35}.get(sev, 10)))
        except (TypeError, ValueError):
            w = 10
        return max(1, w * max(1, base))

    async def prune(self, guild_id: int, keep_days: int = 30) -> None:
        cutoff = int(time.time()) - keep_days * 86400
        await self.db.execute("DELETE FROM risk_history WHERE guild_id=? AND ts<?", (guild_id, cutoff))
        await self.db.execute("DELETE FROM risk_scores WHERE guild_id=? AND updated_at<?", (guild_id, cutoff))
        for key in [k for k, v in self._cache.items() if k[0] == guild_id and v.updated_at < cutoff]:
            del self._cache[key]


# ---------------------------------------------------------------------------
# Adaptive anti-raid thresholds
# ---------------------------------------------------------------------------
class AdaptiveRaid:
    """Tracks join rates and lowers/raises the trigger point with server activity.

    A server that normally sees 0 joins/hour is far more sensitive than one that
    always sees 40. The effective threshold is clamped so it can never drop below
    2 joins or rise above the configured maximum.
    """

    def __init__(self) -> None:
        self.baseline: dict[int, float] = {}          # guild -> joins per hour (EWMA)
        self.hour_buckets: dict[int, collections.deque] = {}  # guild -> (ts, count)
        self.last_threshold: dict[int, int] = {}

    def observe(self, guild_id: int, joins: int = 1) -> None:
        now = time.time()
        dq = self.hour_buckets.setdefault(guild_id, collections.deque(maxlen=48))
        if dq and now - dq[-1][0] < 300:
            ts, n = dq.pop()
            dq.append((ts, n + joins))
        else:
            dq.append((now, joins))
        # Baseline = joins per hour over *finished* buckets only, so an ongoing raid
        # cannot raise its own trigger point.
        finished = [(ts, n) for ts, n in list(dq)[:-1] if now - ts <= 6 * 3600]
        if finished:
            span_hours = max(1.0, (now - finished[0][0]) / 3600)
            self.baseline[guild_id] = sum(n for _, n in finished) / span_hours

    def threshold(self, guild_id: int, configured: int, sensitivity: int = 50) -> int:
        """Effective join threshold: lower when quiet, higher during normal busy periods."""
        base = self.baseline.get(guild_id, 0.0)
        # sensitivity 0..100 -> factor 1.6 .. 0.5
        factor = 1.6 - (max(0, min(100, sensitivity)) / 100) * 1.1
        busy = base / 360.0  # normal joins per 10s
        effective = int(round((configured * factor) + busy * 1.5))
        effective = max(2, min(configured * 3, effective))
        self.last_threshold[guild_id] = effective
        return effective

    def prune(self, max_age: float = 6 * 3600) -> None:
        now = time.time()
        for gid in list(self.hour_buckets):
            dq = self.hour_buckets[gid]
            while dq and now - dq[0][0] > max_age:
                dq.popleft()
            if not dq:
                del self.hour_buckets[gid]


# ---------------------------------------------------------------------------
# Cross-event correlation
# ---------------------------------------------------------------------------
@dataclass
class Signal:
    detector: str
    ts: float
    detail: str
    severity: str


class Correlation:
    """Groups related suspicious events from the same actor inside a short window.

    Two or more distinct detectors firing for one actor within the window is a much
    stronger indicator than repeats of a single detector (which the detector's own
    threshold already covers).
    """

    WINDOW = 300.0  # seconds

    def __init__(self) -> None:
        self.signals: dict[tuple[int, int], collections.deque] = {}

    def record(self, guild_id: int, actor_id: int, detector: str, detail: str, severity: str) -> list[Signal]:
        now = time.time()
        dq = self.signals.setdefault((guild_id, actor_id), collections.deque(maxlen=40))
        dq.append(Signal(detector, now, detail, severity))
        while dq and now - dq[0].ts > self.WINDOW:
            dq.popleft()
        return list(dq)

    def distinct(self, guild_id: int, actor_id: int) -> list[Signal]:
        now = time.time()
        dq = self.signals.get((guild_id, actor_id), collections.deque())
        seen: dict[str, Signal] = {}
        for s in dq:
            if now - s.ts <= self.WINDOW and s.detector not in seen:
                seen[s.detector] = s
        return list(seen.values())

    def clear(self, guild_id: int, actor_id: int) -> None:
        self.signals.pop((guild_id, actor_id), None)

    def prune(self, max_age: float = 900.0) -> None:
        now = time.time()
        for key in list(self.signals):
            dq = self.signals[key]
            while dq and now - dq[0].ts > max_age:
                dq.popleft()
            if not dq:
                del self.signals[key]


def combined_severity(signals: list[Signal]) -> str:
    """Correlation of 3+ distinct detectors escalates one step beyond the worst signal."""
    if not signals:
        return "low"
    worst = max(signals, key=lambda s: SEVERITY_RANK.get(s.severity, 0)).severity
    rank = SEVERITY_RANK.get(worst, 2)
    if len(signals) >= 3 and rank < 4:
        rank += 1
    return {1: "low", 2: "medium", 3: "high", 4: "critical"}[max(1, min(4, rank))]
