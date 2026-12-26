"""V2 — Các hệ thống mở rộng Luyện Bá Khí, bản logic thật:
Tông Môn, Linh Thú (kỹ năng + tiến hóa), Bí Cảnh, Truyền Thừa, Tháp Vô Tận (đánh thật theo tầng),
Bế Quan (nhiều thời lượng + Hương), Động Phủ và Ma Tôn.
Dữ liệu nằm trong SQLite hiện có (bảng bk_*), tiền đi qua economy (Wallet) — không tạo ví thứ hai.
"""
from __future__ import annotations

import random
import time

from . import combat_engine as ce
from . import config, congphap, database, economy, items, players, quests
from .database import GameError, connect, guard, many, now as _now, one, tx
from .inventory import grant_item, take_item
from .players import (check_cd, cd_remaining, cd_set, daily_count, daily_incr,
                      load_profile, require_profile, save_vitals)

# ----------------------------------------------------------------------------------------------
# Khởi tạo & nâng cấp schema (giữ dữ liệu cũ của người chơi)
# ----------------------------------------------------------------------------------------------
SCHEMA = '''
CREATE TABLE IF NOT EXISTS bk_sects(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT UNIQUE,leader INTEGER,level INTEGER DEFAULT 1,created INTEGER);
CREATE TABLE IF NOT EXISTS bk_sect_members(uid INTEGER PRIMARY KEY,sect_id INTEGER REFERENCES bk_sects(id),role TEXT DEFAULT 'member',joined INTEGER);
CREATE TABLE IF NOT EXISTS bk_pets(uid INTEGER PRIMARY KEY,name TEXT,level INTEGER DEFAULT 1,xp INTEGER DEFAULT 0,rarity INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS bk_inheritance(uid INTEGER PRIMARY KEY,path TEXT,level INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS bk_tower(uid INTEGER PRIMARY KEY,floor INTEGER DEFAULT 0,season TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS bk_meditation(uid INTEGER PRIMARY KEY,start_ts INTEGER,seconds INTEGER,claimed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS bk_caves(uid INTEGER PRIMARY KEY,level INTEGER DEFAULT 1,last_claim INTEGER);
CREATE TABLE IF NOT EXISTS bk_season(uid INTEGER PRIMARY KEY,season TEXT,wins INTEGER DEFAULT 0,losses INTEGER DEFAULT 0,points INTEGER DEFAULT 1000);
CREATE TABLE IF NOT EXISTS bk_demon_damage(uid INTEGER PRIMARY KEY,season TEXT,damage INTEGER DEFAULT 0,hits INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS bk_tribulation(uid INTEGER PRIMARY KEY,last_ts INTEGER DEFAULT 0,clears INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS bk_realm_runs(uid INTEGER PRIMARY KEY,last_ts INTEGER DEFAULT 0,successes INTEGER DEFAULT 0);
'''

PET_SPECIES = {  # (tên, emoji) theo phẩm chất 1..5
    1: [("Thanh Lân Thú", "🦌"), ("Hỏa Hồ", "🦊"), ("Lôi Thử", "🐿️")],
    2: [("Lôi Ưng", "🦅"), ("Huyền Quy", "🐢"), ("Bạch Lang", "🐺")],
    3: [("Tử Diễm Hầu", "🐒"), ("Băng Giác Xà", "🐍"), ("Kim Dực Điêu", "🦉")],
    4: [("Cửu U Ma Lang", "🐺"), ("Hỏa Kỳ Lân", "🦄"), ("Thanh Loan", "🦚")],
    5: [("Kim Long", "🐉"), ("Hỗn Độn Cổ Thú", "🐙"), ("Thái Cổ Thần Phượng", "🦅")],
}
INHERITANCES = {"kiem": ("Kiếm Đạo", 0.12), "the": ("Thể Tu", 0.10), "ma": ("Ma Đạo", 0.13),
                "khonggian": ("Không Gian Đạo", 0.08), "dan": ("Đan Đạo", 0.06)}


async def init() -> None:
    async with database.connect() as db:
        await db.executescript(SCHEMA)
        await _col(db, "bk_pets", "stars", "INTEGER DEFAULT 1")
        await _col(db, "bk_pets", "skill", "TEXT DEFAULT ''")
        await _col(db, "bk_pets", "emoji", "TEXT DEFAULT '🐾'")
        await _col(db, "bk_tribulation", "tier_best", "INTEGER DEFAULT 0")
        await _col(db, "bk_tower", "best", "INTEGER DEFAULT 0")
        await _col(db, "bk_tower", "claimed_week", "TEXT DEFAULT ''")
        await _col(db, "bk_meditation", "boost", "REAL DEFAULT 1.0")
        await _col(db, "bk_sects", "fund", "INTEGER DEFAULT 0")
        await _col(db, "bk_realm_runs", "successes2", "INTEGER DEFAULT 0")


async def _col(db, table: str, col: str, decl: str) -> None:
    cur = await db.execute(f"PRAGMA table_info({table})")
    cols = [r[1] for r in await cur.fetchall()]
    if col not in cols:
        try:
            await db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        except Exception:
            pass


def require(uid: int):
    return require_profile(uid)


