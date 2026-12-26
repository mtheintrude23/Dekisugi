"""Tầng dữ liệu tiền tệ (SQLite). Đặt cạnh config.py / utils.py để import: `from wallet import Wallet`."""
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import aiosqlite

DB_PATH = os.getenv("ECONOMY_DB", "economy.db")

# ----- Cấu hình daily -----
VN = timezone(timedelta(hours=7))
RESET_HOURS = (7,)        # reset lúc 7h sáng giờ VN. Muốn reset mỗi 12h: (7, 19)
BASE_REWARD = 50          # tiền nhận cơ bản
STREAK_BONUS = 2          # cộng thêm mỗi mốc streak
MAX_STREAK_BONUS = 30     # streak tối đa được tính thưởng


@asynccontextmanager
async def _connect():
    async with aiosqlite.connect(DB_PATH, isolation_level=None) as db:  # autocommit, tự BEGIN khi cần
        await db.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            "user_id INTEGER PRIMARY KEY,"
            "cash INTEGER NOT NULL DEFAULT 0,"
            "streak INTEGER NOT NULL DEFAULT 0,"
            "last_daily INTEGER NOT NULL DEFAULT 0)"
        )
        await db.execute(
            "CREATE TABLE IF NOT EXISTS transactions ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "user_id INTEGER NOT NULL,"
            "delta INTEGER NOT NULL,"
            "balance_after INTEGER NOT NULL,"
            "reason TEXT NOT NULL,"
            "ts INTEGER NOT NULL)"
        )
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_tx_user ON transactions(user_id, id DESC)"
        )
        yield db


def period_info(now_ts: int) -> tuple[int, int, int]:
    """Trả về (đầu kỳ hiện tại, đầu kỳ trước, mốc reset kế tiếp) dạng unix timestamp."""
    now = datetime.fromtimestamp(now_ts, VN)
    resets = []
    for d in (-3, -2, -1, 0, 1):
        day = (now + timedelta(days=d)).date()
        for h in RESET_HOURS:
            resets.append(datetime(day.year, day.month, day.day, h, tzinfo=VN))
    resets.sort()
    past = [r for r in resets if r <= now]
    nxt = next(r for r in resets if r > now)
    return int(past[-1].timestamp()), int(past[-2].timestamp()), int(nxt.timestamp())


