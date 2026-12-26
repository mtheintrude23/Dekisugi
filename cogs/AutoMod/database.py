from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import threading
from typing import Any, Iterable, Sequence

log = logging.getLogger("automod.db")

# --------------------------------------------------------------------------
# Migrations: every entry bumps PRAGMA user_version by one. Never edit an
# existing entry, only append new ones (non-destructive upgrades).
# --------------------------------------------------------------------------
MIGRATIONS: list[str] = [
    # v1 - base schema
    """
    CREATE TABLE IF NOT EXISTS guild_config (
        guild_id INTEGER PRIMARY KEY,
        enabled INTEGER NOT NULL DEFAULT 1,
        quarantine_role_id INTEGER,
        exempt_admins INTEGER NOT NULL DEFAULT 1,
        escalation TEXT,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS automod_modules (
        guild_id INTEGER NOT NULL,
        module TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (guild_id, module)
    );
    CREATE TABLE IF NOT EXISTS automod_settings (
        guild_id INTEGER NOT NULL,
        module TEXT NOT NULL,
        settings TEXT NOT NULL,
        PRIMARY KEY (guild_id, module)
    );
    CREATE TABLE IF NOT EXISTS trusted_users (
        guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
        PRIMARY KEY (guild_id, user_id)
    );
    CREATE TABLE IF NOT EXISTS trusted_roles (
        guild_id INTEGER NOT NULL, role_id INTEGER NOT NULL,
        PRIMARY KEY (guild_id, role_id)
    );
    CREATE TABLE IF NOT EXISTS exempt_channels (
        guild_id INTEGER NOT NULL, channel_id INTEGER NOT NULL,
        PRIMARY KEY (guild_id, channel_id)
    );
    CREATE TABLE IF NOT EXISTS exempt_roles (
        guild_id INTEGER NOT NULL, role_id INTEGER NOT NULL,
        PRIMARY KEY (guild_id, role_id)
    );
    CREATE TABLE IF NOT EXISTS exempt_members (
        guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
        PRIMARY KEY (guild_id, user_id)
    );
    CREATE TABLE IF NOT EXISTS blocked_words (
        guild_id INTEGER NOT NULL, word TEXT NOT NULL,
        PRIMARY KEY (guild_id, word)
    );
    CREATE TABLE IF NOT EXISTS moderation_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL,
        ts INTEGER NOT NULL,
        category TEXT NOT NULL,
        event TEXT NOT NULL,
        actor_id INTEGER,
        target_id INTEGER,
        channel_id INTEGER,
        message_id INTEGER,
        action TEXT,
        reason TEXT,
        violations INTEGER
    );
    CREATE TABLE IF NOT EXISTS violation_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        module TEXT NOT NULL,
        ts INTEGER NOT NULL,
        reason TEXT
    );
    CREATE TABLE IF NOT EXISTS monitoring_statistics (
        guild_id INTEGER NOT NULL,
        day TEXT NOT NULL,
        metric TEXT NOT NULL,
        value INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (guild_id, day, metric)
    );
    CREATE TABLE IF NOT EXISTS log_channels (
        guild_id INTEGER NOT NULL,
        category TEXT NOT NULL,
        channel_id INTEGER,
        enabled INTEGER NOT NULL DEFAULT 1,
        PRIMARY KEY (guild_id, category)
    );
    """,
    # v2 - indexes for history queries
    """
    CREATE INDEX IF NOT EXISTS idx_modlogs_guild_ts ON moderation_logs (guild_id, ts DESC);
    CREATE INDEX IF NOT EXISTS idx_modlogs_guild_action ON moderation_logs (guild_id, action);
    CREATE INDEX IF NOT EXISTS idx_viol_guild_user ON violation_history (guild_id, user_id, ts);
    CREATE INDEX IF NOT EXISTS idx_viol_guild_ts ON violation_history (guild_id, ts);
    CREATE INDEX IF NOT EXISTS idx_stats_guild_day ON monitoring_statistics (guild_id, day);
    """,
    # v3 - jail tables + stricter punishment ladder for existing servers
    """
    CREATE TABLE IF NOT EXISTS jail_config (
        guild_id INTEGER PRIMARY KEY, jail_channel_id INTEGER
    );
    CREATE TABLE IF NOT EXISTS jailed_members (
        guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, roles TEXT NOT NULL, ts INTEGER NOT NULL,
        PRIMARY KEY (guild_id, user_id)
    );
    UPDATE automod_settings SET settings = json_set(settings, '$.action', 'escalate')
        WHERE module IN ('anti_spam', 'anti_duplicate', 'anti_caps', 'anti_zalgo', 'anti_emoji', 'anti_mass_mention', 'anti_everyone', 'anti_invite', 'anti_link', 'anti_scam', 'anti_phishing', 'anti_attachments', 'anti_stickers', 'anti_char_flood', 'anti_blocked_words')
        AND json_extract(settings, '$.action') IN ('delete', 'warn', 'timeout');
    UPDATE guild_config SET escalation = '{"window_minutes": 1440, "steps": [{"action": "warn"}, {"action": "warn"}, {"action": "timeout", "minutes": 5}, {"action": "timeout", "minutes": 15}, {"action": "timeout", "minutes": 30}, {"action": "quarantine"}]}';
    """,
    # v4 - !whitelist command
    """
    CREATE TABLE IF NOT EXISTS whitelist (
        guild_id INTEGER NOT NULL, target_id INTEGER NOT NULL, PRIMARY KEY (guild_id, target_id)
    );
    """,
    # v5 - security suite: incidents, risk, scans, trusted bots, setup state, quarantine v2, snapshots
    """
    CREATE TABLE IF NOT EXISTS security_incidents (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL,
        ts INTEGER NOT NULL,
        category TEXT NOT NULL,
        detector TEXT,
        severity TEXT NOT NULL DEFAULT 'medium',
        risk_score INTEGER NOT NULL DEFAULT 0,
        actor_id INTEGER,
        target_id INTEGER,
        channel_id INTEGER,
        action TEXT,
        result TEXT,
        source TEXT,
        status TEXT NOT NULL DEFAULT 'open',
        title TEXT NOT NULL,
        details TEXT,
        updated_at INTEGER
    );
    CREATE INDEX IF NOT EXISTS idx_inc_guild_ts ON security_incidents (guild_id, ts DESC);
    CREATE INDEX IF NOT EXISTS idx_inc_guild_cat ON security_incidents (guild_id, category, ts DESC);
    CREATE INDEX IF NOT EXISTS idx_inc_actor ON security_incidents (guild_id, actor_id, ts DESC);

    CREATE TABLE IF NOT EXISTS incident_timeline (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL,
        incident_id INTEGER NOT NULL,
        ts INTEGER NOT NULL,
        event TEXT NOT NULL,
        actor_id INTEGER,
        target_id INTEGER,
        detail TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_timeline_inc ON incident_timeline (incident_id, ts);

    CREATE TABLE IF NOT EXISTS risk_scores (
        guild_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        score INTEGER NOT NULL DEFAULT 0,
        reasons TEXT,
        updated_at INTEGER NOT NULL,
        PRIMARY KEY (guild_id, user_id)
    );
    CREATE INDEX IF NOT EXISTS idx_risk_guild_score ON risk_scores (guild_id, score DESC);

    CREATE TABLE IF NOT EXISTS risk_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        ts INTEGER NOT NULL,
        delta INTEGER NOT NULL,
        score INTEGER NOT NULL,
        reason TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_riskhist_guild_user ON risk_history (guild_id, user_id, ts DESC);

    CREATE TABLE IF NOT EXISTS scan_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL,
        kind TEXT NOT NULL,
        ts INTEGER NOT NULL,
        score INTEGER NOT NULL DEFAULT 0,
        findings INTEGER NOT NULL DEFAULT 0,
        summary TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_scan_guild_kind ON scan_results (guild_id, kind, ts DESC);

    CREATE TABLE IF NOT EXISTS trusted_bots (
        guild_id INTEGER NOT NULL,
        bot_id INTEGER NOT NULL,
        added_by INTEGER,
        added_at INTEGER NOT NULL,
        note TEXT,
        PRIMARY KEY (guild_id, bot_id)
    );

    CREATE TABLE IF NOT EXISTS bot_activity (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL,
        bot_id INTEGER NOT NULL,
        ts INTEGER NOT NULL,
        kind TEXT NOT NULL,
        amount INTEGER NOT NULL DEFAULT 1,
        detail TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_botact_guild_bot ON bot_activity (guild_id, bot_id, ts DESC);

    CREATE TABLE IF NOT EXISTS setup_state (
        guild_id INTEGER PRIMARY KEY,
        status TEXT NOT NULL DEFAULT 'pending',
        step INTEGER NOT NULL DEFAULT 0,
        steps TEXT,
        resources TEXT,
        started_at INTEGER,
        updated_at INTEGER,
        attempts INTEGER NOT NULL DEFAULT 0,
        last_error TEXT
    );

    CREATE TABLE IF NOT EXISTS setup_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL,
        ts INTEGER NOT NULL,
        step INTEGER NOT NULL,
        name TEXT NOT NULL,
        status TEXT NOT NULL,
        detail TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_setuphist_guild ON setup_history (guild_id, ts DESC);

    CREATE TABLE IF NOT EXISTS quarantine_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        moderator_id INTEGER,
        reason TEXT,
        created_at INTEGER NOT NULL,
        expires_at INTEGER,
        previous_roles TEXT,
        status TEXT NOT NULL DEFAULT 'active',
        removed_by INTEGER,
        removed_at INTEGER,
        action_source TEXT,
        recovery TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_quar_guild_status ON quarantine_records (guild_id, status, created_at DESC);
    CREATE INDEX IF NOT EXISTS idx_quar_user ON quarantine_records (guild_id, user_id, status);

    CREATE TABLE IF NOT EXISTS quarantine_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        ts INTEGER NOT NULL,
        event TEXT NOT NULL,
        actor_id INTEGER,
        detail TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_quarhist_user ON quarantine_history (guild_id, user_id, ts DESC);

    CREATE TABLE IF NOT EXISTS security_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL,
        ts INTEGER NOT NULL,
        kind TEXT NOT NULL,
        data TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_snapshot_guild ON security_snapshots (guild_id, kind, ts DESC);

    CREATE TABLE IF NOT EXISTS guild_settings (
        guild_id INTEGER NOT NULL,
        key TEXT NOT NULL,
        value TEXT,
        PRIMARY KEY (guild_id, key)
    );
    """,
    # v6 - import legacy jail rows into quarantine_records, one active record per member
    """
    INSERT INTO quarantine_records (guild_id, user_id, reason, created_at, previous_roles, status, action_source)
        SELECT j.guild_id, j.user_id, 'Imported from the legacy jail', j.ts, j.roles, 'active', 'legacy'
        FROM jailed_members j WHERE NOT EXISTS (SELECT 1 FROM quarantine_records q
            WHERE q.guild_id = j.guild_id AND q.user_id = j.user_id AND q.status = 'active');
    UPDATE quarantine_records SET status = 'superseded' WHERE status = 'active' AND id NOT IN
        (SELECT MIN(id) FROM quarantine_records WHERE status = 'active' GROUP BY guild_id, user_id);
    CREATE UNIQUE INDEX IF NOT EXISTS idx_quar_one_active ON quarantine_records (guild_id, user_id)
        WHERE status = 'active';
    """,
]