# ----------------------------------------------------------------------------------------------
# Linh Thú V2: kỹ năng theo thú, cấp bằng Linh Quả, tiến hóa bằng Tiên Lộ
# ----------------------------------------------------------------------------------------------
async def pet_row(db, uid: int) -> dict | None:
    r = await one(db, "SELECT * FROM bk_pets WHERE uid=?", (uid,))
    if not r:
        return None
    row = dict(r)
    changed = False
    if not row.get("skill"):
        row["skill"] = random.choice(config.PET_SKILLS)
        changed = True
    if not row.get("stars"):
        row["stars"] = 1
        changed = True
    if not row.get("emoji") or row["emoji"] == "🐾":
        sp = random.choice(PET_SPECIES.get(row["rarity"], PET_SPECIES[1]))
        row["name"], row["emoji"] = sp
        changed = True
    if changed:
        await db.execute("UPDATE bk_pets SET skill=?, stars=?, name=?, emoji=? WHERE uid=?",
                         (row["skill"], row["stars"], row["name"], row["emoji"], uid))
    return row


async def pet_effect(uid: int, skill: str) -> float:
    """Hệ số buff của Linh Thú đang nuôi (0 nếu không có / khác kỹ năng)."""
    async with connect() as db:
        p = await pet_row(db, uid)
    if not p or p["skill"] != skill:
        return 0.0
    return config.pet_buff(p["skill"], p["level"], p["stars"])


def pet_text(p: dict) -> str:
    sname, semoji, sdesc = config.PET_SKILL_INFO[p["skill"]]
    buff = config.pet_buff(p["skill"], p["level"], p["stars"])
    need = config.PET_LEVEL_NEED(p["level"])
    star = "⭐" * p["stars"]
    return (f"{p['emoji']} **{p['name']}** {star}\n"
            f"Phẩm chất: **{config.PET_RARITY_NAMES[p['rarity']]}** • Cấp **{p['level']}** "
            f"• EXP {p['xp']}/{need:,}\n"
            f"{semoji} Kỹ năng **{sname}**: {sdesc} — hiện tại **+{buff:.1%}**")


async def pet_tame(uid: int) -> str:
    now = _now()
    async with guard(uid):
        async with tx() as db:
            await require_profile(uid)
            old = await one(db, "SELECT uid FROM bk_pets WHERE uid=?", (uid,))
            if old and config.PET_TAME_FREE:
                raise GameError("Bạn đã có Linh Thú rồi. Hãy nuôi lớn nó bằng **Linh Quả**!")
            rarity = random.choices([r for r, _ in config.PET_RARITY], weights=[w for _, w in config.PET_RARITY])[0]
            name, emoji = random.choice(PET_SPECIES[rarity])
            skill = random.choice(config.PET_SKILLS)
            if old:
                tx_id = await economy.charge(uid, config.PET_TAME_COST, "Thu phục Linh Thú mới", "pet", "tame")
                await db.execute("UPDATE bk_pets SET name=?,emoji=?,rarity=?,level=1,xp=0,stars=1,skill=? WHERE uid=?",
                                 (name, emoji, rarity, skill, uid))
                await db.execute(economy.mark_done_sql(), (now, tx_id))
                action = "thay thế"
            else:
                await db.execute("INSERT INTO bk_pets(uid,name,emoji,rarity,level,xp,stars,skill) VALUES (?,?,?,?,1,0,1,?)",
                                 (uid, name, emoji, rarity, skill))
                action = "thu phục"
    rn = config.PET_RARITY_NAMES[rarity]
    return (f"🐉 {action.title()} thành công **{emoji} {name}** — {rn}, kỹ năng **{config.PET_SKILL_INFO[skill][0]}**!"
            + (f"\n{config.MONEY} Cước thu phục: {config.PET_TAME_COST:,}." if old else "\n🎁 Lần đầu thu phục miễn phí."))


async def pet_feed(uid: int, qty: int = 1) -> str:
    now = _now()
    qty = max(1, min(int(qty), 99))
    async with guard(uid):
        async with tx() as db:
            p = await pet_row(db, uid)
            if not p:
                raise GameError("Bạn chưa có Linh Thú.")
            await take_item(db, uid, "linh_qua", qty)
            p["xp"] += config.PET_FEED_EXP * qty
            ups = 0
            while p["level"] < 99 and p["xp"] >= config.PET_LEVEL_NEED(p["level"]):
                p["xp"] -= config.PET_LEVEL_NEED(p["level"])
                p["level"] += 1
                ups += 1
            await db.execute("UPDATE bk_pets SET xp=?, level=? WHERE uid=?", (p["xp"], p["level"], uid))
    msg = f"🍎 Đã bồi dưỡng **{p['emoji']} {p['name']}** x{qty} Linh Quả."
    if ups:
        msg += f"\n🎉 Linh Thú lên **cấp {p['level']}**!"
    if p["level"] >= config.PET_EVOLVE_LEVEL and p["stars"] < config.PET_MAX_STARS:
        msg += "\n✨ Đủ cấp tiến hóa — dùng **Tiên Lộ** trong panel Linh Thú để tiến hóa!"
    return msg


