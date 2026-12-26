"""Nhiệm vụ hằng ngày / dài hạn và thành tựu. Phần thưởng chỉ nhận được một lần (cờ `claimed` trong DB)."""
from __future__ import annotations

from . import config, economy, items
from .database import GameError, connect, guard, many, now as _now, one, tx
from .players import day_key

# (id, tên, metric, mục tiêu, hệ số tiền, hệ số exp, kiểu cập nhật)
DAILY = [
    ("d_cult", "Tu luyện 5 lần", "cultivate", 5, 1.0, 1.0, "add"),
    ("d_kill", "Hạ 8 quái vật", "kill", 8, 1.2, 1.2, "add"),
    ("d_pvp", "Chiến thắng 1 trận PvP", "pvp_win", 1, 1.0, 1.0, "add"),
    ("d_use", "Sử dụng 3 vật phẩm", "use_item", 3, 0.8, 0.8, "add"),
    ("d_boss", "Tham gia đánh boss 2 lần", "boss_hit", 2, 1.5, 1.5, "add"),
    ("d_kiep", "Vượt kiếp / Luyện Kiếp 2 lần", "tribulation", 2, 2.0, 1.5, "add"),
]
LONG = [
    ("l_realm2", "Đạt cảnh giới Trúc Cơ", "realm", 2, 6, 3, "max"),
    ("l_realm3", "Đạt cảnh giới Kim Đan", "realm", 3, 10, 5, "max"),
    ("l_realm5", "Đạt cảnh giới Hóa Thần", "realm", 5, 20, 10, "max"),
    ("l_realm9", "Đạt cảnh giới Độ Kiếp", "realm", 9, 60, 25, "max"),
    ("l_weap5", "Sưu tập 5 vũ khí", "weapons", 5, 8, 2, "max"),
    ("l_weap10", "Sưu tập 10 vũ khí", "weapons", 10, 30, 5, "max"),
    ("l_win50", "Giành 50 chiến thắng", "win", 50, 10, 5, "add"),
    ("l_win500", "Giành 500 chiến thắng", "win", 500, 60, 20, "add"),
    ("l_boss10", "Hạ 10 boss", "boss_kill", 10, 15, 8, "add"),
    ("l_boss50", "Hạ 50 boss", "boss_kill", 50, 60, 25, "add"),
    ("l_rare3", "Thu thập 3 vật phẩm hiếm", "rare", 3, 12, 4, "add"),
]
# Thành tựu: (id, tên, metric, mục tiêu, thưởng tiền cố định, mô tả)
ACHIEVEMENTS = [
    ("a_first", "Khai Tâm", "cult_count", 1, 100, "Tu luyện lần đầu tiên"),
    ("a_cult100", "Tu Luyện Giả", "cult_count", 100, 2000, "Tu luyện 100 lần"),
    ("a_cult1000", "Khổ Tu Sĩ", "cult_count", 1000, 30000, "Tu luyện 1000 lần"),
    ("a_lv10", "Nhập Môn", "level", 10, 1000, "Đạt cấp 10"),
    ("a_lv50", "Đại Đạo Có Thành", "level", 50, 20000, "Đạt cấp 50"),
    ("a_lv103", "Bá Khí Chi Chủ", "level", 103, 500000, "Đạt cảnh giới Bá Khí Chi Chủ"),
    ("a_kill100", "Thợ Săn", "monster_kills", 100, 3000, "Hạ 100 quái vật"),
    ("a_kill1000", "Sát Thần", "monster_kills", 1000, 50000, "Hạ 1000 quái vật"),
    ("a_win10", "Chiến Binh", "wins", 10, 1500, "Giành 10 chiến thắng"),
    ("a_pvp10", "Kiếm Khách", "pvp_wins", 10, 5000, "Thắng 10 trận PvP"),
    ("a_boss5", "Diệt Boss", "boss_kills", 5, 8000, "Hạ 5 boss"),
    ("a_weap15", "Thần Binh Phổ", "weapons", 15, 100000, "Sở hữu đủ 15 vũ khí"),
    ("a_rare3", "Nhà Sưu Tầm", "rare_items", 3, 20000, "Thu thập 3 vật phẩm hiếm"),
]
QUEST_BY_ID = {q[0]: q for q in DAILY + LONG}
ACH_BY_ID = {a[0]: a for a in ACHIEVEMENTS}


