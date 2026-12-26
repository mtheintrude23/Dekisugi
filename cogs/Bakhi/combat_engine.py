"""Động cơ chiến đấu theo lượt (thuần logic, không phụ thuộc Discord/DB nên dễ kiểm thử)."""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from . import config


@dataclass
class Fighter:
    name: str
    hp: int
    max_hp: int
    atk: float
    df: float
    spd: float
    crit: float = 0.05
    crit_dmg: float = 1.5
    dodge: float = 0.03
    lifesteal: float = 0.0
    skills: list = field(default_factory=list)
    emoji: str = "🧑"
    status: dict = field(default_factory=dict)     # tên -> [số lượt còn lại, sức mạnh]
    art: dict | None = None                        # công pháp đang trang bị (xem congphap.py)
    art_cd: float = 1.0                            # lượt hồi chiêu còn lại (lẻ được cộng dồn: giảm hồi chiêu thấy rõ)
    lock_immune: bool = False                      # boss miễn khoá mana

    @property
    def alive(self) -> bool:
        return self.hp > 0


@dataclass
class Result:
    winner: str            # "a" | "b" | "draw"
    rounds: int
    log: list
    a_hp: int
    b_hp: int
    dmg_a: int             # tổng sát thương a gây ra
    dmg_b: int


def _hit(att: Fighter, dfn: Fighter, rng: random.Random, mult: float = 1.0) -> tuple[int, bool, bool]:
    """Trả về (sát thương, né, chí mạng)."""
    if rng.random() < dfn.dodge:
        return 0, True, False
    atk = att.atk
    if "weaken" in att.status:
        atk *= att.status["weaken"][1]
    if "enrage" in att.status:
        atk *= att.status["enrage"][1]
    raw = atk * mult * rng.uniform(0.9, 1.1)
    crit = rng.random() < att.crit
    if crit:
        raw *= att.crit_dmg
    dmg = raw * raw / (raw + dfn.df * 0.8)
    dmg = max(dmg, raw * 0.05)
    if "ward" in dfn.status:
        dmg *= 1 - dfn.status["ward"][1]
    return max(1, int(dmg)), False, crit


