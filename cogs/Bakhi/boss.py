"""Boss thường (đánh đơn, hồi chiêu riêng) và boss thế giới (nhiều người, HP chung, chia thưởng theo đóng góp)."""
from __future__ import annotations

import logging

import aiosqlite

from . import combat_engine as ce, config, congphap, economy, items, quests
from .cultivation import grant_exp
from .database import GameError, connect, guard, many, now as _now, one, tx
from .inventory import grant_item
from .pve import record_battle
from .players import cd_remaining, cd_set, check_cd, load_profile, save_vitals

log = logging.getLogger("bakhi.boss")


# ----------------------------------------------------------------------------------------------
# Boss thường
# ----------------------------------------------------------------------------------------------
def normal_rewards(boss: dict) -> tuple[int, int]:
    zone = config.ZONES[boss["zone"]]
    return (config.pve_money(boss["zone"], 1.0) * config.BOSS_NORMAL_MONEY_MULT,
            config.pve_exp(zone, 1.0) * config.BOSS_NORMAL_EXP_MULT)


async def fight_normal(uid: int, key: str) -> dict:
    boss = next((b for b in config.NORMAL_BOSSES if b["key"] == key), None)
    if not boss:
        raise GameError("Boss không tồn tại.")
    now = _now()
    ids: list = []
    async with guard(uid):
        async with tx() as db:
            prof = await load_profile(db, uid, now)
            if not prof:
                raise GameError("Bạn chưa có nhân vật.")
            if prof.level < boss["req"]:
                raise GameError(f"Cần đạt **cấp {boss['req']}** để khiêu chiến {boss['name']}.")
            await check_cd(db, uid, f"boss:{key}", now, f"{boss['name']}")
            if prof.hp < prof.stats.hp * config.MIN_HP_TO_FIGHT:
                raise GameError("❤️ HP quá thấp (cần ≥30%) để khiêu chiến boss.")
            st = config.boss_stats(boss)
            a = ce.fighter_from_profile(prof.name or "Bạn", prof.stats, prof.hp)
            await congphap.attach(db, uid, a)
            b = ce.fighter_from_monster(boss["name"], boss["emoji"], st, boss["skills"])
            b.lock_immune = True
            res = ce.simulate(a, b)
            won = res.winner == "a"
            money, exp = normal_rewards(boss) if won else (0, 0)
            if won:
                ids.append(await economy.queue_reward(db, uid, money, f"Thưởng hạ boss {boss['name']}", "boss", key))
                await grant_exp(db, uid, exp, now)
                await db.execute("UPDATE game_players SET wins=wins+1, boss_kills=boss_kills+1, boss_hits=boss_hits+1 "
                                 "WHERE user_id=?", (uid,))
                await quests.track(db, uid, "boss_kill", 1, now)
                await quests.track(db, uid, "win", 1, now)
                hp_after = max(1, res.a_hp)
                await cd_set(db, uid, f"boss:{key}", config.CD["boss"], now)
            else:
                await db.execute("UPDATE game_players SET losses=losses+1, boss_hits=boss_hits+1 WHERE user_id=?", (uid,))
                hp_after = max(1, int(prof.stats.hp * config.DEFEAT_HP_PCT))
                await cd_set(db, uid, f"boss:{key}", 600, now)
            await quests.track(db, uid, "boss_hit", 1, now)
            await save_vitals(db, uid, hp_after, prof.qi, now)
            await quests.refresh(db, uid, now)
            await record_battle(db, "boss", uid, None, boss["name"], "win" if won else "lose", res.rounds, exp, money,
                                res.log, now)
        await economy.settle(ids)
    return {"won": won, "log": res.log, "money": money, "exp": exp, "hp": hp_after, "max_hp": prof.stats.hp, "boss": boss}


async def normal_cooldowns(uid: int) -> dict:
    now = _now()
    async with connect() as db:
        return {b["key"]: await cd_remaining(db, uid, f"boss:{b['key']}", now) for b in config.NORMAL_BOSSES}