async def sync_quests() -> None:
    async with tx() as db:
        for qid, title, metric, goal, mm, em, _mode in DAILY + LONG:
            kind = "daily" if qid.startswith("d_") else "long"
            await db.execute(
                "INSERT INTO game_quests(quest_id,kind,metric,goal,title,money_mult,exp_mult) VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(quest_id) DO UPDATE SET kind=excluded.kind, metric=excluded.metric, goal=excluded.goal, "
                "title=excluded.title, money_mult=excluded.money_mult, exp_mult=excluded.exp_mult",
                (qid, kind, metric, goal, title, mm, em))


def period_of(qid: str, now: int) -> str:
    return day_key(now) if qid.startswith("d_") else "all"


async def track(db, uid: int, metric: str, amount: int = 1, now: int | None = None) -> None:
    """Cập nhật tiến độ nhiệm vụ (gọi TRONG transaction của hành động gốc để không lệch dữ liệu)."""
    now = now or _now()
    for qid, _t, m, goal, _mm, _em, mode in DAILY + LONG:
        if m != metric:
            continue
        period = period_of(qid, now)
        row = await one(db, "SELECT progress, claimed FROM game_quest_progress WHERE user_id=? AND quest_id=? AND period=?",
                        (uid, qid, period))
        cur = row["progress"] if row else 0
        new = max(cur, amount) if mode == "max" else cur + amount
        new = min(new, goal)
        if row is None:
            await db.execute("INSERT INTO game_quest_progress(user_id,quest_id,period,progress) VALUES (?,?,?,?)",
                             (uid, qid, period, new))
        elif new != cur:
            await db.execute("UPDATE game_quest_progress SET progress=? WHERE user_id=? AND quest_id=? AND period=?",
                             (new, uid, qid, period))


async def weapons_owned(db, uid: int) -> int:
    r = await one(db, "SELECT COUNT(*) c FROM game_inventory i JOIN game_items g ON g.item_id=i.item_id "
                      "WHERE i.user_id=? AND g.category='weapon'", (uid,))
    return r["c"]


async def ach_values(db, uid: int) -> dict:
    p = await one(db, "SELECT * FROM game_players WHERE user_id=?", (uid,))
    if not p:
        return {}
    return {"level": p["level"], "cult_count": p["cult_count"], "monster_kills": p["monster_kills"], "wins": p["wins"],
            "pvp_wins": p["pvp_wins"], "boss_kills": p["boss_kills"], "rare_items": p["rare_count"],
            "weapons": await weapons_owned(db, uid)}


async def refresh(db, uid: int, now: int | None = None) -> None:
    """Cập nhật nhiệm vụ dạng 'max' (cảnh giới, vũ khí) và mở khóa thành tựu đủ điều kiện."""
    now = now or _now()
    vals = await ach_values(db, uid)
    if not vals:
        return
    await track(db, uid, "realm", config.realm_of(vals["level"]), now)
    await track(db, uid, "weapons", vals["weapons"], now)
    for aid, _n, metric, goal, _m, _d in ACHIEVEMENTS:
        if vals.get(metric, 0) >= goal:
            await db.execute("INSERT OR IGNORE INTO game_achievements(user_id,ach_id,unlocked_ts) VALUES (?,?,?)",
                             (uid, aid, now))