async def pet_evolve(uid: int) -> str:
    now = _now()
    async with guard(uid):
        async with tx() as db:
            p = await pet_row(db, uid)
            if not p:
                raise GameError("Bạn chưa có Linh Thú.")
            if p["stars"] >= config.PET_MAX_STARS:
                raise GameError("Linh Thú đã đạt 5 sao — bất khả tiến hóa nữa.")
            if p["level"] < config.PET_EVOLVE_LEVEL:
                raise GameError(f"Linh Thú cần đạt **cấp {config.PET_EVOLVE_LEVEL}** để tiến hóa (hiện cấp {p['level']}).")
            await take_item(db, uid, "tien_lo", 1)
            p["stars"] += 1
            p["level"], p["xp"] = 1, 0
            await db.execute("UPDATE bk_pets SET stars=?, level=1, xp=0 WHERE uid=?", (p["stars"], uid))
    return (f"✨ **{p['emoji']} {p['name']}** tiến hóa thành công — {'⭐' * p['stars']}!\n"
            f"Kỹ năng **{config.PET_SKILL_INFO[p['skill']][0]}** mạnh hơn x{config.PET_STAR_MULT:.1f} mỗi sao, cấp hồi 1.")


# ----------------------------------------------------------------------------------------------
# Truyền Thừa V2: chọn đường đạo, +EXP tu luyện & +tỉ lệ đột phá
# ----------------------------------------------------------------------------------------------
async def inheritance_row(uid: int):
    async with connect() as db:
        r = await one(db, "SELECT path, level FROM bk_inheritance WHERE uid=?", (uid,))
    return (r["path"], r["level"]) if r else None


def inheritance_break_bonus(path: str | None) -> float:
    return config.INHERITANCE_BREAK if path else 0.0


async def inherit_pick(uid: int, path: str | None = None) -> str:
    await require_profile(uid)
    cur = await inheritance_row(uid)
    if path is None:
        if not cur:
            return "📜 Bạn chưa nhận Truyền Thừa. Chọn một con đường: **Kiếm Đạo / Thể Tu / Ma Đạo / Không Gian Đạo / Đan Đạo**."
        name = INHERITANCES[cur[0]][0]
        return (f"📜 Truyền Thừa: **{name}** (cấp {cur[1]})\n"
                f"Hiệu ứng: +{config.INHERITANCE_EXP:.0%} EXP tu luyện • +{config.INHERITANCE_BREAK:.0%} tỉ lệ đột phá.")
    if path not in INHERITANCES:
        raise GameError("Nhánh không hợp lệ: kiem / the / ma / khonggian / dan.")
    if cur:
        raise GameError(f"Bạn đã theo **{INHERITANCES[cur[0]][0]}** — đạo tâm bất diệt, không thể đổi.")
    async with tx() as db:
        await db.execute("INSERT INTO bk_inheritance(uid,path,level) VALUES (?,?,1)", (uid, path))
    return (f"✨ Nhận **{INHERITANCES[path][0]}**! Vĩnh viễn +{config.INHERITANCE_EXP:.0%} EXP tu luyện "
            f"và +{config.INHERITANCE_BREAK:.0%} tỉ lệ đột phá.")


# ----------------------------------------------------------------------------------------------
# Tông Môn V2: góp quỹ, tự động thăng cấp, buff EXP cho toàn môn
# ----------------------------------------------------------------------------------------------
async def sect_data(db, uid: int):
    return await one(db, "SELECT s.*, m.role FROM bk_sect_members m JOIN bk_sects s ON s.id=m.sect_id WHERE m.uid=?", (uid,))


async def sect_exp_buff(uid: int) -> float:
    async with connect() as db:
        s = await sect_data(db, uid)
    if not s:
        return 0.0
    return min(config.SECT_EXP_BUFF_CAP, config.SECT_EXP_BUFF_PER_LEVEL * s["level"])


async def sect_info(uid: int) -> str:
    async with connect() as db:
        s = await sect_data(db, uid)
        if not s:
            return "🏯 Bạn chưa thuộc Tông Môn nào. Dùng lệnh `tong-mon` với tên để lập Tông Môn!"
        rows = await many(db, "SELECT m.uid, m.role, p.name FROM bk_sect_members m LEFT JOIN game_players p ON p.user_id=m.uid "
                              "WHERE m.sect_id=? ORDER BY m.joined LIMIT 10", (s["id"],))
        count = (await one(db, "SELECT COUNT(*) c FROM bk_sect_members WHERE sect_id=?", (s["id"],)))["c"]
    names = [("👑 " if m["role"] == "leader" else "• ") + (m["name"] or f"ID {m['uid']}") for m in rows]
    buff = min(config.SECT_EXP_BUFF_CAP, config.SECT_EXP_BUFF_PER_LEVEL * s["level"])
    return (f"🏯 **{s['name']}** — Cấp **{s['level']}** • {count} thành viên\n"
            f"💰 Quỹ tông môn: **{s['fund']:,}/{config.SECT_LEVEL_UP_FUND:,}** {config.MONEY} (đủ quỹ tự thăng cấp)\n"
            f"🌀 Buff toàn môn: **+{buff:.0%} EXP**\n"
            f"👥 Thành viên: {', '.join(names) or '—'}")


async def sect_create(uid: int, name: str) -> str:
    await require_profile(uid)
    async with tx() as db:
        m = await sect_data(db, uid)
        if m:
            raise GameError("Bạn đã ở trong một Tông Môn rồi.")
        name = " ".join(str(name).split())[:40]
        if len(name) < 2:
            raise GameError("Tên Tông Môn cần ít nhất 2 ký tự.")
        try:
            cur = await db.execute("INSERT INTO bk_sects(name,leader,created,fund) VALUES(?,?,?,0)", (name, uid, _now()))
        except Exception:
            raise GameError("Tên Tông Môn đã tồn tại.")
        await db.execute("INSERT INTO bk_sect_members(uid,sect_id,role,joined) VALUES(?,?,'leader',?)",
                         (uid, cur.lastrowid, _now()))
    return f"🏯 Lập Tông Môn **{name}** thành công! Mời đạo hữu cùng gia nhập và góp quỹ thăng cấp."


