"""SQLite (aiosqlite): kết nối, migration, giao dịch, khóa theo người chơi."""
from __future__ import annotations

import asyncio
import json
import os
import time
import weakref
from contextlib import asynccontextmanager

import aiosqlite

from . import config, items

SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS game_items(
    item_id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, rarity INTEGER NOT NULL DEFAULT 0,
    price INTEGER NOT NULL DEFAULT 0, req_level INTEGER NOT NULL DEFAULT 1, slot TEXT,
    enabled INTEGER NOT NULL DEFAULT 1, data TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS game_players(
    user_id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
    level INTEGER NOT NULL DEFAULT 1, realm INTEGER NOT NULL DEFAULT 0, stage INTEGER NOT NULL DEFAULT 1,
    exp INTEGER NOT NULL DEFAULT 0, hp INTEGER NOT NULL, qi INTEGER NOT NULL, regen_ts INTEGER NOT NULL,
    pity INTEGER NOT NULL DEFAULT 0,
    wins INTEGER NOT NULL DEFAULT 0, losses INTEGER NOT NULL DEFAULT 0, monster_kills INTEGER NOT NULL DEFAULT 0,
    boss_kills INTEGER NOT NULL DEFAULT 0, boss_hits INTEGER NOT NULL DEFAULT 0,
    pvp_wins INTEGER NOT NULL DEFAULT 0, pvp_losses INTEGER NOT NULL DEFAULT 0, pvp_rating INTEGER NOT NULL DEFAULT 1000,
    cult_count INTEGER NOT NULL DEFAULT 0, items_used INTEGER NOT NULL DEFAULT 0, checkins INTEGER NOT NULL DEFAULT 0,
    rare_count INTEGER NOT NULL DEFAULT 0,
    created_ts INTEGER NOT NULL, last_action_ts INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_players_level ON game_players(level DESC, exp DESC);
CREATE INDEX IF NOT EXISTS idx_players_pvp ON game_players(pvp_rating DESC);
CREATE TABLE IF NOT EXISTS game_inventory(
    user_id INTEGER NOT NULL REFERENCES game_players(user_id) ON DELETE CASCADE,
    item_id TEXT NOT NULL REFERENCES game_items(item_id),
    qty INTEGER NOT NULL CHECK(qty > 0),
    PRIMARY KEY(user_id, item_id)
);
CREATE TABLE IF NOT EXISTS game_equipment(
    user_id INTEGER NOT NULL REFERENCES game_players(user_id) ON DELETE CASCADE,
    slot TEXT NOT NULL CHECK(slot IN ('weapon','armor','accessory')),
    item_id TEXT NOT NULL REFERENCES game_items(item_id),
    PRIMARY KEY(user_id, slot)
);
CREATE TABLE IF NOT EXISTS game_effects(
    user_id INTEGER NOT NULL REFERENCES game_players(user_id) ON DELETE CASCADE,
    kind TEXT NOT NULL, value REAL NOT NULL DEFAULT 0, expires_ts INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(user_id, kind)
);
CREATE TABLE IF NOT EXISTS game_cooldowns(
    user_id INTEGER NOT NULL, key TEXT NOT NULL, until_ts INTEGER NOT NULL DEFAULT 0, value INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(user_id, key)
);
CREATE TABLE IF NOT EXISTS game_battles(
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, user_id INTEGER NOT NULL, opponent_id INTEGER,
    target TEXT NOT NULL DEFAULT '', result TEXT NOT NULL, rounds INTEGER NOT NULL DEFAULT 0,
    exp INTEGER NOT NULL DEFAULT 0, money INTEGER NOT NULL DEFAULT 0, rewarded INTEGER NOT NULL DEFAULT 1, ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_battles_user ON game_battles(user_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_battles_pair ON game_battles(kind, user_id, opponent_id, ts);
CREATE TABLE IF NOT EXISTS game_battle_logs(
    battle_id INTEGER NOT NULL REFERENCES game_battles(id) ON DELETE CASCADE, seq INTEGER NOT NULL, line TEXT NOT NULL,
    PRIMARY KEY(battle_id, seq)
);
CREATE TABLE IF NOT EXISTS game_quests(
    quest_id TEXT PRIMARY KEY, kind TEXT NOT NULL, metric TEXT NOT NULL, goal INTEGER NOT NULL, title TEXT NOT NULL,
    money_mult REAL NOT NULL DEFAULT 1, exp_mult REAL NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS game_quest_progress(
    user_id INTEGER NOT NULL REFERENCES game_players(user_id) ON DELETE CASCADE,
    quest_id TEXT NOT NULL REFERENCES game_quests(quest_id), period TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0, claimed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(user_id, quest_id, period)
);
CREATE TABLE IF NOT EXISTS game_achievements(
    user_id INTEGER NOT NULL REFERENCES game_players(user_id) ON DELETE CASCADE,
    ach_id TEXT NOT NULL, unlocked_ts INTEGER NOT NULL, claimed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(user_id, ach_id)
);
CREATE TABLE IF NOT EXISTS game_bosses(
    id INTEGER PRIMARY KEY AUTOINCREMENT, boss_key TEXT NOT NULL, hp_max INTEGER NOT NULL, hp_cur INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'alive', spawned_ts INTEGER NOT NULL, ends_ts INTEGER NOT NULL,
    killed_ts INTEGER NOT NULL DEFAULT 0, finalized INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_boss_alive ON game_bosses(boss_key) WHERE status = 'alive';
CREATE TABLE IF NOT EXISTS game_boss_participants(
    boss_id INTEGER NOT NULL REFERENCES game_bosses(id) ON DELETE CASCADE, user_id INTEGER NOT NULL,
    damage INTEGER NOT NULL DEFAULT 0, hits INTEGER NOT NULL DEFAULT 0, last_ts INTEGER NOT NULL DEFAULT 0,
    reward_money INTEGER NOT NULL DEFAULT 0, reward_exp INTEGER NOT NULL DEFAULT 0, name TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(boss_id, user_id)
);
CREATE TABLE IF NOT EXISTS game_transactions(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, direction TEXT NOT NULL CHECK(direction IN ('in','out')),
    amount INTEGER NOT NULL CHECK(amount > 0), reason TEXT NOT NULL, kind TEXT NOT NULL DEFAULT '', ref TEXT,
    status TEXT NOT NULL, created_ts INTEGER NOT NULL, updated_ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gtx_status ON game_transactions(status);
CREATE INDEX IF NOT EXISTS idx_gtx_user ON game_transactions(user_id, id DESC);
CREATE TABLE IF NOT EXISTS game_events(
    event TEXT PRIMARY KEY, name TEXT NOT NULL, start_ts INTEGER NOT NULL, end_ts INTEGER NOT NULL
);
"""

# Mỗi phần tử: (phiên bản, script). Thêm phiên bản mới ở cuối, KHÔNG sửa phiên bản cũ => dữ liệu cũ được giữ.
SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS game_market(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seller INTEGER NOT NULL, seller_name TEXT NOT NULL DEFAULT '',
    item_id TEXT NOT NULL REFERENCES game_items(item_id),
    qty INTEGER NOT NULL CHECK(qty > 0), unit_price INTEGER NOT NULL CHECK(unit_price > 0),
    listed_ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_market_item ON game_market(item_id, unit_price);
CREATE INDEX IF NOT EXISTS idx_market_seller ON game_market(seller);
CREATE TABLE IF NOT EXISTS game_market_history(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seller INTEGER NOT NULL, buyer INTEGER NOT NULL DEFAULT 0,
    item_id TEXT NOT NULL, qty INTEGER NOT NULL, unit_price INTEGER NOT NULL, fee INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'sold', ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mkh_seller ON game_market_history(seller, id DESC);
CREATE INDEX IF NOT EXISTS idx_mkh_buyer ON game_market_history(buyer, id DESC);
"""

MIGRATIONS = [(1, SCHEMA_V1), (2, SCHEMA_V2)]


class GameError(Exception):
    """Lỗi nghiệp vụ có thông điệp thân thiện để hiện cho người chơi."""


@asynccontextmanager
async def connect():
    async with aiosqlite.connect(config.GAME_DB, isolation_level=None, timeout=20) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA foreign_keys=ON")
        await db.execute("PRAGMA busy_timeout=20000")
        yield db


@asynccontextmanager
async def tx():
    """Giao dịch ghi (BEGIN IMMEDIATE): hoặc commit tất cả hoặc rollback tất cả."""
    async with connect() as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            yield db
        except BaseException:
            try:
                await db.execute("ROLLBACK")
            except Exception:
                pass
            raise
        else:
            await db.execute("COMMIT")


async def one(db, sql, args=()):
    async with db.execute(sql, args) as c:
        return await c.fetchone()


async def many(db, sql, args=()):
    async with db.execute(sql, args) as c:
        return await c.fetchall()


async def init() -> None:
    folder = os.path.dirname(os.path.abspath(config.GAME_DB))
    os.makedirs(folder, exist_ok=True)
    async with connect() as db:
        try:
            await db.execute("PRAGMA journal_mode=WAL")
        except Exception:
            pass
        ver = (await one(db, "PRAGMA user_version"))[0]
        for v, script in MIGRATIONS:
            if v > ver:
                await db.executescript(script)
                await db.execute(f"PRAGMA user_version = {int(v)}")
    await sync_items()


async def sync_items() -> None:
    """Đồng bộ catalog trong code → bảng game_items (giữ nguyên cờ `enabled` do admin chỉnh)."""
    async with tx() as db:
        for it in items.CATALOG.values():
            data = json.dumps({"stats": it.stats, "use": it.use, "event": it.event}, ensure_ascii=False)
            await db.execute(
                "INSERT INTO game_items(item_id,name,category,rarity,price,req_level,slot,enabled,data) VALUES (?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(item_id) DO UPDATE SET name=excluded.name, category=excluded.category, rarity=excluded.rarity, "
                "price=excluded.price, req_level=excluded.req_level, slot=excluded.slot, data=excluded.data",
                (it.id, it.name, it.cat, it.rarity, it.price, it.req, it.slot, 1 if it.buyable else 0, data),
            )


# ----------------------------------------------------------------------------------------------
# Khóa theo người chơi (chống double-click / race condition)
# ----------------------------------------------------------------------------------------------
_locks: "weakref.WeakValueDictionary[int, asyncio.Lock]" = weakref.WeakValueDictionary()


def _lock_for(uid: int) -> asyncio.Lock:
    lock = _locks.get(uid)
    if lock is None:
        lock = asyncio.Lock()
        _locks[uid] = lock
    return lock


@asynccontextmanager
async def guard(*uids: int):
    """Khóa nhiều người chơi (theo thứ tự ID để không deadlock). Đang bận → báo lỗi ngay, không xếp hàng."""
    ordered = sorted(set(uids))
    locks = [_lock_for(u) for u in ordered]
    if any(l.locked() for l in locks):
        raise GameError("⏳ Thao tác trước vẫn đang xử lý, vui lòng thử lại sau giây lát.")
    for l in locks:
        await l.acquire()
    try:
        yield
    finally:
        for l in reversed(locks):
            l.release()


def now() -> int:
    return int(time.time())