class Wallet:
    @staticmethod
    async def _ensure(db: aiosqlite.Connection, uid: int) -> None:
        await db.execute("INSERT OR IGNORE INTO users(user_id) VALUES (?)", (uid,))

    @staticmethod
    async def _log(db: aiosqlite.Connection, uid: int, delta: int, reason: str) -> int:
        """Ghi lịch sử giao dịch (gọi SAU khi đã cập nhật tiền). Trả về số dư hiện tại."""
        async with db.execute("SELECT cash FROM users WHERE user_id=?", (uid,)) as c:
            bal = (await c.fetchone())[0]
        if delta != 0:
            await db.execute(
                "INSERT INTO transactions(user_id, delta, balance_after, reason, ts) "
                "VALUES (?,?,?,?,?)",
                (uid, delta, bal, reason, int(time.time())),
            )
        return bal

    @classmethod
    async def balance(cls, uid: int) -> int:
        async with _connect() as db:
            await cls._ensure(db, uid)
            async with db.execute("SELECT cash FROM users WHERE user_id=?", (uid,)) as c:
                return (await c.fetchone())[0]

    @classmethod
    async def give(cls, uid: int, amount: int, reason: str = "Không rõ lý do") -> int:
        """Cộng tiền, trả về số dư mới."""
        async with _connect() as db:
            await cls._ensure(db, uid)
            await db.execute("UPDATE users SET cash = cash + ? WHERE user_id=?", (amount, uid))
            return await cls._log(db, uid, amount, reason)

    @classmethod
    async def take(cls, uid: int, amount: int, reason: str = "Không rõ lý do") -> bool:
        """Trừ tiền, trả False nếu không đủ."""
        async with _connect() as db:
            await cls._ensure(db, uid)
            cur = await db.execute(
                "UPDATE users SET cash = cash - ? WHERE user_id=? AND cash >= ?",
                (amount, uid, amount),
            )
            if cur.rowcount == 0:
                return False
            await cls._log(db, uid, -amount, reason)
            return True

    @classmethod
    async def set(cls, uid: int, amount: int, reason: str = "Admin đặt số dư") -> None:
        async with _connect() as db:
            await cls._ensure(db, uid)
            async with db.execute("SELECT cash FROM users WHERE user_id=?", (uid,)) as c:
                old = (await c.fetchone())[0]
            await db.execute("UPDATE users SET cash=? WHERE user_id=?", (amount, uid))
            await cls._log(db, uid, amount - old, reason)

    @classmethod
    async def transfer(cls, from_id: int, to_id: int, amount: int) -> bool:
        async with _connect() as db:
            await cls._ensure(db, from_id)
            await cls._ensure(db, to_id)
            await db.execute("BEGIN IMMEDIATE")
            cur = await db.execute(
                "UPDATE users SET cash = cash - ? WHERE user_id=? AND cash >= ?",
                (amount, from_id, amount),
            )
            if cur.rowcount == 0:
                await db.execute("ROLLBACK")
                return False
            await db.execute("UPDATE users SET cash = cash + ? WHERE user_id=?", (amount, to_id))
            await cls._log(db, from_id, -amount, f"Chuyển tiền cho <@{to_id}>")
            await cls._log(db, to_id, amount, f"Nhận tiền từ <@{from_id}>")
            await db.execute("COMMIT")
            return True

    @classmethod
    async def top(cls, limit: int = 10) -> list[tuple[int, int]]:
        async with _connect() as db:
            async with db.execute(
                "SELECT user_id, cash FROM users WHERE user_id != 0 AND cash > 0 "
                "ORDER BY cash DESC LIMIT ?",
                (limit,),
            ) as c:
                return await c.fetchall()

    @classmethod
    async def history(cls, uid: int, limit: int, offset: int = 0) -> list[tuple[int, int, str, int]]:
        """Trả về [(delta, balance_after, reason, ts)], mới nhất trước."""
        async with _connect() as db:
            async with db.execute(
                "SELECT delta, balance_after, reason, ts FROM transactions "
                "WHERE user_id=? ORDER BY id DESC LIMIT ? OFFSET ?",
                (uid, limit, offset),
            ) as c:
                return await c.fetchall()

    @classmethod
    async def history_count(cls, uid: int) -> int:
        async with _connect() as db:
            async with db.execute(
                "SELECT COUNT(*) FROM transactions WHERE user_id=?", (uid,)
            ) as c:
                return (await c.fetchone())[0]

    @classmethod
    async def claim_daily(cls, uid: int) -> tuple[bool, int, int, int]:
        """Trả về (thành công, tiền nhận, streak, mốc reset kế tiếp)."""
        now = int(time.time())
        cur_start, prev_start, nxt = period_info(now)
        async with _connect() as db:
            await cls._ensure(db, uid)
            await db.execute("BEGIN IMMEDIATE")
            async with db.execute(
                "SELECT streak, last_daily FROM users WHERE user_id=?", (uid,)
            ) as c:
                streak, last = await c.fetchone()
            if last >= cur_start:
                await db.execute("ROLLBACK")
                return False, 0, streak, nxt
            streak = streak + 1 if last >= prev_start and last > 0 else 1
            reward = BASE_REWARD + min(streak, MAX_STREAK_BONUS) * STREAK_BONUS
            await db.execute(
                "UPDATE users SET cash = cash + ?, streak=?, last_daily=? WHERE user_id=?",
                (reward, streak, now, uid),
            )
            await cls._log(db, uid, reward, f"Điểm danh hằng ngày (chuỗi {streak} ngày)")
            await db.execute("COMMIT")
            return True, reward, streak, nxt

    @classmethod
    async def reset_daily(cls, uid: int) -> None:
        """Cho phép điểm danh lại ngay mà vẫn giữ streak."""
        _, prev_start, _ = period_info(int(time.time()))
        async with _connect() as db:
            await cls._ensure(db, uid)
            await db.execute("UPDATE users SET last_daily=? WHERE user_id=?", (prev_start, uid))