def simulate(a: Fighter, b: Fighter, rng: random.Random | None = None, max_rounds: int | None = None) -> Result:
    rng = rng or random.Random()
    max_rounds = max_rounds or config.MAX_ROUNDS
    log: list[str] = []
    dmg_a = dmg_b = 0
    rounds = 0

    def cast_art(att: Fighter, dfn: Fighter, att_is_a: bool) -> None:
        """Thi triển công pháp: sát thương, hồi máu, hút máu, khoá mana, hộ thể, buff/debuff, giảm hồi chiêu."""
        nonlocal dmg_a, dmg_b
        art = att.art
        overshoot = min(0.0, att.art_cd)             # phần lẻ thừa của lượt trước được cộng dồn
        parts = [f"{art['emoji']} {att.name} thi triển công pháp **{art['name']}**!"]
        fx = art["fx"]
        if "dmg" in fx:
            d, dodged, crit = _hit(att, dfn, rng, fx["dmg"])
            if dodged:
                parts.append(f"💨 {dfn.name} né được!")
            else:
                dfn.hp = max(0, dfn.hp - d)
                if att_is_a:
                    dmg_a += d
                else:
                    dmg_b += d
                parts.append(f"{'💥' if crit else '⚔️'} **{d:,}** sát thương{' (chí mạng!)' if crit else ''} "
                             f"[{dfn.name}: {dfn.hp:,}/{dfn.max_hp:,}]")
                if "drain" in fx:
                    h = max(1, int(d * fx["drain"]))
                    att.hp = min(att.max_hp, att.hp + h)
                    parts.append(f"🩸 hút **{h:,}** HP")
        if "heal" in fx:
            h = int(att.max_hp * fx["heal"])
            att.hp = min(att.max_hp, att.hp + h)
            parts.append(f"💚 hồi **{h:,}** HP")
        if "ward" in fx:
            att.status["ward"] = [fx["ward"][0], fx["ward"][1]]
            parts.append(f"🛡️ hộ thể giảm {fx['ward'][1]:.0%} sát thương")
        if "enrage" in fx:
            att.status["enrage"] = [fx["enrage"][0] + 1, fx["enrage"][1]]
            parts.append("😡 sức mạnh tăng!")
        if "cdr" in fx:
            att.status["cdr"] = [fx["cdr"][0], fx["cdr"][1]]
            parts.append(f"⏱️ giảm **{fx['cdr'][1]:.0%}** thời gian hồi chiêu")
        cdr = att.status["cdr"][1] if "cdr" in att.status else 0.0
        att.art_cd = art["cd"] * (1.0 - cdr) + overshoot
        if dfn.alive:
            if "lock" in fx:
                if dfn.lock_immune:
                    parts.append(f"🛑 {dfn.name} miễn nhiễm khoá mana")
                else:
                    dfn.status["lock"] = [fx["lock"], 0]
                    parts.append(f"🔒 {dfn.name} bị **khoá mana** — không thể đánh thường hay dùng chiêu!")
            if "bleed" in fx:
                dfn.status["bleed"] = [fx["bleed"][0], max(1, att.atk * fx["bleed"][1])]
                parts.append("🩸 gây chảy máu")
            if "weaken" in fx:
                dfn.status["weaken"] = [fx["weaken"][0], fx["weaken"][1]]
                parts.append("📉 làm suy yếu đối thủ")
        log.append("\n".join(parts))

    def act(att: Fighter, dfn: Fighter, att_is_a: bool, rnd: int) -> None:
        nonlocal dmg_a, dmg_b
        # hiệu ứng đầu lượt
        if "bleed" in att.status:
            d = max(1, int(att.status["bleed"][1]))
            att.hp -= d
            log.append(f"🩸 {att.name} chảy máu mất **{d:,}** HP")
            if not att.alive:
                return
        stunned = "stun" in att.status
        locked = "lock" in att.status
        for k in list(att.status):
            att.status[k][0] -= 1
            if att.status[k][0] <= 0:
                del att.status[k]
        if att.art:                                   # mỗi lượt của mình trôi qua 1 lượt hồi chiêu
            att.art_cd -= 1.0
        if locked:
            log.append(f"🔒 {att.name} bị **khoá mana** — không thể đánh thường hay dùng chiêu, mất lượt")
            return
        if stunned:
            log.append(f"💫 {att.name} bị choáng, mất lượt")
            return
        if att.art and att.art_cd <= 0:
            cast_art(att, dfn, att_is_a)
            return
        skill = next((s for s in att.skills if rng.random() < s["chance"]), None)
        kind = skill["kind"] if skill else "basic"
        if kind == "heal":
            h = int(att.max_hp * skill["power"])
            att.hp = min(att.max_hp, att.hp + h)
            log.append(f"💚 {att.name} dùng **{skill['name']}**, hồi {h:,} HP")
            return
        if kind == "enrage":
            att.status["enrage"] = [3, skill["power"]]
            log.append(f"😡 {att.name} dùng **{skill['name']}**, sức mạnh tăng!")
            return
        mult = skill["power"] if kind == "strike" else (0.8 if kind in ("stun", "bleed", "weaken") else 1.0)
        d, dodged, crit = _hit(att, dfn, rng, mult)
        tag = f"**{skill['name']}**" if skill else "đánh thường"
        if dodged:
            log.append(f"💨 {dfn.name} né được đòn {tag} của {att.name}")
            return
        dfn.hp = max(0, dfn.hp - d)
        if att_is_a:
            dmg_a += d
        else:
            dmg_b += d
        log.append(f"{'💥' if crit else '⚔️'} {att.name} {tag} → **{d:,}** sát thương{' (chí mạng!)' if crit else ''} "
                   f"[{dfn.name}: {dfn.hp:,}/{dfn.max_hp:,}]")
        if att.lifesteal > 0 and d > 0:
            h = max(1, int(d * att.lifesteal))
            att.hp = min(att.max_hp, att.hp + h)
        if skill and dfn.alive:
            if kind == "stun":
                dfn.status["stun"] = [1, 0]
            elif kind == "bleed":
                dfn.status["bleed"] = [3, max(1, att.atk * skill["power"])]
            elif kind == "weaken":
                dfn.status["weaken"] = [3, skill["power"]]

    while a.alive and b.alive and rounds < max_rounds:
        rounds += 1
        log.append(f"— Hiệp {rounds} —")
        first_is_a = a.spd > b.spd or (a.spd == b.spd and rng.random() < 0.5)
        order = [(a, b, True), (b, a, False)] if first_is_a else [(b, a, False), (a, b, True)]
        for att, dfn, is_a in order:
            if not (a.alive and b.alive):
                break
            act(att, dfn, is_a, rounds)
    if a.alive and not b.alive:
        winner = "a"
    elif b.alive and not a.alive:
        winner = "b"
    elif not a.alive and not b.alive:
        winner = "draw"
    else:                                     # hết hiệp: bên còn nhiều % HP hơn thắng
        ra, rb = a.hp / a.max_hp, b.hp / b.max_hp
        winner = "draw" if abs(ra - rb) < 1e-9 else ("a" if ra > rb else "b")
    return Result(winner, rounds, log, max(0, a.hp), max(0, b.hp), dmg_a, dmg_b)


def fighter_from_profile(name: str, stats, hp: int | None = None, emoji: str = "🧑") -> Fighter:
    return Fighter(name=name, hp=stats.hp if hp is None else max(1, hp), max_hp=stats.hp, atk=stats.atk, df=stats.df,
                   spd=stats.spd, crit=stats.crit, crit_dmg=stats.crit_dmg, dodge=stats.dodge,
                   lifesteal=stats.lifesteal, emoji=emoji)


def fighter_from_monster(name: str, emoji: str, st: dict, skills: list, hp: int | None = None) -> Fighter:
    h = st["hp"] if hp is None else hp
    return Fighter(name=name, hp=h, max_hp=h, atk=st["atk"], df=st["df"], spd=st["spd"], crit=st.get("crit", 0.05),
                   dodge=st.get("dodge", 0.03), skills=[dict(s) for s in skills], emoji=emoji)