# ----------------------------------------------------------------------------------------------
# Hiển thị
# ----------------------------------------------------------------------------------------------
async def list_quests(uid: int, kind: str) -> list[dict]:
    now = _now()
    defs = DAILY if kind == "daily" else LONG
    async with connect() as db:
        lv = (await one(db, "SELECT level FROM game_players WHERE user_id=?", (uid,)))["level"]
        out = []
        for qid, title, metric, goal, mm, em, _mode in defs:
            r = await one(db, "SELECT progress, claimed FROM game_quest_progress WHERE user_id=? AND quest_id=? AND period=?",
                          (uid, qid, period_of(qid, now)))
            prog, claimed = (r["progress"], bool(r["claimed"])) if r else (0, False)
            out.append({"id": qid, "title": title, "goal": goal, "progress": min(prog, goal), "claimed": claimed,
                        "done": prog >= goal, "money": config.quest_money(lv, mm), "exp": config.quest_exp(lv, em)})
    return out


async def list_achievements(uid: int) -> list[dict]:
    async with connect() as db:
        vals = await ach_values(db, uid)
        rows = {r["ach_id"]: r for r in await many(db, "SELECT * FROM game_achievements WHERE user_id=?", (uid,))}
    out = []
    for aid, name, metric, goal, money, desc in ACHIEVEMENTS:
        r = rows.get(aid)
        cur = min(vals.get(metric, 0), goal)
        out.append({"id": aid, "title": name, "desc": desc, "goal": goal, "progress": cur, "money": money,
                    "done": r is not None or cur >= goal, "claimed": bool(r and r["claimed"])})
    return out


# ----------------------------------------------------------------------------------------------
# Nhận thưởng
# ----------------------------------------------------------------------------------------------
async def claim(uid: int, ids: list[str]) -> str:
    """Nhận thưởng nhiều nhiệm vụ / thành tựu cùng lúc. Mỗi mục chỉ nhận được một lần."""
    from .cultivation import grant_exp
    now = _now()
    ids = list(dict.fromkeys(ids))
    got_money, got_exp, got, rewards = 0, 0, [], []
    async with guard(uid):
        async with tx() as db:
            lv_row = await one(db, "SELECT level FROM game_players WHERE user_id=?", (uid,))
            if not lv_row:
                raise GameError("Bạn chưa có nhân vật.")
            await refresh(db, uid, now)
            for qid in ids:
                if qid in QUEST_BY_ID:
                    _q, title, _m, goal, mm, em, _mode = QUEST_BY_ID[qid]
                    period = period_of(qid, now)
                    r = await one(db, "SELECT progress, claimed FROM game_quest_progress WHERE user_id=? AND quest_id=? AND period=?",
                                  (uid, qid, period))
                    if not r or r["progress"] < goal or r["claimed"]:
                        continue
                    cur = await db.execute(
                        "UPDATE game_quest_progress SET claimed=1 WHERE user_id=? AND quest_id=? AND period=? AND claimed=0",
                        (uid, qid, period))
                    if cur.rowcount != 1:
                        continue
                    money, exp = config.quest_money(lv_row["level"], mm), config.quest_exp(lv_row["level"], em)
                elif qid in ACH_BY_ID:
                    _a, title, _m, _g, money, _d = ACH_BY_ID[qid]
                    exp = 0
                    cur = await db.execute(
                        "UPDATE game_achievements SET claimed=1 WHERE user_id=? AND ach_id=? AND claimed=0", (uid, qid))
                    if cur.rowcount != 1:
                        continue
                else:
                    continue
                got.append(title)
                got_money += money
                got_exp += exp
                tid = await economy.queue_reward(db, uid, money, f"Thưởng nhiệm vụ: {title}", "quest", qid)
                rewards.append(tid)
            if got_exp:
                await grant_exp(db, uid, got_exp, now)
        await economy.settle(rewards)
    if not got:
        raise GameError("Không có phần thưởng nào có thể nhận (chưa hoàn thành hoặc đã nhận rồi).")
    return f"🎁 Đã nhận **{len(got)}** phần thưởng: **+{got_money:,}** {config.MONEY}" + (f" • **+{got_exp:,}** EXP" if got_exp else "")
