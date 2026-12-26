import discord

from ... import queries as q
from ...constants import BUILDINGS, RESOURCE_ICONS, UNIT_ICONS, UNITS
from ...systems.combat import army_power, raid_npc
from ...systems.marches import NEWBIE_PROTECTION, cancel_march, march_duration, start_march
from ...systems.military import upgrade_equipment
from ...utils import can_afford, fmt_cost, fmt_duration, fmt_num, now_ts
from . import register
from .core import DANGER, PRIMARY, SUCCESS, _P, _accent

RELATION_TEXT = {"neutral": "Trung lập", "peace": "🕊️ Hòa bình", "war": "⚔️ Chiến tranh", "truce": "🤝 Đình chiến"}
RESULT_TEXT = {"victory": "🏆 Thắng", "defeat": "💀 Thua", "draw": "🤝 Hòa", "cancelled": "↩️ Đã hủy"}


async def _power(app, rows=None):
    db, uid = app.game.database, app.owner_id
    army = await app.game.get_army(uid)
    rows = rows if rows is not None else [{"kind": k, "quantity": n} for k, n in army.items()]
    tech = await q.tech_levels(db, uid)
    equip = await q.equipment_levels(db, uid)
    return army, tech, equip, army_power(rows, tech, equipment=equip)


@register("army")
async def page_army(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    army, tech, equip, power = await _power(app)
    defense = army_power([{"kind": k, "quantity": n} for k, n in army.items()], tech, defense=True, equipment=equip)
    upkeep = sum(n * UNITS[k]["upkeep"].get("food", 0) for k, n in army.items())
    raid_cd = await q.cooldown(g.database, uid, "raid")
    ms = await q.marches(g.database, uid)
    out = sum(1 for m in ms if m["state"] == "marching")
    lines = ["## ⚔️ Quân đội"]
    for k, spec in UNITS.items():
        lv = equip.get(k, 0)
        lines.append(f"{UNIT_ICONS[k]} **{spec['name']}**: {fmt_num(army.get(k, 0))} · ⚔️{spec['attack']} 🛡️{spec['defense']} 💨{spec['speed']}" + (f" · 🔧Lv{lv}" if lv else ""))
    lines += ["", f"💪 Sức tấn công **{fmt_num(power)}** · 🛡️ Phòng thủ **{fmt_num(defense)}** · 🍖 Duy trì **{fmt_num(upkeep)}**/giờ"]
    if out:
        lines.append(f"🚩 Đang có **{out}** đội hành quân ngoài thành")
    if raid_cd:
        lines.append(f"⏳ Đột kích hồi chiêu — thử lại <t:{raid_cd}:R>")
    B = app.btn
    rows = [app.row(B("Huấn luyện", app.nav("recruit"), emoji="🛡️", style=PRIMARY), B("Trang bị", app.nav("equip"), emoji="⚒️"),
                    B("Hành quân PvP", app.nav("march"), emoji="🚩"), B("Báo cáo trận", app.nav("battles"), emoji="📜")),
            app.row(B("Đột kích NPC", app.act(lambda: raid_npc(g.database, uid), "army"), emoji="⚔️", style=DANGER, disabled=bool(raid_cd)))]
    return _P("\n".join(lines), rows, parent=("home", {}), accent=_accent(d))


@register("recruit")
async def page_recruit(app, unit="infantry", **_):
    g, uid, d = app.game, app.owner_id, app.kd
    spec = UNITS[unit]
    res = await g.get_resources(uid)
    army = await g.get_army(uid)
    blds = {b["kind"]: b["level"] for b in await g.get_buildings(uid)}
    need = spec["building"]
    has_b = blds.get(need, 0) >= 1
    per = spec["cost"]
    maxn = min(500, min((res.get(r, 0) // a for r, a in per.items()), default=0))
    lines = [f"## 🛡️ Huấn luyện · {UNIT_ICONS[unit]} {spec['name']}",
             f"Đang có: **{fmt_num(army.get(unit, 0))}** · ⚔️{spec['attack']} 🛡️{spec['defense']} 💨{spec['speed']}",
             f"Giá mỗi đơn vị: {fmt_cost(per)} · duy trì {spec['upkeep'].get('food', 0)} 🌾/giờ",
             f"Cần: **{BUILDINGS[need]['name']}** {'✅' if has_b else '❌ (chưa xây)'}",
             f"Tối đa huấn luyện được lúc này: **{maxn}**"]

    def make(n):
        n = int(n)
        return app.btn(f"×{n}", app.act(lambda: g.recruit(uid, unit, n)), emoji="🛡️", style=SUCCESS,
                       disabled=(not has_b or maxn < n))

    max_btn = app.btn(f"Tối đa ({maxn})", app.act(lambda: g.recruit(uid, unit, maxn)), emoji="💪", style=PRIMARY,
                      disabled=(not has_b or maxn < 1))

    async def pick(interaction, value):
        await app.go(interaction, "recruit", unit=value)

    opts = [(k, f"{s['name']} ({fmt_num(army.get(k, 0))})", fmt_cost(s["cost"]), UNIT_ICONS[k], k == unit) for k, s in UNITS.items()]
    rows = [app.row(app.select("Chọn loại quân", opts, pick)), app.row(make(1), make(10), make(50), make(100), max_btn)]
    if not has_b:
        rows.append(app.row(app.btn(f"Xây {BUILDINGS[need]['name']}", app.nav("building", kind=need, cat=BUILDINGS[need]["category"]), emoji="🏗️")))
    return _P("\n".join(lines), rows, parent=("army", {}), accent=_accent(d))


@register("equip")
async def page_equip(app, unit="infantry", **_):
    g, uid, d = app.game, app.owner_id, app.kd
    res = await g.get_resources(uid)
    army = await g.get_army(uid)
    equip = await q.equipment_levels(g.database, uid)
    blds = {b["kind"]: b["level"] for b in await g.get_buildings(uid)}
    lv = equip.get(unit, 0)
    target = lv + 1
    cost = {"gold": 150 * target, "iron": 15 * target}
    blockers = []
    if blds.get("blacksmith", 0) < 1:
        blockers.append("Cần xây Lò rèn.")
    if lv >= 5:
        blockers.append("Đã đạt cấp trang bị tối đa 5.")
    elif not can_afford(cost, res):
        blockers.append("Chưa đủ vàng/sắt.")
    if army.get(unit, 0) <= 0:
        blockers.append("Cần có ít nhất 1 đơn vị loại này.")
    lines = [f"## ⚒️ Trang bị · {UNIT_ICONS[unit]} {UNITS[unit]['name']}", f"Cấp trang bị: **{lv}/5** (mỗi cấp +5% sức mạnh)"]
    if lv < 5:
        lines.append(f"Nâng lên cấp {target}: {fmt_cost(cost, res)}")
    lines += [f"⚠️ {b}" for b in blockers]

    async def pick(interaction, value):
        await app.go(interaction, "equip", unit=value)

    opts = [(k, f"{s['name']} (trang bị Lv{equip.get(k, 0)})", None, UNIT_ICONS[k], k == unit) for k, s in UNITS.items()]
    rows = [app.row(app.select("Chọn loại quân", opts, pick)),
            app.row(app.btn("Nâng cấp trang bị", app.act(lambda: upgrade_equipment(g.database, uid, unit)), emoji="⚒️", style=SUCCESS, disabled=bool(blockers)))]
    return _P("\n".join(lines), rows, parent=("army", {}), accent=_accent(d))


# --------------------------------------------------------------- PvP march
def _target_option(r, now):
    protected = r["shield_until"] > now or now - int(r["created_at"]) < NEWBIE_PROTECTION
    desc = f"Uy danh {fmt_num(r['prestige'])} · Thành chính {r['citadel_level']}" + (" · 🛡️ bảo hộ" if protected else "")
    return (str(r["user_id"]), f"{r['name']}", desc, r["emblem"] if r["emblem"] else None, False)


@register("march")
async def page_march(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    now = now_ts()
    ms = await q.marches(g.database, uid)
    targets = await q.other_kingdoms(g.database, uid, exclude_allies=True)
    lines = ["## 🚩 Hành quân PvP",
             "Chọn đế chế muốn tấn công. Toàn bộ quân đang có sẽ xuất phát; quân thắng/thua được tính khi đến nơi.", ""]
    active = [m for m in ms if m["state"] == "marching"]
    for m in ms:
        state = "đang di chuyển" if m["state"] == "marching" else RESULT_TEXT.get(m["result"], m["state"])
        lines.append(f"**#{m['id']}** → {m['target_name'] or m['target_id']} · {state}" + (f" · đến <t:{m['arrive_at']}:R>" if m["state"] == "marching" else ""))
    if not ms:
        lines.append("Chưa có hành quân nào.")

    async def pick(interaction, value):
        await app.go(interaction, "march_target", target=int(value))

    async def pick_user(interaction, user):
        brief = await q.kingdom_brief(g.database, user.id)
        if not brief or user.id == uid:
            await app.go(interaction, "march", banner="❌ Người này chưa có đế chế (hoặc là chính bạn).")
        else:
            await app.go(interaction, "march_target", target=user.id)

    rows = []
    if targets:
        rows.append(app.row(app.select("Chọn đế chế mục tiêu", [_target_option(r, now) for r in targets], pick)))
    rows.append(app.row(app.user_select("…hoặc chọn một người chơi", pick_user)))
    if active:
        async def recall(interaction, value):
            ok, msg = await cancel_march(g.database, uid, int(value))
            await app.go(interaction, "march", banner=("↩️ " if ok else "❌ ") + msg)
        opts = [(str(m["id"]), f"Gọi quân về · #{m['id']} → {m['target_name'] or m['target_id']}", None, "↩️", False) for m in active]
        rows.append(app.row(app.select("Gọi quân về (hủy hành quân)", opts, recall)))
    return _P("\n".join(lines), rows, parent=("army", {}), accent=_accent(d))


@register("march_target")
async def page_march_target(app, target=0, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    now = now_ts()
    t = await q.kingdom_brief(g.database, target)
    if not t:
        return await page_march(app)
    army, tech, equip, power = await _power(app)
    rows_a = [{"kind": k, "quantity": n} for k, n in army.items() if n > 0]
    dur = max(20, int(march_duration(rows_a) / (1 + tech.get("logistics", 0) * 0.1))) if rows_a else 0
    rel, exp = await q.relation_between(g.database, uid, target)
    cd = await q.cooldown(g.database, uid, f"march:{target}")
    protected = t["shield_until"] > now or now - int(t["created_at"]) < NEWBIE_PROTECTION
    blockers = []
    if protected:
        blockers.append("Mục tiêu đang được bảo hộ tân thủ.")
    if rel in ("peace", "truce"):
        blockers.append("Hai đế chế đang hòa bình/đình chiến.")
    if d["alliance_id"] and d["alliance_id"] == t["alliance_id"]:
        blockers.append("Cùng liên minh.")
    if cd:
        blockers.append(f"Đang hồi chiêu — thử lại <t:{cd}:R>.")
    if power < 50:
        blockers.append("Cần sức mạnh quân tối thiểu 50.")
    lines = [f"## 🚩 Tấn công {t['emblem']} {t['name']}",
             f"Uy danh **{fmt_num(t['prestige'])}** · Thành chính **{t['citadel_level']}**",
             f"Quan hệ: {RELATION_TEXT.get(rel, rel)}",
             f"Sức tấn công của bạn: **{fmt_num(power)}** · Thời gian hành quân ≈ **{fmt_duration(dur)}**",
             "⚠️ Toàn bộ quân sẽ xuất phát; thương vong có thể rất nặng nếu thua."]
    lines += [f"⛔ {b}" for b in blockers]
    go = app.act(lambda: start_march(g.database, uid, target), "march")
    rows = [app.row(app.btn("Xuất quân", go, emoji="🚩", style=DANGER, disabled=bool(blockers)),
                    app.btn("Chọn lại", app.nav("march"), emoji="↩️"))]
    return _P("\n".join(lines), rows, parent=("march", {}), accent=_accent(d))


# ------------------------------------------------------------------ battles
@register("battles")
async def page_battles(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    rows_b = await q.recent_battles(g.database, uid)
    lines = ["## 📜 Lịch sử chiến đấu"]
    opts = []
    for r in rows_b:
        mine = r["attacker_id"] == uid
        result = r["result"]
        if not mine:
            result = "victory" if result == "defeat" else "defeat" if result == "victory" else result
        kind = "NPC" if r["kind"] == "npc" else ("Tấn công" if mine else "Bị tấn công")
        lines.append(f"**#{r['id']}** · {kind} · {RESULT_TEXT.get(result, result)} · <t:{r['ended_at']}:R>")
        opts.append((str(r["id"]), f"Trận #{r['id']} · {kind} · {RESULT_TEXT.get(result, result)}", None, "📜", False))
    if not rows_b:
        lines.append("Chưa có trận chiến nào.")

    async def pick(interaction, value):
        await app.go(interaction, "battle_report", battle=int(value))

    rows = [app.row(app.select("Xem báo cáo trận", opts, pick))] if opts else []
    return _P("\n".join(lines), rows, parent=("army", {}), accent=_accent(d))


@register("battle_report")
async def page_battle_report(app, battle=0, **_):
    got = await q.battle_report(app.game.database, app.owner_id, battle)
    if not got:
        return await page_battles(app)
    path, result = got
    return _P(f"## 📜 Báo cáo trận #{battle} · {RESULT_TEXT.get(result, result)}", [], image=path, parent=("battles", {}), accent=_accent(app.kd))
