import asyncio
import random

import discord
from discord import ui

from ... import queries as q
from ...constants import (BUILDINGS, BUILDING_CATEGORIES, BUILDING_ICONS, BUILDING_UNLOCKS, KINGDOM_NAME_PARTS,
                          RESOURCE_ICONS, RESOURCE_LABELS, RESOURCES, TECH_EFFECT_LABELS, TECHS, UNITS)
from ...rendering.gif_renderer import render_citadel_gif
from ...rendering.map_renderer import render_map
from ...systems.construction import construction_quote, start_construction
from ...systems.economy import accrue, production_rates, storage_capacity
from ...systems.production import collect
from ...systems.research import start_research
from ...systems.exploration import explore_frontier
from ...utils import can_afford, fmt_cost, fmt_duration, fmt_num, now_ts, progress_bar
from . import register

PRIMARY = discord.ButtonStyle.primary
SUCCESS = discord.ButtonStyle.success
DANGER = discord.ButtonStyle.danger


def random_kingdom_name():
    return f"{random.choice(KINGDOM_NAME_PARTS[0])} {random.choice(KINGDOM_NAME_PARTS[1])}"


class NameModal(ui.Modal, title="Đặt tên đế chế"):
    name = ui.TextInput(label="Tên đế chế (2-32 ký tự)", min_length=2, max_length=32, required=True)

    def __init__(self, app):
        super().__init__(timeout=300)
        self.app = app

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.user.id != self.app.owner_id:
            return await interaction.response.send_message("Đây không phải bảng của bạn.", ephemeral=True)
        await create_and_go(self.app, interaction, str(self.name.value))


async def create_and_go(app, interaction, name):
    await app._defer(interaction)
    ok, msg = await app.game.create_kingdom(app.owner_id, name)
    app.session.pop("suggest", None)
    await app.go(interaction, "home" if ok else "welcome", banner=("🎉 " if ok else "❌ ") + msg)


# ------------------------------------------------------------------ welcome
@register("welcome")
async def page_welcome(app, **_):
    suggest = app.session.setdefault("suggest", random_kingdom_name())

    async def use(interaction):
        await create_and_go(app, interaction, suggest)

    async def reroll(interaction):
        app.session["suggest"] = random_kingdom_name()
        await app.go(interaction, "welcome")

    async def custom(interaction):
        await interaction.response.send_modal(NameModal(app))

    text = ("## 🏰 Chào mừng đến Kingdom Empire\n"
            "Bạn chưa có đế chế. Chọn tên rồi bắt đầu xây dựng — mọi thứ sau đó đều chỉ cần bấm nút.\n\n"
            f"Tên gợi ý: **{suggest}**\n"
            "-# Biểu tượng, màu cờ, địa hình và định hướng phát triển sẽ được tạo ngẫu nhiên.")
    rows = [app.row(app.btn("Dùng tên này", use, emoji="✅", style=SUCCESS),
                    app.btn("Tên khác", reroll, emoji="🎲"),
                    app.btn("Tự đặt tên", custom, emoji="✏️"))]
    return _P(text, rows)


def _P(text, rows=(), **kw):
    from ..app import Page
    return Page(text=text, rows=list(rows), **kw)