async def sect_contribute(uid: int, amount: int) -> str:
    now = _now()
    if isinstance(amount, bool) or not isinstance(amount, int) or amount < config.SECT_CONTRIB_MIN:
        raise GameError(f"Mức góp tối thiểu là {config.SECT_CONTRIB_MIN:,} {config.MONEY}.")
    async with guard(uid):
        async with connect() as db:
            s = await sect_data(db, uid)
            if not s:
                raise GameError("Bạn chưa thuộc Tông Môn nào.")
        tx_id = await economy.charge(uid, amount, f"Góp quỹ Tông Môn {s['name']}", "sect", str(s["id"]))
        try:
            async with tx() as db:
                s = await sect_data(db, uid)
                if not s:
                    raise GameError("Tông Môn không còn tồn tại.")
                fund = s["fund"] + amount
                level = s["level"]
                ups = 0
                while fund >= config.SECT_LEVEL_UP_FUND and level < 20:
                    fund -= config.SECT_LEVEL_UP_FUND
                    level += 1
                    ups += 1
                await db.execute("UPDATE bk_sects SET fund=?, level=? WHERE id=?", (fund, level, s["id"]))
                await db.execute(economy.mark_done_sql(), (now, tx_id))
        except Exception as e:
            refunded = await economy.refund(tx_id, "Hoàn tiền góp quỹ lỗi")
            msg = str(e) if isinstance(e, GameError) else "Không thể góp quỹ lúc này."
            raise GameError(f"{msg} " + ("Tiền đã được hoàn lại." if refunded else ""))
    msg = f"💰 Đã góp **{amount:,}** {config.MONEY} vào quỹ **{s['name']}**."
    if ups:
        msg += f"\n🎉 Tông Môn thăng **cấp {level}**! Buff toàn môn +{min(config.SECT_EXP_BUFF_CAP, config.SECT_EXP_BUFF_PER_LEVEL * level):.0%} EXP."
    return msg


# ----------------------------------------------------------------------------------------------
# Bế Quan V2: 1/4/8/24 giờ, Ngưng Thần Hương x2, rời sớm nhận 60%
# ----------------------------------------------------------------------------------------------
async def seclusion_active(uid: int) -> bool:
    async with connect() as db:
        r = await one(db, "SELECT claimed FROM bk_meditation WHERE uid=?", (uid,))
    return bool(r and not r["claimed"])


async def seclusion_start(uid: int, seconds: int, use_incense: bool = False) -> str:
    now = _now()
    if seconds not in (3600, 4 * 3600, 8 * 3600, 24 * 3600):
        raise GameError("Thời lượng bế quan không hợp lệ.")
    async with guard(uid):
        async with tx() as db:
            await require_profile(uid)
            old = await one(db, "SELECT * FROM bk_meditation WHERE uid=?", (uid,))
            if old and not old["claimed"]:
                left = old["start_ts"] + old["seconds"] - now
                raise GameError(f"Bạn đang bế quan ({max(0, left) // 60} phút nữa). Hãy kiên tâm!")
            boost = 1.0
            incense_txt = ""
            if use_incense:
                await take_item(db, uid, "ngung_than_huong", 1)
                boost = config.SECLUSION_INCENSE_MULT
                incense_txt = "\n🕯️ **Ngưng Thần Hương** tỏa khói — EXP bế quan x2!"
            await db.execute(
                "INSERT INTO bk_meditation(uid,start_ts,seconds,claimed,boost) VALUES (?,?,?,0,?) "
                "ON CONFLICT(uid) DO UPDATE SET start_ts=excluded.start_ts, seconds=excluded.seconds, claimed=0, boost=excluded.boost",
                (uid, now, seconds, boost))
    hours = seconds // 3600
    return (f"🧘 Bắt đầu **Bế Quan {hours} giờ**. Đến giờ dùng **Nhận thành quả** để thu EXP + linh thạch."
            + incense_txt)


async def seclusion_claim(uid: int) -> str:
    now = _now()
    settle_ids = []
    async with guard(uid):
        async with tx() as db:
            row = await one(db, "SELECT * FROM bk_meditation WHERE uid=?", (uid,))
            if not row or row["claimed"]:
                raise GameError("Bạn chưa bắt đầu bế quan (hoặc đã nhận thành quả).")
            elapsed = max(60, now - row["start_ts"])
            early = elapsed < row["seconds"]
            hours = elapsed / 3600
            prof = await require_profile(uid)
            exp = int(config.exp_req(prof.level) * config.SECLUSION_EXP_PER_HOUR * hours * row["boost"])
            money = int((config.SECLUSION_MONEY_BASE + prof.level * config.SECLUSION_MONEY_PER_LEVEL) * hours)
            if early:
                factor = config.SECLUSION_EARLY_PENALTY
                exp = int(exp * factor)
                money = int(money * factor)
            await cultivation_grant(db, uid, exp, now)
            tid = await economy.queue_reward(db, uid, money, "Thưởng Bế Quan", "seclusion", None)
            settle_ids.append(tid)
            await db.execute("UPDATE bk_meditation SET claimed=1 WHERE uid=?", (uid,))
    await economy.settle(settle_ids)
    tag = " (rời sớm — nhận 60%)" if early else ""
    return (f"🧘 **Bế Quan kết thúc**{tag} sau {hours:.1f} giờ:\n"
            f"📈 +**{exp:,} EXP** • {config.MONEY} +**{money:,}**"
            + (f" • 🕯️ Hương x{row['boost']:.0f}" if row["boost"] > 1 else ""))