# ----------------------------------------------------------------------------------------------
# Boss thế giới
# ----------------------------------------------------------------------------------------------
async def _finalize(db, boss: dict, killer: int | None, killed: bool, now: int) -> list:
    """Chia thưởng cho người tham gia — chỉ chạy đúng một lần nhờ cờ `finalized`."""
    cur = await db.execute("UPDATE game_bosses SET finalized=1 WHERE id=? AND finalized=0", (boss["id"],))
    if cur.rowcount != 1:
        return []
    cfg = config.BOSS_BY_KEY[boss["boss_key"]]
    pool_money, pool_exp = config.world_boss_pool(cfg)
    factor = 1.0 if killed else config.WORLD_BOSS_EXPIRE_FACTOR
    parts = await many(db, "SELECT * FROM game_boss_participants WHERE boss_id=?", (boss["id"],))
    qualified = [p for p in parts if p["damage"] >= boss["hp_max"] * config.WORLD_BOSS_MIN_SHARE]
    total_q = sum(p["damage"] for p in qualified) or 1
    q_ids = {p["user_id"] for p in qualified}
    shares = {}
    for p in parts:
        if p["user_id"] in q_ids:
            s = min(config.WORLD_BOSS_MAX_SHARE, p["damage"] / total_q)
            if killed and p["user_id"] == killer:
                s += config.WORLD_BOSS_LAST_HIT
        else:
            s = config.WORLD_BOSS_CONSOLATION
        shares[p["user_id"]] = s
    total = sum(shares.values())
    if total > 1:                                  # không bao giờ phát quá quỹ thưởng
        shares = {k: v / total for k, v in shares.items()}
    ids = []
    for p in parts:
        uid, s = p["user_id"], shares[p["user_id"]]
        money, exp = int(pool_money * factor * s), int(pool_exp * factor * s)
        await db.execute("UPDATE game_boss_participants SET reward_money=?, reward_exp=? WHERE boss_id=? AND user_id=?",
                         (money, exp, boss["id"], uid))
        if not await one(db, "SELECT 1 FROM game_players WHERE user_id=?", (uid,)):
            continue
        if money:
            ids.append(await economy.queue_reward(db, uid, money, f"Thưởng boss thế giới {cfg['name']}", "wboss", str(boss["id"])))
        if exp:
            await grant_exp(db, uid, exp, now)
        if killed and uid in q_ids:
            await db.execute("UPDATE game_players SET boss_kills=boss_kills+1, wins=wins+1 WHERE user_id=?", (uid,))
            await quests.track(db, uid, "boss_kill", 1, now)
            await quests.track(db, uid, "win", 1, now)
            await quests.refresh(db, uid, now)
    return ids


async def ensure_world_bosses() -> None:
    """Sinh boss mới / kết thúc boss hết giờ. Gọi định kỳ và mỗi khi mở giao diện boss."""
    now = _now()
    ids: list = []
    async with tx() as db:
        for b in await many(db, "SELECT * FROM game_bosses WHERE status='alive' AND ends_ts<=?", (now,)):
            await db.execute("UPDATE game_bosses SET status='expired', killed_ts=? WHERE id=? AND status='alive'", (b["ends_ts"], b["id"]))
            ids += await _finalize(db, dict(b), None, False, now)
        for cfg in config.WORLD_BOSSES:
            if await one(db, "SELECT 1 FROM game_bosses WHERE boss_key=? AND status='alive'", (cfg["key"],)):
                continue
            last = await one(db, "SELECT MAX(killed_ts) t FROM game_bosses WHERE boss_key=?", (cfg["key"],))
            if last and last["t"] and last["t"] + config.WORLD_BOSS_RESPAWN > now:
                continue
            hp = config.world_boss_hp(cfg)
            try:
                await db.execute("INSERT INTO game_bosses(boss_key,hp_max,hp_cur,status,spawned_ts,ends_ts) VALUES (?,?,?,?,?,?)",
                                 (cfg["key"], hp, hp, "alive", now, now + config.WORLD_BOSS_DURATION))
            except aiosqlite.IntegrityError:
                pass
    await economy.settle(ids)


async def force_spawn(key: str) -> bool:
    """(Admin) cho boss xuất hiện ngay, bỏ qua thời gian hồi."""
    cfg = next((b for b in config.WORLD_BOSSES if b["key"] == key), None)
    if not cfg:
        return False
    now = _now()
    async with tx() as db:
        if await one(db, "SELECT 1 FROM game_bosses WHERE boss_key=? AND status='alive'", (key,)):
            return False
        hp = config.world_boss_hp(cfg)
        await db.execute("INSERT INTO game_bosses(boss_key,hp_max,hp_cur,status,spawned_ts,ends_ts) VALUES (?,?,?,?,?,?)",
                         (key, hp, hp, "alive", now, now + config.WORLD_BOSS_DURATION))
    return True