# --------------------------------------------------------------------- home
@register("home")
async def page_home(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    db = g.database
    res = await g.get_resources(uid)
    blds = await g.get_buildings(uid)
    tech = await q.tech_levels(db, uid)
    cq = await q.active_construction(db, uid)
    rq = await q.active_research(db, uid)
    rates = production_rates(blds, tech, d)
    elapsed = now_ts() - int(d["last_tick"])
    pending = accrue(elapsed, rates) if elapsed >= 300 else {}
    quests = await q.quests_state(db, uid)
    claimable = sum(1 for x in quests if x["completed"] and not x["claimed"])
    events = await q.event_state(db, uid)
    ev_claim = sum(1 for e in events if e["progress"] >= 3 and not e["claimed"])

    lines = [
        f"## {d['emblem']} {d['name']}",
        f"🏰 Thành chính **{d['citadel_level']}** · Đế chế cấp **{d['level']}** · 👥 **{fmt_num(d['population'])}** · "
        f"😊 **{d['happiness']}%** · ⚖️ **{d['stability']}%**",
        f"👑 Uy danh **{fmt_num(d['prestige'])}** · 📈 Phát triển **{fmt_num(d['development'])}**",
        "",
        " · ".join(f"{RESOURCE_ICONS[k]} **{fmt_num(res.get(k, 0))}**" for k in RESOURCES),
        "",
    ]
    if cq:
        lines.append(f"🏗️ Đang xây **{BUILDINGS[cq['kind']]['name']}** cấp {cq['target_level']} — xong <t:{cq['completes_at']}:R>")
    else:
        lines.append("🏗️ Hàng đợi xây dựng đang **trống**")
    if rq:
        lines.append(f"🔬 Đang nghiên cứu **{TECHS[rq['kind']]['name']}** — xong <t:{rq['completes_at']}:R>")
    if pending and any(pending.values()):
        lines.append("🌾 Sẵn sàng thu hoạch: " + " ".join(f"{RESOURCE_ICONS[k]}+{fmt_num(v)}" for k, v in pending.items() if v))
    elif elapsed < 300:
        lines.append(f"🌾 Có thể thu hoạch lại <t:{int(d['last_tick']) + 300}:R>")
    if claimable:
        lines.append(f"🎁 **{claimable}** nhiệm vụ có thể nhận thưởng")
    if ev_claim:
        lines.append("🎉 Có thưởng sự kiện đang chờ bạn")

    nav = app.nav
    B = app.btn
    rows = [
        app.row(B("Xây dựng", nav("build"), emoji="🏗️", style=PRIMARY), B("Kinh tế", nav("economy"), emoji="📈"),
                B("Quân đội", nav("army"), emoji="⚔️", style=PRIMARY), B("Nghiên cứu", nav("research"), emoji="🔬"),
                B("Bản đồ", nav("map"), emoji="🗺️")),
        app.row(B("Chợ", nav("market"), emoji="🛒"), B("Nhiệm vụ", nav("quests"), emoji="📜"),
                B("Sự kiện", nav("events"), emoji="🎉"), B("Ngoại giao", nav("diplomacy"), emoji="🤝"),
                B("Xếp hạng", nav("ranking"), emoji="🏆")),
        app.row(B("Thu hoạch", _act_collect(app), emoji="🌾", style=SUCCESS),
                B("Khám phá", app.act(lambda: _explore(app), "home"), emoji="🧭"),
                B("Đột kích", app.act(lambda: _raid(app), "home"), emoji="⚔️", style=DANGER),
                B("Hồ sơ", nav("profile"), emoji="👤")),
    ]
    if await _is_owner(app):
        rows.append(app.row(B("Quản trị", nav("admin"), emoji="🛡️")))
    image = await asyncio.to_thread(render_citadel_gif, dict(d), res, blds)
    return _P("\n".join(lines), rows, image=image, accent=_accent(d))


async def _is_owner(app):
    if "is_owner" in app.session:
        return app.session["is_owner"]
    try:
        user = app.last_interaction.user if app.last_interaction else None
        if user is None:
            user = app.bot.get_user(app.owner_id) or await app.bot.fetch_user(app.owner_id)
        app.session["is_owner"] = bool(await app.bot.is_owner(user))
    except Exception:
        app.session["is_owner"] = False
    return app.session["is_owner"]


def _accent(d):
    try:
        return discord.Colour.from_str(d.get("flag_color", "#b83b3b")).value
    except Exception:
        return None


async def _collect_msg(app):
    result = await collect(app.game.database, app.owner_id)
    if result is None:
        return False, "Bạn chưa có đế chế."
    changes = [f"{RESOURCE_ICONS[k]} {RESOURCE_LABELS[k]}: {'+' if v > 0 else ''}{fmt_num(v)}" for k, v in result.items() if v]
    if not changes:
        return False, "Chưa có tài nguyên mới (cần ít nhất 5 phút kể từ lần thu hoạch trước)."
    return True, "Đã thu hoạch\n" + "\n".join(changes)


async def _explore(app):
    async with await app.game.database.connect() as conn:
        cur = await conn.execute("SELECT quantity FROM army_units WHERE user_id=? AND kind='scout'", (app.owner_id,))
        row = await cur.fetchone()
    if not row or row["quantity"] < 1:
        return False, "Cần ít nhất 1 Trinh sát. Vào Quân đội → Huấn luyện để tạo."
    return await explore_frontier(app.game.database, app.owner_id)


async def _raid(app):
    from ...systems.combat import raid_npc
    return await raid_npc(app.game.database, app.owner_id)


def _act_collect(app):
    async def handler(interaction):
        await app._defer(interaction)
        ok, msg = await _collect_msg(app)
        await app.go(interaction, app.page, banner=("🌾 " if ok else "⌛ ") + msg, **app.state)
    return handler


# ------------------------------------------------------------------ economy
@register("economy")
async def page_economy(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    blds = await g.get_buildings(uid)
    tech = await q.tech_levels(g.database, uid)
    army = await g.get_army(uid)
    rates = production_rates(blds, tech, d)
    upkeep = sum(int(n) * UNITS.get(k, {}).get("upkeep", {}).get("food", 0) for k, n in army.items())
    rates["food"] -= upkeep
    res = await g.get_resources(uid)
    cap = storage_capacity(blds)
    lines = ["## 📈 Kinh tế đế chế"]
    for k in RESOURCES:
        lines.append(f"{RESOURCE_ICONS[k]} {RESOURCE_LABELS[k]}: **{fmt_num(res.get(k, 0))}** · {'+' if rates[k] >= 0 else ''}{rates[k]:.1f}/giờ")
    lines += ["", f"📦 Sức chứa mỗi loại: **{fmt_num(cap)}**",
              f"🍖 Duy trì quân đội: **{fmt_num(upkeep)}** lương thực/giờ",
              f"👥 Dân số **{fmt_num(d['population'])}** · 😊 Hạnh phúc **{d['happiness']}%** · ⚖️ Ổn định **{d['stability']}%**",
              "-# Sản lượng cộng dồn tối đa 72 giờ ngoại tuyến. Thiếu lương thực sẽ giảm hạnh phúc/ổn định."]
    rows = [app.row(app.btn("Thu hoạch", _act_collect(app), emoji="🌾", style=SUCCESS),
                    app.btn("Xây thêm công trình", app.nav("build"), emoji="🏗️"))]
    return _P("\n".join(lines), rows, parent=("home", {}), accent=_accent(d))


# -------------------------------------------------------------------- build
def _levels(blds):
    return {b["kind"]: int(b["level"]) for b in blds}


@register("build")
async def page_build(app, cat="economy", **_):
    g, uid, d = app.game, app.owner_id, app.kd
    db = g.database
    levels = _levels(await g.get_buildings(uid))
    res = await g.get_resources(uid)
    tech = await q.tech_levels(db, uid)
    cq = await q.active_construction(db, uid)
    lines = [f"## 🏗️ Công trình · {BUILDING_CATEGORIES[cat]}"]
    if cq:
        span = max(1, cq["completes_at"] - cq["started_at"])
        pct = max(0, min(100, int((now_ts() - cq["started_at"]) * 100 / span)))
        lines.append(f"⏳ Đang xây **{BUILDINGS[cq['kind']]['name']}** cấp {cq['target_level']} `{progress_bar(pct, 100, 10)}` {pct}% — xong <t:{cq['completes_at']}:R>")
    else:
        lines.append("Hàng đợi trống — chọn một công trình bên dưới để xây hoặc nâng cấp.")
    lines.append("")
    options = []
    for kind, spec in BUILDINGS.items():
        if spec["category"] != cat:
            continue
        lv = levels.get(kind, 0)
        icon = BUILDING_ICONS.get(kind, "🏗️")
        need = BUILDING_UNLOCKS.get(kind, 1)
        if lv >= spec["max"]:
            status = "✅ tối đa"
            desc = "Đã đạt cấp tối đa"
        elif d["citadel_level"] < need:
            status = f"🔒 cần Thành chính {need}"
            desc = f"Cần Thành chính cấp {need}"
        else:
            cost, dur = construction_quote(kind, lv, tech.get("construction", 0))
            status = f"→ cấp {lv + 1}: {fmt_cost(cost, res)} · ⏱ {fmt_duration(dur)}"
            desc = " ".join(f"{RESOURCE_ICONS[k]}{fmt_num(v)}" for k, v in cost.items())
        lines.append(f"{icon} **{spec['name']}** · cấp {lv}/{spec['max']} {status}\n-# {spec['effect']}")
        options.append((kind, f"{spec['name']} (cấp {lv})", desc, icon, False))

    cat_buttons = [app.btn(name, app.nav("build", cat=c), style=(PRIMARY if c == cat else discord.ButtonStyle.secondary))
                   for c, name in BUILDING_CATEGORIES.items()]

    async def pick(interaction, kind):
        await app.go(interaction, "building", kind=kind, cat=cat)

    rows = [app.row(*cat_buttons), app.row(app.select("Chọn công trình để xem chi tiết / xây", options, pick))]
    return _P("\n".join(lines), rows, parent=("home", {}), accent=_accent(d))


@register("building")
async def page_building(app, kind="citadel", cat="economy", **_):
    g, uid, d = app.game, app.owner_id, app.kd
    db = g.database
    spec = BUILDINGS[kind]
    levels = _levels(await g.get_buildings(uid))
    lv = levels.get(kind, 0)
    res = await g.get_resources(uid)
    tech = await q.tech_levels(db, uid)
    cq = await q.active_construction(db, uid)
    cost, dur = construction_quote(kind, lv, tech.get("construction", 0))
    need = BUILDING_UNLOCKS.get(kind, 1)
    icon = BUILDING_ICONS.get(kind, "🏗️")
    lines = [f"## {icon} {spec['name']}", f"{spec['effect']}", "",
             f"Cấp hiện tại: **{lv}/{spec['max']}**"]
    blockers = []
    if lv >= spec["max"]:
        blockers.append("Đã đạt cấp tối đa.")
    else:
        lines += [f"Nâng lên cấp **{lv + 1}**:", f"💰 {fmt_cost(cost, res)}", f"⏱ {fmt_duration(dur)}"]
        if d["citadel_level"] < need:
            blockers.append(f"Cần Thành chính cấp {need} (hiện {d['citadel_level']}).")
        if cq:
            blockers.append("Đang có công trình thi công — hãy chờ xong.")
        if not can_afford(cost, res):
            blockers.append("Chưa đủ tài nguyên.")
    for b in blockers:
        lines.append(f"⚠️ {b}")
    label = "Nâng cấp" if lv else "Xây dựng"

    async def go(interaction):
        await app._defer(interaction)
        ok, msg = await start_construction(db, uid, kind)
        await app.go(interaction, "build" if ok else "building", banner=("🏗️ " if ok else "❌ ") + msg,
                     **({"cat": cat} if ok else {"kind": kind, "cat": cat}))

    rows = [app.row(app.btn(label, go, emoji="🔨", style=SUCCESS, disabled=bool(blockers)))]
    return _P("\n".join(lines), rows, parent=("build", {"cat": cat}), accent=_accent(d))


# ----------------------------------------------------------------- research
TECH_ICON = "🔬"


def _effects_text(spec):
    out = []
    for k, v in spec["effects"].items():
        out.append(f"{TECH_EFFECT_LABELS.get(k, k)} {'+' if v > 0 else ''}{int(round(v * 100))}%")
    return ", ".join(out)


@register("research")
async def page_research(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    db = g.database
    tech = await q.tech_levels(db, uid)
    rq = await q.active_research(db, uid)
    res = await g.get_resources(uid)
    lines = ["## 🔬 Nghiên cứu công nghệ"]
    if rq:
        lines.append(f"⏳ Đang nghiên cứu **{TECHS[rq['kind']]['name']}** — xong <t:{rq['completes_at']}:R>")
    else:
        lines.append("Chọn một công nghệ bên dưới để xem chi tiết. Cần có **Học viện**.")
    lines.append(f"Điểm nghiên cứu: **{fmt_num(res.get('research', 0))}**\n")
    options = []
    for kind, spec in TECHS.items():
        lv = tech.get(kind, 0)
        req = ", ".join(TECHS[r]["name"] for r in spec["requires"])
        lines.append(f"🔬 **{spec['name']}** · cấp {lv} · {_effects_text(spec)}\n-# {fmt_cost(spec['cost'])} · ⏱ {fmt_duration(spec['time'])}" + (f" · cần {req}" if req else ""))
        options.append((kind, f"{spec['name']} (cấp {lv})", fmt_cost(spec["cost"]).replace("**", ""), "🔬", False))

    async def pick(interaction, kind):
        await app.go(interaction, "tech", kind=kind)

    return _P("\n".join(lines), [app.row(app.select("Chọn công nghệ", options, pick))], parent=("home", {}), accent=_accent(d))


@register("tech")
async def page_tech(app, kind="agriculture", **_):
    g, uid, d = app.game, app.owner_id, app.kd
    db = g.database
    spec = TECHS[kind]
    tech = await q.tech_levels(db, uid)
    res = await g.get_resources(uid)
    rq = await q.active_research(db, uid)
    blds = _levels(await g.get_buildings(uid))
    lines = [f"## 🔬 {spec['name']}", f"Hiệu quả mỗi cấp: {_effects_text(spec)}", f"Cấp hiện tại: **{tech.get(kind, 0)}**", "",
             f"💰 {fmt_cost(spec['cost'], res)}", f"⏱ {fmt_duration(spec['time'])}"]
    blockers = []
    if blds.get("academy", 0) < 1:
        blockers.append("Cần xây Học viện.")
    if rq:
        blockers.append("Đang nghiên cứu công nghệ khác.")
    for r in spec["requires"]:
        if tech.get(r, 0) < 1:
            blockers.append(f"Cần nghiên cứu {TECHS[r]['name']} trước.")
    if not can_afford(spec["cost"], res):
        blockers.append("Chưa đủ tài nguyên.")
    lines += [f"⚠️ {b}" for b in blockers]

    async def go(interaction):
        await app._defer(interaction)
        ok, msg = await start_research(db, uid, kind)
        await app.go(interaction, "research" if ok else "tech", banner=("🔬 " if ok else "❌ ") + msg, **({} if ok else {"kind": kind}))

    return _P("\n".join(lines), [app.row(app.btn("Bắt đầu nghiên cứu", go, emoji="🔬", style=SUCCESS, disabled=bool(blockers)))],
              parent=("research", {}), accent=_accent(d))


# ---------------------------------------------------------------------- map
@register("map")
async def page_map(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    tiles = await g.get_map(uid)
    blds = await g.get_buildings(uid)
    army = await g.get_army(uid)
    explored = sum(1 for t in tiles if t["explored"])
    occupied = {(b["x"], b["y"]) for b in blds}
    free = sum(1 for t in tiles if t["explored"] and (t["x"], t["y"]) not in occupied)
    cd = await q.cooldown(g.database, uid, "explore")
    scouts = army.get("scout", 0)
    lines = ["## 🗺️ Bản đồ đế chế",
             f"Đã khám phá **{explored}/{len(tiles)}** ô · Ô trống để xây: **{free}** · 🔭 Trinh sát: **{scouts}**",
             "Ô sáng là vùng đã khám phá; chấm vàng là tài nguyên, ô vuông nhỏ là công trình."]
    if cd:
        lines.append(f"⏳ Khám phá hồi chiêu — thử lại <t:{cd}:R>")
    if scouts < 1:
        lines.append("⚠️ Cần ít nhất 1 Trinh sát để khám phá.")
    rows = [app.row(app.btn("Khám phá", app.act(lambda: _explore(app), "map"), emoji="🧭", style=SUCCESS, disabled=(scouts < 1 or bool(cd))),
                    app.btn("Huấn luyện Trinh sát", app.nav("recruit", unit="scout"), emoji="🔭"),
                    app.btn("Xây dựng", app.nav("build"), emoji="🏗️"))]
    image = await asyncio.to_thread(render_map, tiles, d["name"], buildings=blds)
    return _P("\n".join(lines), rows, image=image, parent=("home", {}), accent=_accent(d))