async def cultivation_grant(db, uid: int, amount: int, now: int) -> None:
    from .cultivation import grant_exp
    await grant_exp(db, uid, amount, now)


# ----------------------------------------------------------------------------------------------
# Bí Cảnh V2: 4 lượt/ngày, sự kiện thật (kho báu / quái / bẫy / tiền bối / truyền thừa / dược viên)
# ----------------------------------------------------------------------------------------------
async def realm_explore(uid: int) -> dict:
    now = _now()
    settle_ids = []
    async with guard(uid):
        async with tx() as db:
            prof = await require_profile(uid)
            await check_cd(db, uid, "realm", now, "Khám phá Bí Cảnh")
            used = await daily_count(db, uid, "realm", now)
            if used >= config.REALM_DAILY_TURNS:
                raise GameError("Hết lượt khám phá hôm nay (4 lượt/ngày, làm mới lúc 0h giờ VN).")
            await daily_incr(db, uid, "realm", now, 1)
            await cd_set(db, uid, "realm", config.REALM_CD, now)
            await db.execute("INSERT INTO bk_realm_runs(uid,last_ts) VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET last_ts=excluded.last_ts",
                             (uid, now))
            event = random.choices(["treasure", "monster", "trap", "mentor", "legacy", "garden"],
                                   weights=[25, 25, 15, 15, 10, 10])[0]
            out = {"event": event, "lines": [], "exp": 0, "money": 0, "drops": [], "hp": prof.hp, "buff": None}
            req = config.exp_req(prof.level)

            async def give_money(n: int, why: str) -> None:
                tid = await economy.queue_reward(db, uid, n, why, "realm", event)
                settle_ids.append(tid)

            if event == "treasure":
                out["money"] = int(req * config.REALM_MONEY_PCT * random.uniform(0.8, 1.5))
                out["exp"] = int(req * config.REALM_EXP_PCT)
                await cultivation_grant(db, uid, out["exp"], now)
                await give_money(out["money"], "Bí Cảnh: kho báu")
                out["lines"].append(f"💰 Lật tung đá vụn, tìm được rương cổ: **+{out['money']:,}** {config.MONEY} và **+{out['exp']:,} EXP**.")
                if random.random() < 0.15:
                    if await grant_item(db, uid, "ruong_bac", 1):
                        out["drops"].append(items.CATALOG["ruong_bac"].label)
            elif event == "monster":
                zone = next((z for z in reversed(config.ZONES) if z["req"] <= prof.level), config.ZONES[0])
                name, emoji, power, rar, skills = random.choice(zone["monsters"])
                st = config.monster_stats(zone, power)
                a = ce.fighter_from_profile(prof.name or "Bạn", prof.stats, prof.hp)
                await congphap.attach(db, uid, a)
                b = ce.fighter_from_monster(name, emoji, st, skills)
                res = ce.simulate(a, b)
                won = res.winner == "a"
                if won:
                    out["exp"] = int(config.pve_exp(zone, power) * 1.2)
                    out["money"] = int(config.pve_money(config.ZONES.index(zone), power) * 1.2)
                    await cultivation_grant(db, uid, out["exp"], now)
                    await give_money(out["money"], "Bí Cảnh: hạ yêu thú")
                    await db.execute("UPDATE game_players SET wins=wins+1, monster_kills=monster_kills+1 WHERE user_id=?", (uid,))
                    await quests.track(db, uid, "kill", 1, now)
                    await quests.track(db, uid, "win", 1, now)
                    out["lines"].append(f"⚔️ Gặp **{emoji} {name}** ({zone['name']}) — sau {res.rounds} hiệp, bạn hạ gục được!"
                                        f"\n📈 +{out['exp']:,} EXP • {config.MONEY} +{out['money']:,}")
                    if random.random() < config.pve_drop_chance(power):
                        if await grant_item(db, uid, zone["drop"], 1):
                            out["drops"].append(items.CATALOG[zone["drop"]].label)
                else:
                    hp_after = max(1, int(prof.stats.hp * (1 - config.REALM_LOSE_HP)))
                    out["hp"] = hp_after
                    out["lines"].append(f"👹 **{emoji} {name}** quá mạnh — bạn phải rút lui trong trọng thương "
                                        f"(mất {int(config.REALM_LOSE_HP * 100)}% HP).")
                out["lines"] += res.log[-3:]
            elif event == "trap":
                hp_after = max(1, int(prof.stats.hp * (1 - config.REALM_TRAP_HP)))
                out["hp"] = hp_after
                out["lines"].append(f"🪤 Trúng cấm chế cổ — may mà thoát được, mất {int(config.REALM_TRAP_HP * 100)}% HP.")
            elif event == "mentor":
                out["exp"] = int(req * config.REALM_MENTOR_EXP * random.uniform(0.8, 1.4))
                await cultivation_grant(db, uid, out["exp"], now)
                await db.execute(
                    "INSERT INTO game_effects(user_id,kind,value,expires_ts) VALUES (?,?,?,?) "
                    "ON CONFLICT(user_id,kind) DO UPDATE SET value=excluded.value, expires_ts=excluded.expires_ts",
                    (uid, "exp", config.REALM_MENTOR_BUFF, now + 3600))
                out["buff"] = f"🌀 Tiền bối chỉ điểm: +{config.REALM_MENTOR_BUFF:.0%} EXP trong 1 giờ"
                out["lines"].append(f"📜 Gặp **tàn hồn tiền bối** trong động phủ cổ — được trao truyền kinh nghiệm!"
                                    f"\n📈 +{out['exp']:,} EXP • 🌀 +{config.REALM_MENTOR_BUFF:.0%} EXP tu luyện 1 giờ.")
            elif event == "legacy":
                out["exp"] = int(req * config.REALM_LEGACY_EXP)
                await cultivation_grant(db, uid, out["exp"], now)
                out["lines"].append(f"🌠 Phát hiện **khoảng không gian truyền thừa** — đại năng để lại đạo vận!"
                                    f"\n📈 +{out['exp']:,} EXP")
                drops = []
                if random.random() < config.REALM_LEGACY_KIEP_TINH:
                    if await grant_item(db, uid, "kiep_van_tinh", 1):
                        drops.append(items.CATALOG["kiep_van_tinh"].label)
                if random.random() < 0.25:
                    if await grant_item(db, uid, "linh_qua", 2):
                        drops.append(f"{items.CATALOG['linh_qua'].label} x2")
                out["drops"] += drops
            else:  # garden
                hp_after = min(prof.stats.hp, prof.hp + int(prof.stats.hp * 0.5))
                out["hp"] = hp_after
                out["lines"].append("🌿 Dược viên cổ — ngấm linh khí, hồi 50% HP và tinh thần sảng khoái.")
            await save_vitals(db, uid, out["hp"], prof.qi, now)
            await quests.refresh(db, uid, now)
    await economy.settle(settle_ids)
    out["turns_left"] = max(0, config.REALM_DAILY_TURNS - used - 1)
    return out