async def world_status(uid: int) -> list[dict]:
    await ensure_world_bosses()
    now = _now()
    out = []
    async with connect() as db:
        for cfg in config.WORLD_BOSSES:
            alive = await one(db, "SELECT * FROM game_bosses WHERE boss_key=? AND status='alive'", (cfg["key"],))
            entry = {"cfg": cfg, "boss": dict(alive) if alive else None, "top": [], "me": None, "respawn": 0}
            if alive:
                rows = await many(db, "SELECT user_id,name,damage FROM game_boss_participants WHERE boss_id=? "
                                      "ORDER BY damage DESC LIMIT 5", (alive["id"],))
                entry["top"] = [(r["name"] or str(r["user_id"]), r["damage"]) for r in rows]
                me = await one(db, "SELECT damage,hits FROM game_boss_participants WHERE boss_id=? AND user_id=?", (alive["id"], uid))
                entry["me"] = (me["damage"], me["hits"]) if me else (0, 0)
                entry["cd"] = await cd_remaining(db, uid, "wboss", now)
            else:
                last = await one(db, "SELECT MAX(killed_ts) t FROM game_bosses WHERE boss_key=?", (cfg["key"],))
                entry["respawn"] = (last["t"] or 0) + config.WORLD_BOSS_RESPAWN if last else 0
            out.append(entry)
    return out


async def attack_world(uid: int, boss_id: int) -> dict:
    now = _now()
    ids: list = []
    async with guard(uid):
        async with tx() as db:
            boss = await one(db, "SELECT * FROM game_bosses WHERE id=?", (boss_id,))
            if not boss or boss["status"] != "alive" or boss["ends_ts"] <= now:
                raise GameError("Boss này đã bị hạ hoặc đã biến mất.")
            cfg = config.BOSS_BY_KEY[boss["boss_key"]]
            prof = await load_profile(db, uid, now)
            if not prof:
                raise GameError("Bạn chưa có nhân vật.")
            if prof.level < cfg["req"]:
                raise GameError(f"Cần đạt **cấp {cfg['req']}** để tham chiến với {cfg['name']}.")
            if prof.hp < prof.stats.hp * config.MIN_HP_TO_FIGHT:
                raise GameError("❤️ HP quá thấp (cần ≥30%) để tham chiến.")
            await check_cd(db, uid, "wboss", now, "Tấn công boss")
            part = await one(db, "SELECT hits FROM game_boss_participants WHERE boss_id=? AND user_id=?", (boss_id, uid))
            if part and part["hits"] >= config.WORLD_BOSS_MAX_HITS:
                raise GameError(f"Bạn đã dùng hết **{config.WORLD_BOSS_MAX_HITS}** lượt đánh boss này.")
            st = config.boss_stats(cfg)
            st = {**st, "hp": boss["hp_max"]}                       # HP trong trận mô phỏng chỉ để tính sát thương
            a = ce.fighter_from_profile(prof.name or "Bạn", prof.stats, prof.hp)
            await congphap.attach(db, uid, a)
            b = ce.fighter_from_monster(cfg["name"], cfg["emoji"], st, cfg["skills"])
            b.lock_immune = True
            res = ce.simulate(a, b, max_rounds=config.WORLD_BOSS_ROUNDS)
            dmg = min(res.dmg_a, boss["hp_cur"])
            new_hp = boss["hp_cur"] - dmg
            killed = new_hp <= 0
            await db.execute("UPDATE game_bosses SET hp_cur=?, status=CASE WHEN ?=1 THEN 'dead' ELSE status END, "
                             "killed_ts=CASE WHEN ?=1 THEN ? ELSE killed_ts END WHERE id=? AND status='alive'",
                             (new_hp, int(killed), int(killed), now, boss_id))
            await db.execute(
                "INSERT INTO game_boss_participants(boss_id,user_id,damage,hits,last_ts,name) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(boss_id,user_id) DO UPDATE SET damage=damage+excluded.damage, hits=hits+1, "
                "last_ts=excluded.last_ts, name=excluded.name", (boss_id, uid, dmg, 1, now, prof.name))
            hp_after = max(1, res.a_hp) if res.a_hp > 0 else max(1, int(prof.stats.hp * config.DEFEAT_HP_PCT))
            await save_vitals(db, uid, hp_after, prof.qi, now)
            await cd_set(db, uid, "wboss", config.CD["wboss"], now)
            await db.execute("UPDATE game_players SET boss_hits=boss_hits+1 WHERE user_id=?", (uid,))
            await quests.track(db, uid, "boss_hit", 1, now)
            await record_battle(db, "wboss", uid, None, cfg["name"], "hit", res.rounds, 0, 0, res.log, now)
            if killed:
                ids = await _finalize(db, dict(boss), uid, True, now)
            mine = await one(db, "SELECT damage, hits, reward_money, reward_exp FROM game_boss_participants WHERE boss_id=? AND user_id=?",
                             (boss_id, uid))
            await quests.refresh(db, uid, now)
        await economy.settle(ids)
    return {"damage": dmg, "boss_hp": new_hp, "boss_max": boss["hp_max"], "killed": killed, "log": res.log,
            "hp": hp_after, "max_hp": prof.stats.hp, "mine": dict(mine), "cfg": cfg}
