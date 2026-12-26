from __future__ import annotations

import datetime as dt
from collections import defaultdict

from .database import Database

UPSERT = (
    "INSERT INTO monitoring_statistics (guild_id, day, metric, value) VALUES (?,?,?,?) "
    "ON CONFLICT(guild_id, day, metric) DO UPDATE SET value = value + excluded.value"
)


def today_key() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def day_key(offset: int) -> str:
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=offset)).strftime("%Y-%m-%d")


def start_of_today_ts() -> int:
    now = dt.datetime.now(dt.timezone.utc)
    return int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


class Stats:
    """Counters are batched in RAM and flushed to SQLite periodically (no query per event)."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.pending: dict[tuple[int, str, str], int] = defaultdict(int)

    def incr(self, guild_id: int, metric: str, n: int = 1) -> None:
        self.pending[(guild_id, today_key(), metric)] += n

    async def flush(self) -> None:
        if self.pending:
            snapshot, self.pending = self.pending, defaultdict(int)
            try:
                await self.db.transaction([(UPSERT, (g, d, m, v)) for (g, d, m), v in snapshot.items()])
            except Exception:
                for k, v in snapshot.items():  # put back, retry next tick
                    self.pending[k] += v
                raise
        await self.db.flush()

    async def day(self, guild_id: int, day: str | None = None) -> dict[str, int]:
        day = day or today_key()
        rows = await self.db.fetchall(
            "SELECT metric, value FROM monitoring_statistics WHERE guild_id=? AND day=?", (guild_id, day))
        out = {r["metric"]: r["value"] for r in rows}
        for (g, d, m), v in self.pending.items():
            if g == guild_id and d == day:
                out[m] = out.get(m, 0) + v
        return out

    async def range(self, guild_id: int, days: int = 7) -> dict[str, int]:
        since = day_key(days - 1)
        rows = await self.db.fetchall(
            "SELECT metric, SUM(value) AS v FROM monitoring_statistics WHERE guild_id=? AND day>=? GROUP BY metric",
            (guild_id, since))
        out = {r["metric"]: r["v"] for r in rows}
        for (g, d, m), v in self.pending.items():
            if g == guild_id and d >= since:
                out[m] = out.get(m, 0) + v
        return out

    async def cleanup(self, keep_days: int = 90) -> None:
        await self.db.execute("DELETE FROM monitoring_statistics WHERE day < ?", (day_key(keep_days),))