# ----------------------------------------------------------------------------------------------
# Tháp Vô Tận V2: đánh thật theo tầng, boss mỗi 10 tầng, thưởng tuần theo kỷ lục
# ----------------------------------------------------------------------------------------------
def week_key(now: int | None = None) -> str:
    return time.strftime("%G-W%V", time.gmtime(now or _now()))


async def tower_info(uid: int) -> dict:
    now = _now()
    async with connect() as db:
        prof = await require_profile(uid)
        r = await one(db, "SELECT * FROM bk_tower WHERE uid=?", (uid,))
        row = dict(r) if r else {"uid": uid, "floor": 0, "season": "", "best": 0, "claimed_week": ""}
        top = await many(db, "SELECT t.uid, t.floor, p.name FROM bk_tower t LEFT JOIN game_players p ON p.user_id=t.uid "
                             "ORDER BY t.floor DESC, t.uid LIMIT 10")
        cd = await cd_remaining(db, uid, "tower", now)
    week = week_key(now)
    can_claim = row["best"] >= 5 and row["claimed_week"] != week
    return {"prof": prof, "floor": row["floor"], "best": row["best"], "claimed_week": row["claimed_week"],
            "week": week, "can_claim": can_claim, "cd": cd, "top": [dict(x) for x in top]}


