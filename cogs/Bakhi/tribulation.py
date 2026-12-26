"""V2 — Thiên Kiếp (Cửu Cửu Thiên Kiếp): 9 tầng tùy chỉnh, mỗi tầng gây sát thương khác nhau.

Vượt Kiếp là một phần bắt buộc của Đột Phá: khi đủ điều kiện, `/luyenba dot-pha` sẽ mở giao diện
Thiên Kiếp, người chơi chọn tầng kiếp (trong khoảng cho phép), rồi vượt từng sóng lôi.
Tầng càng cao: càng đau, nhưng thưởng càng lớn và tỉ lệ đột phá được cộng thêm.

Ngoài ra có **Luyện Kiếp** (standalone): tập vượt tầng đã mở khóa để lấy tài nguyên, không đổi cảnh giới.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from . import config, cultivation, economy, items, quests, systems
from .database import GameError, connect, guard, now as _now, one, tx
from .inventory import take_item
from .players import cd_remaining, cd_set, check_cd, daily_count, daily_incr, load_profile, save_vitals
from .players import require_profile

SHIELD_ITEMS = [("tu_tien_ky", 0.35), ("huyen_vu_linh_khi", 0.25), ("phap_bao_ho_the", 0.15)]
DAN_ITEMS = [("cuu_chuyen_ho_kiep_dan", 0.75), ("hoi_nguyen_dan", 0.35)]
BUA_ITEM = "bua_ho_menh"

MAX_WAVES = 3                              # tối đa 3 đòn lôi mỗi kiếp
ACTIVE: dict[int, "Battle"] = {}          # chặn mở 2 lôi kiếp cùng lúc


def active_battle(uid: int) -> "Battle | None":
    return ACTIVE.get(uid)


@dataclass
class Battle:
    uid: int
    mode: str                              # "break" | "practice"
    tier: int
    waves_total: int
    max_hp: int
    hp: int
    dodge: float
    mitigation: float
    shield_pct: float = 0.0
    shield_item: str | None = None
    guardian: bool = False
    guardian_used: bool = False
    bua_count: int = 0
    bua_used: int = 0
    pet_heal: float = 0.0
    dan: dict = field(default_factory=dict)      # item_id -> số còn trong túi
    dan_used: dict = field(default_factory=dict)  # item_id -> đã dùng trong kiếp
    wave: int = 0
    log: list = field(default_factory=list)
    finished: bool = False
    won: bool = False
    saved_by: str = ""                           # "bùa" | "Hộ Pháp" (hiển thị)


def pick_shield(inv: dict) -> tuple[str | None, float]:
    for iid, pct in SHIELD_ITEMS:
        if inv.get(iid, 0) > 0:
            return iid, pct
    return None, 0.0


async def setup_info(uid: int) -> dict:
    """Dữ liệu cho bảng Thiên Kiếp: trạng thái đột phá, dải tầng, vật phẩm hỗ trợ, Luyện Kiếp."""
    now = _now()
    prof = await require_profile(uid)
    async with connect() as db:
        inv_q = await db.execute("SELECT item_id, qty FROM game_inventory WHERE user_id=?", (uid,))
        inv = {r["item_id"]: r["qty"] for r in await inv_q.fetchall()}
        shield, shield_pct = pick_shield(inv)
        guardian = prof.effect("guardian") is not None
        protect = prof.effect("protect") is not None
        break_effect = (prof.effect("break") or {}).get("value", 0.0) + (prof.effect("guardian") or {}).get("value", 0.0)
        pet = await systems.pet_row(db, uid)
        trow = await one(db, "SELECT * FROM bk_tribulation WHERE uid=?", (uid,))
        used_today = await daily_count(db, uid, "trib_practice", now)
        practice_cd = await cd_remaining(db, uid, "trib_practice_cd", now)
        break_cd = await cd_remaining(db, uid, "break", now)
    lo, hi = config.tribulation_range(prof.level)
    base = config.tribulation_base_tier(prof.level)
    pet_break = config.pet_buff(pet["skill"], pet["level"], pet["stars"]) if pet and pet["skill"] == "break" else 0.0
    inherit = (await systems.inheritance_row(uid)) or ("", 0)
    chance = config.break_chance(prof.level, prof.row["pity"], break_effect + pet_break + systems.inheritance_break_bonus(inherit[0]))
    best = trow["tier_best"] if trow else 0
    turns_left = max(0, config.TRI_PRACTICE_TURNS - used_today)
    dan = {iid: inv.get(iid, 0) for iid, _ in DAN_ITEMS}
    return {
        "prof": prof, "ready": cultivation.ready_to_break(prof.level, prof.exp),
        "chance": chance, "base": base, "lo": lo, "hi": hi,
        "shield": shield, "shield_pct": shield_pct, "guardian": guardian, "protect": protect,
        "dan": dan, "bua": inv.get(BUA_ITEM, 0), "pet": pet,
        "pet_heal": config.pet_buff(pet["skill"], pet["level"], pet["stars"]) if pet and pet["skill"] == "heal" else 0.0,
        "best_clear": best, "practice_unlocked": min(9, best + 2), "turns_left": turns_left,
        "practice_cd": practice_cd, "break_cd": break_cd,
        "max_hp": prof.stats.hp,
    }


def start_battle(info: dict, mode: str, tier: int) -> Battle:
    """Tạo trạng thái lôi kiếp từ dữ liệu setup (chưa ghi DB — mọi vật phẩm chỉ tiêu hao khi kết thúc)."""
    prof = info["prof"]
    if mode not in ("break", "practice"):
        raise GameError("Chế độ vượt kiếp không hợp lệ.")
    if mode == "break" and not info["ready"]:
        raise GameError("Chưa đủ điều kiện đột phá — hãy tu luyện đến tầng cuối cảnh giới trước.")
    if not (1 <= tier <= 9):
        raise GameError("Tầng kiếp phải từ 1 đến 9.")
    if mode == "break":
        cost = int(prof.max_qi * config.BREAK_QI_COST)
        if prof.qi < cost:
            raise GameError(f"Không đủ linh lực đột phá (cần {cost:,}, có {prof.qi:,}).")
        lo, hi = info["lo"], info["hi"]
        if not (lo <= tier <= hi):
            raise GameError(f"Ở cảnh giới này bạn chỉ chọn được tầng **{lo}–{hi}** (chuẩn: tầng {info['base']}).")
    else:
        if tier > info["practice_unlocked"]:
            raise GameError(f"Bạn chỉ mở khóa tới tầng **{info['practice_unlocked']}**. Hãy vượt tầng thấp trước.")
        if info["turns_left"] <= 0:
            raise GameError("Hết lượt Luyện Kiếp hôm nay (4 lượt/ngày, làm mới lúc 0h).")
        if info["practice_cd"] > 0:
            raise GameError(f"Luyện Kiếp còn hồi **{info['practice_cd']}s**.")
    dodge = min(prof.stats.dodge, config.TRI_DODGE_CAP)
    mitigation = min(config.TRI_DEF_SOFTCAP, prof.stats.df / (prof.stats.df + config.TRI_DEF_DIV))
    max_hp = prof.stats.hp
    hp = max(prof.hp, int(max_hp * 0.30))
    b = Battle(uid=prof.uid, mode=mode, tier=tier, waves_total=min(MAX_WAVES, config.TRIB_BY_TIER[tier][3]),
               max_hp=max_hp, hp=hp, dodge=dodge, mitigation=mitigation,
               shield_pct=info["shield_pct"], shield_item=info["shield"], guardian=info["guardian"] and mode == "break",
               bua_count=min(1, info["bua"]), pet_heal=info["pet_heal"], dan=dict(info["dan"]))
    if mode == "break":
        b.log.append(f"⚡ {config.TRIB_BY_TIER[tier][2]} **{config.TRIB_BY_TIER[tier][1]}** giáng xuống! "
                     f"({b.waves_total} đòn • mỗi đòn ~{config.TRIB_BY_TIER[tier][4]:.0%} HP)")
    else:
        b.log.append(f"🎯 **Luyện Kiếp tầng {tier}** — {config.TRIB_BY_TIER[tier][1]} ({b.waves_total} sóng).")
    if b.shield_pct:
        b.log.append(f"🪭 {items.CATALOG[b.shield_item].name} đã kích hoạt: **-{b.shield_pct:.0%}** sát thương.")
    if b.guardian:
        b.log.append("🛡️ NPC Hộ Pháp đứng cạnh: mỗi sóng giảm 15% sát thương, sẵn sàng cứu bạn một lần.")
    if b.bua_count:
        b.log.append(f"🎴 Bùa Hộ Mệnh x{b.bua_count} trong túi — sẽ tự kích hoạt khi gục ngã.")
    if b.pet_heal:
        b.log.append(f"🐾 Linh Thú theo hộ: hồi {b.pet_heal:.0%} HP mỗi 2 sóng.")
    ACTIVE[b.uid] = b
    return b


def run_all(b: Battle) -> None:
    """Tự động giáng toàn bộ các đòn lôi (tối đa 3). Tự dùng đan khi HP dưới 40% trước mỗi đòn."""
    while not b.finished:
        if b.hp < b.max_hp * 0.4:
            for iid, pct in (("hoi_nguyen_dan", 0.35), ("cuu_chuyen_ho_kiep_dan", 0.75)):
                if b.dan.get(iid, 0) - b.dan_used.get(iid, 0) > 0:
                    b.dan_used[iid] = b.dan_used.get(iid, 0) + 1
                    heal = int(b.max_hp * pct)
                    b.hp = min(b.max_hp, b.hp + heal)
                    b.log.append(f"{items.CATALOG[iid].emoji} Tự dùng **{items.CATALOG[iid].name}**: **+{heal:,} HP**")
                    break
        resolve_wave(b)


def resolve_wave(b: Battle) -> None:
    """Xử lý 1 sóng lôi (thuần logic, không ghi DB). Gọi từ nút 'Đỡ Kiếp' trong giao diện."""
    if b.finished:
        return
    b.wave += 1
    if b.pet_heal and b.wave > 1 and b.wave % 2 == 1 and b.hp < b.max_hp:
        heal = int(b.max_hp * b.pet_heal)
        b.hp = min(b.max_hp, b.hp + heal)
        b.log.append(f"🐾 Linh Thú hô thuốc: **+{heal:,} HP**")
    if random.random() < b.dodge:
        b.log.append(f"💨 Đòn {b.wave}/{b.waves_total}: **Thân pháp thoát kiếp!** Sát thương = 0.")
        if b.wave >= b.waves_total:
            b.finished, b.won = True, True
            b.log.append(f"🌈 Mây tan gió lặng — **{config.TRIB_BY_TIER[b.tier][1]} đã qua!**")
        return
    dmg = int(b.max_hp * config.tribulation_damage(b.tier, b.wave) * (1 - b.mitigation)
              * (1 - b.shield_pct) * (1 - (config.TRI_GUARDIAN_REDUCE if b.guardian else 0.0))
              * random.uniform(*config.TRI_DMG_RANGE))
    dmg = max(1, dmg)
    b.hp -= dmg
    line = f"💥 Đòn {b.wave}/{b.waves_total}: **-{dmg:,} HP**"
    revived = False
    if b.hp <= 0:
        if b.bua_used < min(1, b.bua_count):
            b.bua_used += 1
            b.hp = int(b.max_hp * config.TRI_GUARDIAN_REVIVE_HP)
            b.saved_by = "bùa"
            line += f"\n🎴 **Bùa Hộ Mệnh tan thành ánh sáng** — bạn đứng dậy với {b.hp:,} HP!"
            revived = True
        elif b.guardian and not b.guardian_used:
            b.guardian_used = True
            b.hp = int(b.max_hp * config.TRI_GUARDIAN_REVIVE_HP)
            b.saved_by = "Hộ Pháp"
            line += f"\n🛡️ **NPC Hộ Pháp lôi kéo bạn khỏi lôi hải** — sống lại với {b.hp:,} HP! Hộ Pháp trọng thương rời đi."
            revived = True
        else:
            b.hp = 0
            b.finished, b.won = True, False
            line += "\n☠️ **Thân nát tan dưới lôi kiếp!**"
        if revived and b.wave >= b.waves_total:
            b.finished, b.won = True, True
            line += f"\n🌈 Mây tan gió lặng — **{config.TRIB_BY_TIER[b.tier][1]} đã qua!**"
    else:
        line += f" (còn **{b.hp:,}/{b.max_hp:,}**)"
        if b.wave >= b.waves_total:
            b.finished, b.won = True, True
            line += f"\n🌈 Mây tan gió lặng — **{config.TRIB_BY_TIER[b.tier][1]} đã qua!**"
    b.log.append(line)


async def finish(b: Battle) -> dict:
    """Kết thúc lôi kiếp: tiêu hao vật phẩm + ghi kết quả + thưởng (mọi thay đổi trong 1 transaction)."""
    if b.finished and b.uid in ACTIVE:
        ACTIVE.pop(b.uid, None)
    now = _now()
    result: dict = {"won": b.won, "mode": b.mode, "tier": b.tier, "log": b.log[-14:], "saved_by": b.saved_by}
    settle_ids: list = []
    async with guard(b.uid):
        async with tx() as db:
            prof = await load_profile(db, b.uid, now)
            if not prof:
                raise GameError("Bạn chưa có nhân vật.")
            tier_row = config.TRIB_BY_TIER[b.tier]
            # ---- đếm số lượng còn thật trong túi (thay cho helper đồng bộ)
            async def qty_of(iid: str) -> int:
                r = await one(db, "SELECT qty FROM game_inventory WHERE user_id=? AND item_id=?", (b.uid, iid))
                return r["qty"] if r else 0

            async def consume(iid: str, n: int) -> None:
                if n > 0:
                    if await qty_of(iid) < n:
                        raise GameError("Vật phẩm hộ kiếp trong túi đã thay đổi (bán/rao/dùng giữa kiếp). Lôi kiếp đã tiêu tán.")
                    await take_item(db, b.uid, iid, n)

            # tiêu hao đan đã dùng + bùa
            for iid, n in b.dan_used.items():
                await consume(iid, n)
            if b.bua_used > 0:
                await consume(BUA_ITEM, b.bua_used)
            if b.shield_item and b.shield_pct > 0:
                await consume(b.shield_item, 1)

            # ---- cộng/chỉnh trạng thái kiếp
            clears = 1 if b.won else 0
            best = b.tier if b.won else 0
            old = await one(db, "SELECT clears, tier_best FROM bk_tribulation WHERE uid=?", (b.uid,))
            if old:
                clears += old["clears"]
                best = max(best, old["tier_best"] or 0)
            await db.execute(
                "INSERT INTO bk_tribulation(uid,last_ts,clears,tier_best) VALUES (?,?,?,?) "
                "ON CONFLICT(uid) DO UPDATE SET last_ts=excluded.last_ts, clears=excluded.clears, tier_best=excluded.tier_best",
                (b.uid, now, clears, best))
            await quests.track(db, b.uid, "tribulation", 1, now)

            if b.mode == "practice":
                await check_cd(db, b.uid, "trib_practice_cd", now, "Luyện Kiếp")
                if await daily_count(db, b.uid, "trib_practice", now) >= config.TRI_PRACTICE_TURNS:
                    raise GameError("Hết lượt Luyện Kiếp hôm nay (4 lượt/ngày, làm mới lúc 0h).")
                await cd_set(db, b.uid, "trib_practice_cd", config.TRI_PRACTICE_CD, now)
                await daily_incr(db, b.uid, "trib_practice", now, 1)
                if b.won:
                    money = int(tier_row[7] * config.TRI_PRACTICE_MONEY)
                    exp = int(config.exp_req(prof.level) * tier_row[6])
                    tid = await economy.queue_reward(db, b.uid, money, f"Luyện Kiếp tầng {b.tier}", "tribulation", f"t{b.tier}")
                    settle_ids.append(tid)
                    await cultivation.grant_exp(db, b.uid, exp, now)
                    drop_chance = config.TRI_PRACTICE_DROP + b.tier * 0.01
                    drops = []
                    if random.random() < drop_chance:
                        from .inventory import grant_item
                        if await grant_item(db, b.uid, "kiep_van_tinh", 1):
                            drops.append(items.CATALOG["kiep_van_tinh"].label)
                    hp_after = prof.hp
                    result.update(money=money, exp=exp, drops=drops)
                else:
                    hp_after = max(1, prof.hp - int(prof.stats.hp * config.TRI_PRACTICE_HP_LOSS))
                    result.update(money=0, exp=0, drops=[])
                await save_vitals(db, b.uid, hp_after, prof.qi, now)
                from .pve import record_battle
                await record_battle(db, "tribulation", b.uid, None, f"Luyện Kiếp • {tier_row[1]}", "win" if b.won else "lose",
                                    b.wave, result.get("exp", 0), result.get("money", 0), b.log, now)
            else:
                # ---------------- ĐỘT PHÁ qua Thiên Kiếp ----------------
                if not cultivation.ready_to_break(prof.level, prof.exp):
                    raise GameError("Trạng thái đột phá đã thay đổi (EXP không đủ nữa). Lôi kiếp đã tiêu tán.")
                if prof.level >= config.MAX_LEVEL:
                    raise GameError("Bạn đã ở cảnh giới cao nhất.")
                cost = int(prof.max_qi * config.BREAK_QI_COST)
                if prof.qi < cost:
                    raise GameError(f"Không đủ linh lực đột phá (cần {cost:,}, có {prof.qi:,}). Lôi kiếp đã tiêu tán.")
                await check_cd(db, b.uid, "break", now, "Đột phá")
                break_effect = (prof.effect("break") or {}).get("value", 0.0) + (prof.effect("guardian") or {}).get("value", 0.0)
                pet = await systems.pet_row(db, b.uid)
                pet_break = config.pet_buff(pet["skill"], pet["level"], pet["stars"]) if pet and pet["skill"] == "break" else 0.0
                inherit = (await systems.inheritance_row(b.uid)) or ("", 0)
                tier_bonus = max(0, b.tier - config.tribulation_base_tier(prof.level)) * config.TRI_TIER_BONUS_CHANCE
                chance = config.break_chance(prof.level, prof.row["pity"],
                                             break_effect + pet_break + systems.inheritance_break_bonus(inherit[0]) + tier_bonus)
                await db.execute("DELETE FROM game_effects WHERE user_id=? AND kind IN ('break','guardian')", (b.uid,))
                await cd_set(db, b.uid, "break", config.CD["break"], now)
                ok = b.won and random.random() < chance
                if ok:
                    level = prof.level + 1
                    await db.execute("UPDATE game_players SET level=?, realm=?, stage=?, exp=0, pity=0 WHERE user_id=?",
                                     (level, config.realm_of(level), config.stage_of(level), b.uid))
                    new = await load_profile(db, b.uid, now)
                    await save_vitals(db, b.uid, new.stats.hp, max(0, prof.qi - cost), now)
                    money = int(tier_row[7] * tier_row[5])
                    tid = await economy.queue_reward(db, b.uid, money, f"Vượt {tier_row[1]} đột phá", "tribulation", f"t{b.tier}")
                    settle_ids.append(tid)
                    drops = []
                    if random.random() < config.TRI_KIEP_TINH_CHANCE + b.tier * config.TRI_KIEP_TINH_PER_TIER:
                        from .inventory import grant_item
                        if await grant_item(db, b.uid, "kiep_van_tinh", 1):
                            drops.append(items.CATALOG["kiep_van_tinh"].label)
                    await quests.refresh(db, b.uid, now)
                    from .pve import record_battle
                    await record_battle(db, "tribulation", b.uid, None, f"Đột phá • {tier_row[1]}", "win",
                                        b.wave, 0, money, b.log, now)
                    result.update(ok=True, chance=chance, money=money, drops=drops, level=level,
                                  label=config.realm_label(level), tier_bonus=tier_bonus)
                else:
                    if prof.effect("protect") is not None:
                        await db.execute("DELETE FROM game_effects WHERE user_id=? AND kind='protect'", (b.uid,))
                        loss_txt = "📜 **Hộ Đạo Phù** tỏa sáng — bạn không mất gì."
                        hp_after, loss = prof.hp, 0
                    else:
                        loss = int(config.exp_req(prof.level) * config.BREAK_FAIL_EXP_LOSS)
                        await db.execute("UPDATE game_players SET exp=MAX(0, exp-?) WHERE user_id=?", (loss, b.uid))
                        hp_after = max(1, int(prof.hp * (1 - config.BREAK_FAIL_HP_LOSS)))
                        loss_txt = f"Mất **{loss:,} EXP** và {int(config.BREAK_FAIL_HP_LOSS * 100)}% HP."
                    await db.execute("UPDATE game_players SET pity=pity+1 WHERE user_id=?", (b.uid,))
                    await save_vitals(db, b.uid, hp_after, prof.qi, now)
                    from .pve import record_battle
                    await record_battle(db, "tribulation", b.uid, None, f"Đột phá • {tier_row[1]}", "lose",
                                        b.wave, 0, 0, b.log, now)
                    result.update(ok=False, chance=chance, loss=loss, loss_txt=loss_txt, tier_bonus=tier_bonus)
        await economy.settle(settle_ids)
    return result
