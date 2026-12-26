"""Hồ sơ người chơi: tạo mới, chỉ số tổng hợp, hồi phục HP/linh lực, cooldown, hiệu ứng."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import config, items
from .database import GameError, connect, many, now as _now, one


@dataclass
class Stats:
    hp: int
    atk: int
    df: int
    spd: int
    crit: float
    dodge: float
    lifesteal: float
    crit_dmg: float = 1.5


@dataclass
class Profile:
    uid: int
    row: dict
    stats: Stats
    equipment: dict          # slot -> item_id
    effects: dict            # kind -> {"value", "expires_ts"}
    hp: int
    qi: int
    max_qi: int
    now: int
    inventory: dict = field(default_factory=dict)

    level = property(lambda s: s.row["level"])
    exp = property(lambda s: s.row["exp"])
    name = property(lambda s: s.row["name"])
    realm = property(lambda s: s.row["realm"])
    stage = property(lambda s: s.row["stage"])

    @property
    def label(self) -> str:
        return config.realm_label(self.level)

    def effect(self, kind: str) -> dict | None:
        e = self.effects.get(kind)
        if e and (e["expires_ts"] == 0 or e["expires_ts"] > self.now):
            return e
        return None


def compute_stats(level: int, equip_ids, effects: dict, now: int) -> Stats:
    b = config.base_stats(level)
    hp, atk, df, spd = b["hp"], b["atk"], b["df"], b["spd"]
    crit, dodge, ls = b["crit"], b["dodge"], b["lifesteal"]
    for iid in equip_ids:
        it = items.CATALOG.get(iid)
        if not it:
            continue
        s = it.stats
        hp += s.get("hp", 0)
        atk += s.get("atk", 0)
        df += s.get("def", 0)
        spd += s.get("spd", 0)
        crit += s.get("crit", 0)
        dodge += s.get("dodge", 0)
        ls += s.get("lifesteal", 0)
    pct = {"hp": 0.0, "atk": 0.0, "def": 0.0}
    for kind, e in effects.items():
        if e["expires_ts"] and e["expires_ts"] <= now:
            continue
        if kind in ("atk", "def"):
            pct[kind] += e["value"]
        elif kind.startswith("perm:"):
            it = items.CATALOG.get(kind[5:])
            if it and it.use:
                for k, v in it.use.get("perm", {}).items():
                    pct[k] = pct.get(k, 0) + v
    cap = config.STAT_PCT_CAP
    hp = int(hp * (1 + min(cap, pct["hp"])))
    atk = int(atk * (1 + min(cap, pct["atk"])))
    df = int(df * (1 + min(cap, pct["def"])))
    return Stats(hp=max(1, hp), atk=max(1, atk), df=max(0, df), spd=max(1, spd),
                 crit=min(config.CRIT_CAP, crit), dodge=min(config.DODGE_CAP, dodge),
                 lifesteal=min(config.LIFESTEAL_CAP, ls), crit_dmg=b["crit_dmg"])


def regen_values(row: dict, max_hp: int, max_qi: int, now: int) -> tuple[int, int]:
    dt = max(0, now - row["regen_ts"])
    hp = min(max_hp, row["hp"] + int(max_hp * dt / config.HP_REGEN_SECS))
    qi = min(max_qi, row["qi"] + int(max_qi * dt / config.QI_REGEN_SECS))
    return max(0, hp), max(0, qi)


async def load_profile(db, uid: int, now: int | None = None) -> Profile | None:
    now = now or _now()
    r = await one(db, "SELECT * FROM game_players WHERE user_id=?", (uid,))
    if not r:
        return None
    row = dict(r)
    eq = {x["slot"]: x["item_id"] for x in await many(db, "SELECT slot,item_id FROM game_equipment WHERE user_id=?", (uid,))}
    eff = {x["kind"]: {"value": x["value"], "expires_ts": x["expires_ts"]}
           for x in await many(db, "SELECT kind,value,expires_ts FROM game_effects WHERE user_id=?", (uid,))}
    stats = compute_stats(row["level"], eq.values(), eff, now)
    mq = config.max_qi(row["level"])
    hp, qi = regen_values(row, stats.hp, mq, now)
    return Profile(uid, row, stats, eq, eff, hp, qi, mq, now)


async def get_profile(uid: int) -> Profile | None:
    async with connect() as db:
        return await load_profile(db, uid)


async def require_profile(uid: int) -> Profile:
    p = await get_profile(uid)
    if not p:
        raise GameError("Bạn chưa có nhân vật. Hãy dùng `/luyenbakhi khi` để bắt đầu tu luyện!")
    return p


async def ensure_player(uid: int, name: str) -> tuple[Profile, bool]:
    from .database import tx
    t = _now()
    b = config.base_stats(1)
    async with tx() as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO game_players(user_id,name,hp,qi,regen_ts,created_ts,last_action_ts) VALUES (?,?,?,?,?,?,?)",
            (uid, name[:64], b["hp"], config.max_qi(1), t, t, t))
        created = cur.rowcount == 1
        if not created:
            await db.execute("UPDATE game_players SET name=?, last_action_ts=? WHERE user_id=?", (name[:64], t, uid))
        prof = await load_profile(db, uid, t)
    return prof, created


async def save_vitals(db, uid: int, hp: int, qi: int, now: int | None = None) -> None:
    await db.execute("UPDATE game_players SET hp=?, qi=?, regen_ts=?, last_action_ts=? WHERE user_id=?",
                     (max(0, int(hp)), max(0, int(qi)), now or _now(), now or _now(), uid))


# ----------------------------------------------------------------------------------------------
# Cooldown & bộ đếm theo ngày
# ----------------------------------------------------------------------------------------------
async def cd_remaining(db, uid: int, key: str, now: int) -> int:
    r = await one(db, "SELECT until_ts FROM game_cooldowns WHERE user_id=? AND key=?", (uid, key))
    return max(0, r["until_ts"] - now) if r else 0


async def cd_set(db, uid: int, key: str, secs: int, now: int) -> None:
    await db.execute(
        "INSERT INTO game_cooldowns(user_id,key,until_ts,value) VALUES (?,?,?,0) "
        "ON CONFLICT(user_id,key) DO UPDATE SET until_ts=excluded.until_ts", (uid, key, now + secs))


async def check_cd(db, uid: int, key: str, now: int, label: str) -> None:
    left = await cd_remaining(db, uid, key, now)
    if left > 0:
        raise GameError(f"⏳ {label} còn hồi **{left}s** nữa.")


def next_midnight_vn(now: int) -> int:
    from datetime import datetime, timedelta
    d = datetime.fromtimestamp(now, config.VN)
    nxt = (d + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(nxt.timestamp())


def day_key(now: int) -> str:
    from datetime import datetime
    return datetime.fromtimestamp(now, config.VN).strftime("%Y%m%d")


async def daily_count(db, uid: int, key: str, now: int) -> int:
    r = await one(db, "SELECT until_ts, value FROM game_cooldowns WHERE user_id=? AND key=?", (uid, key))
    return r["value"] if r and r["until_ts"] > now else 0


async def daily_incr(db, uid: int, key: str, now: int, n: int = 1) -> int:
    cur = await daily_count(db, uid, key, now) + n
    await db.execute(
        "INSERT INTO game_cooldowns(user_id,key,until_ts,value) VALUES (?,?,?,?) "
        "ON CONFLICT(user_id,key) DO UPDATE SET until_ts=excluded.until_ts, value=excluded.value",
        (uid, key, next_midnight_vn(now), cur))
    return cur