async def tower_climb(uid: int) -> dict:
    now = _now()
    async with guard(uid):
        async with tx() as db:
            prof = await require_profile(uid)
            await check_cd(db, uid, "tower", now, "Leo Tháp")
            r = await one(db, "SELECT * FROM bk_tower WHERE uid=?", (uid,))
            cur_floor = r["floor"] if r else 0
            floor = cur_floor + 1
            if prof.hp < prof.stats.hp * config.MIN_HP_TO_FIGHT:
                raise GameError(f"❤️ HP quá thấp ({prof.hp:,}/{prof.stats.hp:,}) — hồi phục hoặc dùng đan trước khi leo tháp.")
            ref = config.tower_ref_level(floor)
            boss = floor % config.TOWER_BOSS_EVERY == 0
            power = (0.85 + floor * 0.012) * (config.TOWER_BOSS_POWER if boss else 1.0)
            zone = config.ZONES[min(len(config.ZONES) - 1, floor // 10)]
            name, emoji, _p, _r, skills = random.choice(zone["monsters"])
            b = config.base_stats(ref)
            k = power ** config.MON_POWER_EXP
            st = {"hp": int(b["hp"] * config.MON_HP_MULT * k), "atk": int(b["atk"] * config.MON_ATK_MULT * k),
                  "df": int(b["df"] * config.MON_DEF_MULT * k), "spd": int(b["spd"] * (0.8 + power * 0.2)),
                  "crit": 0.05, "dodge": 0.03}
            mname = (f"Boss • {name}" if boss else name)
            a = ce.fighter_from_profile(prof.name or "Bạn", prof.stats, prof.hp)
            await congphap.attach(db, uid, a)
            m = ce.fighter_from_monster(mname, emoji, st, skills)
            m.lock_immune = bool(boss)
            res = ce.simulate(a, m)
            won = res.winner == "a"
            out = {"floor": floor, "boss": boss, "won": won, "name": mname, "emoji": emoji, "rounds": res.rounds,
                   "log": res.log[-5:], "money": 0, "exp": 0, "drops": [], "hp": max(1, res.a_hp)}
            settle_ids = []
            if won:
                out["money"] = config.tower_money(floor, boss)
                out["exp"] = config.tower_exp(prof.level, floor, boss)
                tid = await economy.queue_reward(db, uid, out["money"], f"Tháp Vô Tận tầng {floor}", "tower", str(floor))
                settle_ids.append(tid)
                await cultivation_grant(db, uid, out["exp"], now)
                new_best = max(floor, (r["best"] if r else 0))
                if r:
                    await db.execute("UPDATE bk_tower SET floor=?, best=?, season=? WHERE uid=?", (floor, new_best, week_key(now), uid))
                else:
                    await db.execute("INSERT INTO bk_tower(uid,floor,best,season) VALUES (?,?,?,?)",
                                     (uid, floor, new_best, week_key(now)))
                if boss and random.random() < config.TOWER_DROP_CHANCE * 2:
                    drop = random.choice(config.TOWER_BOSS_DROP)
                    if await grant_item(db, uid, drop, 1):
                        out["drops"].append(items.CATALOG[drop].label)
                elif not boss and random.random() < config.TOWER_DROP_CHANCE:
                    drop = random.choice(config.TOWER_BOSS_DROP)
                    if await grant_item(db, uid, drop, 1):
                        out["drops"].append(items.CATALOG[drop].label)
                await db.execute("UPDATE game_players SET wins=wins+1 WHERE user_id=?", (uid,))
            else:
                out["hp"] = max(1, int(prof.stats.hp * config.DEFEAT_HP_PCT))
                await cd_set(db, uid, "tower", config.TOWER_LOSE_CD, now)
                await db.execute("UPDATE game_players SET losses=losses+1 WHERE user_id=?", (uid,))
            await save_vitals(db, uid, out["hp"], prof.qi, now)
            await quests.refresh(db, uid, now)
        await economy.settle(settle_ids)
    return out


async def tower_weekly(uid: int) -> str:
    now = _now()
    settle_ids = []
    async with guard(uid):
        async with tx() as db:
            await require_profile(uid)
            r = await one(db, "SELECT * FROM bk_tower WHERE uid=?", (uid,))
            best = r["best"] if r else 0
            week = week_key(now)
            if not r or best < 5:
                raise GameError("Cần đạt tối thiểu **tầng 5** để nhận thưởng tuần.")
            if r["claimed_week"] == week:
                raise GameError(f"Bạn đã nhận thưởng tuần **{week}** rồi. Hãy leo cao hơn!")
            money = min(config.TOWER_WEEKLY_CAP, best * config.TOWER_WEEKLY_MONEY_PER_FLOOR)
            exp = int(config.exp_req((await require_profile(uid)).level) * config.TOWER_WEEKLY_EXP_PCT * best)
            tid = await economy.queue_reward(db, uid, money, f"Thưởng tuần Tháp ({week}, tầng {best})", "tower_weekly", week)
            settle_ids.append(tid)
            await cultivation_grant(db, uid, exp, now)
            await db.execute("UPDATE bk_tower SET claimed_week=? WHERE uid=?", (week, uid))
    await economy.settle(settle_ids)
    return (f"🗓️ **Thưởng tuần {week}** — kỷ lục tầng **{best}**:\n"
            f"{config.MONEY} +**{money:,}** • 📈 +**{exp:,} EXP**")


# ----------------------------------------------------------------------------------------------
# Động Phủ V2: nâng cấp tốn tiền thật, thu hoạch theo giờ
# ----------------------------------------------------------------------------------------------
async def cave_view(uid: int) -> str:
    now = _now()
    async with connect() as db:
        await require_profile(uid)
        r = await one(db, "SELECT * FROM bk_caves WHERE uid=?", (uid,))
    if not r:
        return "🏡 Bạn chưa khai phá Động Phủ. Dùng nút **Khai phá** để có động phủ cấp 1 (miễn phí)."
    return (f"🏡 **Động Phủ cấp {r['level']}** • sản lượng **{config.CAVE_MONEY_PER_HOUR * r['level']:,} {config.MONEY}/giờ**\n"
            f"Thu hoạch tối đa {config.CAVE_MAX_HOURS} giờ, tối thiểu sau {config.CAVE_CLAIM_CD // 3600} giờ.")


async def cave_open(uid: int) -> str:
    now = _now()
    async with guard(uid):
        async with tx() as db:
            await require_profile(uid)
            r = await one(db, "SELECT * FROM bk_caves WHERE uid=?", (uid,))
            if r:
                raise GameError("Bạn đã khai phá Động Phủ rồi.")
            await db.execute("INSERT INTO bk_caves(uid,level,last_claim) VALUES (?,?,?)", (uid, 1, now))
    return "🏡 Khai phá **Động Phủ cấp 1** thành công! Đợi linh khí tụ lại rồi thu hoạch nhé."


async def cave_upgrade(uid: int) -> str:
    now = _now()
    async with guard(uid):
        async with connect() as db:
            r = await one(db, "SELECT * FROM bk_caves WHERE uid=?", (uid,))
            if not r:
                raise GameError("Hãy khai phá Động Phủ trước.")
            if r["level"] >= 20:
                raise GameError("Động Phủ đã đạt cấp tối đa (20).")
            cost = config.CAVE_UPGRADE_BASE * r["level"]
        tx_id = await economy.charge(uid, cost, f"Nâng cấp Động Phủ lên cấp {r['level'] + 1}", "cave", str(r["level"]))
        try:
            async with tx() as db:
                r2 = await one(db, "SELECT * FROM bk_caves WHERE uid=?", (uid,))
                if not r2 or r2["level"] != r["level"]:
                    raise GameError("Động Phủ vừa thay đổi, thử lại nhé.")
                await db.execute("UPDATE bk_caves SET level=level+1 WHERE uid=?", (uid,))
                await db.execute(economy.mark_done_sql(), (now, tx_id))
        except Exception as e:
            refunded = await economy.refund(tx_id, "Hoàn tiền nâng cấp Động Phủ")
            msg = str(e) if isinstance(e, GameError) else "Không thể nâng cấp lúc này."
            raise GameError(f"{msg} " + ("Tiền đã được hoàn lại." if refunded else ""))
    return f"🏡 Động Phủ thăng **cấp {r['level'] + 1}**! Sản lượng {config.CAVE_MONEY_PER_HOUR * (r['level'] + 1):,} {config.MONEY}/giờ."


async def cave_claim(uid: int) -> str:
    now = _now()
    settle_ids = []
    async with guard(uid):
        async with tx() as db:
            await require_profile(uid)
            r = await one(db, "SELECT * FROM bk_caves WHERE uid=?", (uid,))
            if not r:
                raise GameError("Hãy khai phá Động Phủ trước.")
            hours = (now - r["last_claim"]) / 3600
            if hours < config.CAVE_CLAIM_CD / 3600:
                raise GameError(f"Linh khí chưa đủ nồng — đợi thêm **{int(config.CAVE_CLAIM_CD / 3600 - hours)} giờ** nữa.")
            money = int(min(config.CAVE_MAX_HOURS, hours) * config.CAVE_MONEY_PER_HOUR * r["level"])
            tid = await economy.queue_reward(db, uid, money, "Động Phủ thu hoạch", "cave", None)
            settle_ids.append(tid)
            await db.execute("UPDATE bk_caves SET last_claim=? WHERE uid=?", (now, uid))
    await economy.settle(settle_ids)
    return f"🌿 Thu hoạch **{money:,} {config.MONEY}** linh khí sau {min(config.CAVE_MAX_HOURS, hours):.1f} giờ."


# ----------------------------------------------------------------------------------------------
# Ma Tôn V2: mỗi ngày 3 đòn, thưởng theo ATK, tích sát thương mùa
# ----------------------------------------------------------------------------------------------
async def demon_hit(uid: int) -> str:
    now = _now()
    settle_ids = []
    async with guard(uid):
        async with tx() as db:
            prof = await require_profile(uid)
            await check_cd(db, uid, "demon", now, "Đánh Ma Tôn")
            used = await daily_count(db, uid, "demon", now)
            if used >= config.DEMON_DAILY_HITS:
                raise GameError("Hôm nay bạn đã ra hết 3 đòn vào Ma Tôn. Mai đánh tiếp!")
            await daily_incr(db, uid, "demon", now, 1)
            await cd_set(db, uid, "demon", config.DEMON_HIT_CD, now)
            season = time.strftime("%Y-%m-%d", time.gmtime(now))
            dmg = max(1, int(prof.stats.atk * random.uniform(5, 12) * (1 + prof.stats.crit)))
            money = prof.stats.atk * config.DEMON_MONEY_PER_ATK
            tid = await economy.queue_reward(db, uid, money, "Đánh Ma Tôn", "demon", season)
            settle_ids.append(tid)
            await db.execute(
                "INSERT INTO bk_demon_damage(uid,season,damage,hits) VALUES(?,?,?,1) ON CONFLICT(uid) DO UPDATE SET "
                "season=excluded.season, damage=CASE WHEN bk_demon_damage.season=excluded.season THEN bk_demon_damage.damage+excluded.damage "
                "ELSE excluded.damage END, hits=CASE WHEN bk_demon_damage.season=excluded.season THEN bk_demon_damage.hits+1 ELSE 1 END",
                (uid, season, dmg))
            row = await one(db, "SELECT * FROM bk_demon_damage WHERE uid=?", (uid,))
            await save_vitals(db, uid, max(1, int(prof.hp * 0.98)), prof.qi, now)
            await quests.refresh(db, uid, now)
    await economy.settle(settle_ids)
    return (f"👑 **Ma Tôn gầm vang!** Bạn chém trúng **{dmg:,}** sát thương, nhận **{money:,}** {config.MONEY}.\n"
            f"Tổng sát thương hôm nay: **{row['damage']:,}** • Lượt còn lại: **{config.DEMON_DAILY_HITS - used - 1}**.")


# ----------------------------------------------------------------------------------------------
# PvP mùa (giữ nguyên logic cũ, phục vụ panel Thế Giới)
# ----------------------------------------------------------------------------------------------
async def season_info(uid: int) -> str:
    await require_profile(uid)
    season = time.strftime("%Y-%m", time.gmtime())
    async with connect() as db:
        row = await one(db, "SELECT * FROM bk_season WHERE uid=?", (uid,))
        if not row:
            await db.execute("INSERT INTO bk_season(uid,season) VALUES(?,?)", (uid, season))
            row = {"wins": 0, "losses": 0, "points": 1000, "season": season}
        elif row["season"] != season:
            async with tx() as db2:
                await db2.execute("UPDATE bk_season SET season=?,wins=0,losses=0,points=1000 WHERE uid=?", (season, uid))
            row = {"wins": 0, "losses": 0, "points": 1000, "season": season}
    return (f"🏆 **PvP mùa {season}**\nĐiểm mùa: **{row['points']}** • Thắng: **{row['wins']}** • Thua: **{row['losses']}**\n"
            "Dùng lệnh `/luyenba pvp` để thách đấu. Mùa được lưu riêng với Elo thường.")
