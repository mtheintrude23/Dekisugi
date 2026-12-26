"""Chiến đấu PvE: khu vực → quái vật → đánh theo lượt → thưởng (một lần cho mỗi trận)."""
from __future__ import annotations

import random

from . import combat_engine as ce, config, congphap, economy, items, quests
from .cultivation import grant_exp
from .database import GameError, guard, now as _now, one, tx
from .inventory import grant_item
from .players import cd_set, check_cd, load_profile, save_vitals

LOG_KEEP = 70


def get_zone(key: str) -> dict:
    z = config.ZONE_BY_KEY.get(key)
    if not z:
        raise GameError("Khu vực không tồn tại.")
    return z


def monster_view(zone: dict, idx: int) -> dict:
    name, emoji, power, rar, skills = zone["monsters"][idx]
    st = config.monster_stats(zone, power)
    zi = config.ZONES.index(zone)
    return {"name": name, "emoji": emoji, "power": power, "rarity": rar, "skills": skills, "stats": st,
            "exp": config.pve_exp(zone, power), "money": config.pve_money(zi, power),
            "drop": zone["drop"], "drop_chance": config.pve_drop_chance(power)}


def estimate_win(stats, hp: int, zone: dict, idx: int, n: int = 24) -> float:
    m = monster_view(zone, idx)
    wins = 0
    for i in range(n):
        a = ce.fighter_from_profile("Bạn", stats, hp)
        b = ce.fighter_from_monster(m["name"], m["emoji"], m["stats"], m["skills"])
        wins += ce.simulate(a, b, random.Random(i)).winner == "a"
    return wins / n


async def record_battle(db, kind: str, uid: int, opp: int | None, target: str, result: str, rounds: int,
                        exp: int, money: int, log: list, now: int, rewarded: int = 1) -> int:
    cur = await db.execute(
        "INSERT INTO game_battles(kind,user_id,opponent_id,target,result,rounds,exp,money,rewarded,ts) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (kind, uid, opp, target, result, rounds, exp, money, rewarded, now))
    bid = cur.lastrowid
    for i, line in enumerate(log[-LOG_KEEP:]):
        await db.execute("INSERT INTO game_battle_logs(battle_id,seq,line) VALUES (?,?,?)", (bid, i, line))
    return bid


async def fight(uid: int, zone_key: str, idx: int) -> dict:
    zone = get_zone(zone_key)
    if not (0 <= idx < len(zone["monsters"])):
        raise GameError("Mục tiêu không hợp lệ.")
    m = monster_view(zone, idx)
    zi = config.ZONES.index(zone)
    now = _now()
    settle_ids: list = []
    async with guard(uid):
        async with tx() as db:
            prof = await load_profile(db, uid, now)
            if not prof:
                raise GameError("Bạn chưa có nhân vật. Hãy dùng `/luyenbakhi khi`.")
            if prof.level < zone["req"]:
                raise GameError(f"Cần đạt **cấp {zone['req']}** ({config.realm_label(zone['req'])}) để vào {zone['name']}.")
            await check_cd(db, uid, "pve", now, "Chiến đấu")
            if prof.hp < prof.stats.hp * config.MIN_HP_TO_FIGHT:
                raise GameError(f"❤️ HP quá thấp ({prof.hp:,}/{prof.stats.hp:,}). Hãy nghỉ ngơi hoặc dùng đan hồi HP (cần ≥30%).")
            a = ce.fighter_from_profile(prof.name or "Bạn", prof.stats, prof.hp)
            await congphap.attach(db, uid, a)
            b = ce.fighter_from_monster(m["name"], m["emoji"], m["stats"], m["skills"])
            res = ce.simulate(a, b)
            won = res.winner == "a"
            exp = money = cp = 0
            drops: list[str] = []
            if won:
                cp = await congphap.award(db, uid, congphap.kill_points(m["rarity"], zi))
                exp, money = m["exp"], m["money"]
                tid = await economy.queue_reward(db, uid, money, f"Thưởng hạ {m['name']}", "pve", zone_key)
                settle_ids.append(tid)
                await grant_exp(db, uid, exp, now)
                if random.random() < m["drop_chance"]:
                    if await grant_item(db, uid, m["drop"], 1):
                        drops.append(items.CATALOG[m["drop"]].label)
                if zone["chest"] and random.random() < config.CHEST_DROP_CHANCE:
                    if await grant_item(db, uid, zone["chest"], 1):
                        drops.append(items.CATALOG[zone["chest"]].label)
                await db.execute("UPDATE game_players SET wins=wins+1, monster_kills=monster_kills+1 WHERE user_id=?", (uid,))
                await quests.track(db, uid, "kill", 1, now)
                await quests.track(db, uid, "win", 1, now)
                hp_after = max(1, res.a_hp)
            else:
                await db.execute("UPDATE game_players SET losses=losses+1 WHERE user_id=?", (uid,))
                hp_after = max(1, int(prof.stats.hp * config.DEFEAT_HP_PCT))
            await save_vitals(db, uid, hp_after, prof.qi, now)
            await cd_set(db, uid, "pve", config.CD["pve"], now)
            await quests.refresh(db, uid, now)
            bid = await record_battle(db, "pve", uid, None, f"{zone['name']} • {m['name']}", "win" if won else "lose",
                                      res.rounds, exp, money, res.log, now)
        await economy.settle(settle_ids)
    return {"won": won, "log": res.log, "rounds": res.rounds, "exp": exp, "money": money, "drops": drops,
            "hp": hp_after, "max_hp": prof.stats.hp, "battle_id": bid, "monster": m, "cp": cp}
