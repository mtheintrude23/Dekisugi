"""Điểm danh (qua Wallet.claim_daily), bảng xếp hạng, lịch sử."""
from __future__ import annotations

from wallet import Wallet

from . import config, economy
from .cultivation import grant_exp
from .database import GameError, connect, guard, many, now as _now, one, tx
from .players import load_profile


async def daily_checkin(uid: int) -> str:
    async with guard(uid):
        async with connect() as db:
            prof = await load_profile(db, uid)
        if not prof:
            raise GameError("Bạn chưa có nhân vật. Hãy dùng `/luyenbakhi khi`.")
        ok, reward, streak, nxt = await Wallet.claim_daily(uid)     # Wallet tự chống nhận trùng
        if not ok:
            raise GameError(f"Bạn đã điểm danh rồi. Lần tới <t:{nxt}:R> (<t:{nxt}:t>).")
        exp = config.checkin_exp(prof.level, streak)
        async with tx() as db:
            await grant_exp(db, uid, exp)
            await db.execute("UPDATE game_players SET checkins=checkins+1 WHERE user_id=?", (uid,))
    return f"📅 Điểm danh chuỗi **{streak}** ngày: **+{reward:,}** {config.MONEY} • **+{exp:,}** EXP"


BOARDS = {
    "level": ("🏔️ Cảnh giới", "level DESC, exp DESC"),
    "wealth": ("💰 Giàu có", None),
    "pvp": ("⚔️ PvP (Elo)", "pvp_rating DESC"),
    "boss": ("👹 Hạ boss", "boss_kills DESC"),
    "wins": ("🏆 Chiến thắng", "wins DESC"),
}


async def leaderboard(kind: str, uid: int, limit: int = 10) -> tuple[list[tuple[int, str, str]], str]:
    if kind not in BOARDS:
        raise GameError("Bảng xếp hạng không tồn tại.")
    rows: list[tuple[int, str, str]] = []
    async with connect() as db:
        if kind == "wealth":
            for u, cash in await Wallet.top(limit):
                r = await one(db, "SELECT name FROM game_players WHERE user_id=?", (u,))
                rows.append((u, r["name"] if r else f"Người chơi {u}", f"{cash:,} {config.MONEY}"))
            bal = await Wallet.balance(uid)
            return rows, f"Số dư của bạn: {bal:,} {config.MONEY}"
        order = BOARDS[kind][1]
        for r in await many(db, f"SELECT * FROM game_players ORDER BY {order} LIMIT ?", (limit,)):
            val = {"level": f"{config.realm_label(r['level'])} (Lv.{r['level']})", "pvp": f"{r['pvp_rating']} Elo",
                   "boss": f"{r['boss_kills']} boss", "wins": f"{r['wins']} thắng"}[kind]
            rows.append((r["user_id"], r["name"] or f"Người chơi {r['user_id']}", val))
        me = await one(db, "SELECT * FROM game_players WHERE user_id=?", (uid,))
        foot = ""
        if me:
            col = {"level": None, "pvp": "pvp_rating", "boss": "boss_kills", "wins": "wins"}[kind]
            if col:
                ahead = await one(db, f"SELECT COUNT(*) c FROM game_players WHERE {col} > ?", (me[col],))
            else:
                ahead = await one(db, "SELECT COUNT(*) c FROM game_players WHERE level > ? OR (level = ? AND exp > ?)",
                                  (me["level"], me["level"], me["exp"]))
            foot = f"Hạng của bạn: **#{ahead['c'] + 1}**"
    return rows, foot


async def battle_history(uid: int, limit: int, offset: int) -> tuple[list[dict], int]:
    async with connect() as db:
        total = (await one(db, "SELECT COUNT(*) c FROM game_battles WHERE user_id=?", (uid,)))["c"]
        rows = await many(db, "SELECT * FROM game_battles WHERE user_id=? ORDER BY id DESC LIMIT ? OFFSET ?", (uid, limit, offset))
    return [dict(r) for r in rows], total


async def wallet_history(uid: int, limit: int, offset: int) -> tuple[list[tuple], int]:
    rows = await Wallet.history(uid, limit, offset)
    return [(d, b, economy.clean_reason(r), t) for d, b, r, t in rows], await Wallet.history_count(uid)