class Database:
    """Thin async wrapper over sqlite3 (single connection, worker threads, write buffer)."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self._pending: list[tuple[str, Sequence[Any]]] = []
        self._pending_lock = threading.Lock()

    # ----------------------------------------------------------- lifecycle
    async def connect(self) -> None:
        await asyncio.to_thread(self._connect)

    def _connect(self) -> None:
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        self._conn = conn
        self._migrate()

    def _migrate(self) -> None:
        assert self._conn is not None
        current = self._conn.execute("PRAGMA user_version").fetchone()[0]
        for version in range(current, len(MIGRATIONS)):
            log.info("Migrating automod database to v%d", version + 1)
            # executescript() ignores the connection's transaction handling, so the script carries its own.
            try:
                self._conn.executescript(
                    f"BEGIN;\n{MIGRATIONS[version]}\nPRAGMA user_version = {version + 1};\nCOMMIT;")
            except Exception:
                self._conn.rollback()
                raise

    async def close(self) -> None:
        await self.flush()
        await asyncio.to_thread(self._close)

    def _close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    # ------------------------------------------------------------- queries
    def _exec(self, sql: str, params: Sequence[Any], mode: str) -> Any:
        assert self._conn is not None, "Database is not connected"
        with self._lock:
            cur = self._conn.execute(sql, params)
            if mode == "all":
                return cur.fetchall()
            if mode == "one":
                return cur.fetchone()
            self._conn.commit()
            return cur.lastrowid if mode == "insert" else cur.rowcount

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        return await asyncio.to_thread(self._exec, sql, params, "none")

    async def insert(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Run an INSERT and return the new row id (safe under concurrency)."""
        return await asyncio.to_thread(self._exec, sql, params, "insert")

    async def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        return await asyncio.to_thread(self._exec, sql, params, "all")

    async def fetchone(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        return await asyncio.to_thread(self._exec, sql, params, "one")

    def _batch(self, statements: Iterable[tuple[str, Sequence[Any]]]) -> None:
        assert self._conn is not None, "Database is not connected"
        with self._lock:
            try:
                for sql, params in statements:
                    self._conn.execute(sql, params)
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    async def transaction(self, statements: Iterable[tuple[str, Sequence[Any]]]) -> None:
        await asyncio.to_thread(self._batch, list(statements))

    # -------------------------------------------------------- write buffer
    def queue(self, sql: str, params: Sequence[Any] = ()) -> None:
        """Buffer a low-priority write (logs/stats). Flushed by the cog loop."""
        with self._pending_lock:
            self._pending.append((sql, params))

    async def flush(self) -> None:
        with self._pending_lock:
            batch, self._pending = self._pending, []
        if not batch or self._conn is None:
            return
        try:
            await asyncio.to_thread(self._batch, batch)
        except Exception:
            log.exception("Failed to flush %d buffered writes; re-queueing", len(batch))
            with self._pending_lock:
                self._pending = batch + self._pending
