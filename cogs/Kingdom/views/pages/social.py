import random

import discord
from discord import ui

from ... import queries as q
from ...constants import ACHIEVEMENT_NAMES, QUESTS, RESOURCE_ICONS, RESOURCE_LABELS
from ...systems import admin as adm
from ...systems import diplomacy as dip
from ...systems.events import claim_event_reward
from ...systems.quests import claim_quest
from ...utils import fmt_cost, fmt_num, progress_bar
from . import register
from .core import DANGER, PRIMARY, SUCCESS, _P, _accent
from .army import RELATION_TEXT

EMBLEMS = ("🛡️", "⚔️", "🦅", "🐉", "🌟", "🔥", "🌊", "🦁")
ALLIANCE_NAMES = (("Hội", "Liên Minh", "Huynh Đệ", "Đoàn"), ("Sao Băng", "Kiếm Bạc", "Rồng Vàng", "Thiên Ưng", "Lửa Thiêng", "Hắc Kỵ", "Bình Minh", "Sóng Cả"))


# ------------------------------------------------------------------ ranking
@register("ranking")
async def page_ranking(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    top = await q.leaderboard(g.database)
    al = await q.alliance_board(g.database)
    rank = await q.my_rank(g.database, uid)
    medals = ["🥇", "🥈", "🥉"]
    lines = ["## 🏆 Bảng xếp hạng", f"Hạng của bạn: **#{rank}**\n", "### Đế chế"]
    for i, r in enumerate(top):
        you = " ← bạn" if r["user_id"] == uid else ""
        lines.append(f"{medals[i] if i < 3 else f'**{i + 1}.**'} {r['emblem']} **{r['name']}** · cấp {r['level']} · Thành chính {r['citadel_level']} · {fmt_num(r['prestige'])} uy danh{you}")
    lines.append("\n### Liên minh")
    for i, r in enumerate(al, 1):
        lines.append(f"**{i}.** {r['emblem']} **{r['name']}** · {r['members']} thành viên · {fmt_num(r['prestige'])} uy danh")
    if not al:
        lines.append("Chưa có liên minh nào.")
    return _P("\n".join(lines), [], parent=("home", {}), accent=_accent(d))


# ------------------------------------------------------------------- quests
@register("quests")
async def page_quests(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    rows_q = {r["quest_id"]: r for r in await q.quests_state(g.database, uid)}
    lines = ["## 📜 Nhiệm vụ"]
    ready = []
    for qid, spec in QUESTS.items():
        r = rows_q.get(qid, {"progress": 0, "completed": 0, "claimed": 0})
        prog = min(int(r["progress"]), spec["goal"])
        state = "✅ đã nhận" if r["claimed"] else "🎁 **nhận thưởng**" if r["completed"] else "⌛"
        if r["completed"] and not r["claimed"]:
            ready.append(qid)
        lines.append(f"**{spec['name']}** · {spec['description']}\n`{progress_bar(prog, spec['goal'], 8)}` {prog}/{spec['goal']} · {fmt_cost(spec['reward'])} · {state}")

    async def claim_all():
        msgs, ok_any = [], False
        for qid in ready:
            ok, msg = await claim_quest(g.database, uid, qid)
            ok_any = ok_any or ok
            msgs.append(msg)
        return ok_any, "\n".join(msgs) if msgs else "Chưa có nhiệm vụ nào để nhận."

    rows = [app.row(app.btn(f"Nhận tất cả ({len(ready)})", app.act(claim_all), emoji="🎁", style=SUCCESS, disabled=not ready))]
    return _P("\n".join(lines), rows, parent=("home", {}), accent=_accent(d))


# ------------------------------------------------------------------- events
@register("events")
async def page_events(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    evs = await q.event_state(g.database, uid)
    lines = ["## 🎉 Sự kiện theo mùa"]
    ready = [e for e in evs if e["progress"] >= 3 and not e["claimed"]]
    if not evs:
        lines.append("Hiện không có sự kiện nào đang diễn ra.")
    for e in evs:
        state = "✅ đã nhận" if e["claimed"] else "🎁 **nhận thưởng**" if e["progress"] >= 3 else "đang tham gia"
        lines.append(f"**{e['name']}** — kết thúc <t:{e['ends_at']}:R>\nThu hoạch: {min(e['progress'], 3)}/3 · Thưởng: {fmt_cost(e['reward'])} · {state}")
    lines.append("-# Thu hoạch 3 lần trong thời gian sự kiện để nhận thưởng.")

    async def claim_all():
        msgs, ok_any = [], False
        for e in ready:
            ok, msg = await claim_event_reward(g.database, uid, e["id"])
            ok_any = ok_any or ok
            msgs.append(msg)
        return ok_any, "\n".join(msgs) if msgs else "Chưa đủ điều kiện nhận thưởng."

    rows = [app.row(app.btn("Nhận thưởng", app.act(claim_all), emoji="🎁", style=SUCCESS, disabled=not ready),
                    app.btn("Thu hoạch ngay", app.nav("economy"), emoji="🌾"))]
    return _P("\n".join(lines), rows, parent=("home", {}), accent=_accent(d))


# ------------------------------------------------------------------ profile
@register("profile")
async def page_profile(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    items = await q.inventory_items(g.database, uid)
    ach = await q.achievements(g.database, uid)
    res = await g.get_resources(uid)
    lines = [f"## 👤 Hồ sơ · {d['emblem']} {d['name']}",
             f"Đế chế cấp **{d['level']}** · Thành chính **{d['citadel_level']}** · 👑 {fmt_num(d['prestige'])} · 📈 {fmt_num(d['development'])}",
             f"Thành lập <t:{d['created_at']}:D>", "", "### 📦 Kho đồ"]
    lines.append(" · ".join(f"{RESOURCE_ICONS[k]} {fmt_num(v)}" for k, v in res.items()))
    lines += [f"`{r['item_id']}` × {fmt_num(r['quantity'])}" for r in items]
    if not items:
        lines.append("-# Chưa có vật phẩm đặc biệt.")
    lines.append("\n### 🏅 Thành tựu")
    lines += [f"{ACHIEVEMENT_NAMES.get(a['achievement_id'], a['achievement_id'])} · <t:{a['unlocked_at']}:R>" for a in ach] or ["Chưa mở khóa thành tựu."]
    return _P("\n".join(lines), [], parent=("home", {}), accent=_accent(d))


# ---------------------------------------------------------------- diplomacy
class AllianceNameModal(ui.Modal, title="Tên liên minh"):
    name = ui.TextInput(label="Tên liên minh (3-40 ký tự)", min_length=3, max_length=40, required=True)

    def __init__(self, app, emblem):
        super().__init__(timeout=300)
        self.app, self.emblem = app, emblem

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.user.id != self.app.owner_id:
            return await interaction.response.send_message("Đây không phải bảng của bạn.", ephemeral=True)
        await self.app._defer(interaction)
        ok, msg = await dip.create_alliance(self.app.game.database, self.app.owner_id, str(self.name.value), self.emblem)
        await self.app.go(interaction, "diplomacy", banner=("🏛️ " if ok else "❌ ") + msg)


@register("diplomacy")
async def page_diplomacy(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    db = g.database
    ov = await q.alliance_overview(db, uid)
    al, members, inv = ov["alliance"], ov["members"], ov["invite"]
    B = app.btn
    rows = []
    lines = ["## 🤝 Ngoại giao"]
    emblem = app.session.setdefault("emblem", EMBLEMS[0])
    if al:
        is_leader = al["leader_id"] == uid
        lines.append(f"{al['emblem']} **{al['name']}** · {len(members)} thành viên · thủ lĩnh <@{al['leader_id']}>\n")
        for m in members:
            lines.append(f"{'👑' if m['role'] == 'leader' else '•'} {m['emblem']} **{m['name']}** · {fmt_num(m['prestige'])} uy danh · <@{m['user_id']}>")

        async def invite(interaction, user):
            ok, msg = await dip.invite_member(db, uid, user.id)
            await app.go(interaction, "diplomacy", banner=("📨 " if ok else "❌ ") + msg)

        if is_leader:
            rows.append(app.row(app.user_select("📨 Mời người chơi vào liên minh", invite)))
            rows.append(app.row(B("Chuyển quyền", app.nav("alliance_transfer"), emoji="👑"),
                                B("Giải tán", app.confirm(f"Giải tán liên minh **{al['name']}**? Mọi thành viên sẽ bị gỡ khỏi liên minh.", lambda: dip.disband_alliance(db, uid), "diplomacy"), emoji="💥", style=DANGER)))
        else:
            rows.append(app.row(B("Rời liên minh", app.confirm(f"Rời liên minh **{al['name']}**?", lambda: dip.leave_alliance(db, uid), "diplomacy"), emoji="🚪", style=DANGER)))
    else:
        lines.append("Bạn chưa thuộc liên minh nào.")
        if inv:
            lines.append(f"\n📨 Lời mời từ {inv['emblem']} **{inv['name']}** (của <@{inv['inviter_id']}>)")
            rows.append(app.row(B("Chấp nhận lời mời", app.act(lambda: dip.respond_invite(db, uid, True), "diplomacy"), emoji="✅", style=SUCCESS),
                                B("Từ chối", app.act(lambda: dip.respond_invite(db, uid, False), "diplomacy"), emoji="❌")))
        lines.append(f"\nLập liên minh mới — biểu tượng: {emblem}")

        async def pick_emblem(interaction, v):
            app.session["emblem"] = v
            await app.go(interaction, "diplomacy")

        async def custom(interaction):
            await interaction.response.send_modal(AllianceNameModal(app, emblem))

        async def rand_name():
            name = f"{random.choice(ALLIANCE_NAMES[0])} {random.choice(ALLIANCE_NAMES[1])}"
            return await dip.create_alliance(db, uid, name, emblem)

        rows.append(app.row(app.select("Chọn biểu tượng liên minh", [(e, e, None, None, e == emblem) for e in EMBLEMS], pick_emblem)))
        rows.append(app.row(B("Đặt tên & lập liên minh", custom, emoji="🏛️", style=SUCCESS), B("Lập với tên ngẫu nhiên", app.act(rand_name, "diplomacy"), emoji="🎲")))
    rows.append(app.row(B("Quan hệ song phương (hòa/chiến/đình chiến)", app.nav("relations"), emoji="🕊️")))
    return _P("\n".join(lines), rows, parent=("home", {}), accent=_accent(d))


@register("alliance_transfer")
async def page_alliance_transfer(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    ov = await q.alliance_overview(g.database, uid)
    if not ov["alliance"] or ov["alliance"]["leader_id"] != uid:
        return await page_diplomacy(app)
    others = [m for m in ov["members"] if m["user_id"] != uid]

    async def pick(interaction, v):
        name = next((m["name"] for m in others if str(m["user_id"]) == v), v)
        await app.confirm(f"Chuyển quyền thủ lĩnh cho **{name}**? Bạn sẽ trở thành thành viên thường.",
                          lambda: dip.transfer_leadership(g.database, uid, int(v)), "diplomacy")(interaction)

    lines = ["## 👑 Chuyển quyền thủ lĩnh"]
    rows = []
    if others:
        lines.append("Chọn thành viên sẽ trở thành thủ lĩnh mới.")
        rows.append(app.row(app.select("Chọn thành viên", [(str(m["user_id"]), m["name"], f"{fmt_num(m['prestige'])} uy danh", m["emblem"], False) for m in others], pick)))
    else:
        lines.append("Liên minh chưa có thành viên nào khác.")
    return _P("\n".join(lines), rows, parent=("diplomacy", {}), accent=_accent(d))


@register("relations")
async def page_relations(app, target=0, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    db = g.database
    lines = ["## 🕊️ Quan hệ song phương", "Hòa bình / đình chiến sẽ chặn hành quân PvP giữa hai bên. Chọn đế chế để thiết lập."]
    rows = []

    async def pick(interaction, v):
        await app.go(interaction, "relations", target=int(v))

    async def pick_user(interaction, user):
        if user.id == uid or not await q.kingdom_brief(db, user.id):
            await app.go(interaction, "relations", banner="❌ Người này chưa có đế chế (hoặc là chính bạn).")
        else:
            await app.go(interaction, "relations", target=user.id)

    others = await q.other_kingdoms(db, uid)
    if others:
        rows.append(app.row(app.select("Chọn đế chế", [(str(r["user_id"]), r["name"], f"Uy danh {fmt_num(r['prestige'])}", r["emblem"], r["user_id"] == target) for r in others], pick)))
    rows.append(app.row(app.user_select("…hoặc chọn một người chơi", pick_user)))
    t = await q.kingdom_brief(db, target) if target else None
    if t:
        rel, exp = await q.relation_between(db, uid, target)
        lines.append(f"\nVới {t['emblem']} **{t['name']}**: {RELATION_TEXT.get(rel, rel)}" + (f" (hết hạn <t:{exp}:R>)" if rel == "truce" and exp else ""))

        def setrel(kind, hours=0):
            return app.act(lambda: dip.set_relation(db, uid, target, kind, hours), "relations", target=target)

        B = app.btn
        rows.append(app.row(B("Hòa bình", setrel("peace"), emoji="🕊️", style=SUCCESS), B("Tuyên chiến", setrel("war"), emoji="⚔️", style=DANGER),
                            B("Đình chiến 6g", setrel("truce", 6), emoji="🤝"), B("24g", setrel("truce", 24), emoji="🤝"), B("72g", setrel("truce", 72), emoji="🤝")))
    return _P("\n".join(lines), rows, parent=("diplomacy", {}), accent=_accent(d))


# -------------------------------------------------------------------- admin
ADMIN_RES = ("gold", "wood", "stone", "food", "iron", "gems", "research")


@register("admin")
async def page_admin(app, target=0, res="gold", **_):
    g, uid, d = app.game, app.owner_id, app.kd
    from .core import _is_owner
    if not await _is_owner(app):
        return await REGISTRY_HOME(app)
    db = g.database
    lines = ["## 🛡️ Quản trị (chỉ chủ bot)", "Chọn người chơi, loại tài nguyên rồi bấm số lượng."]
    rows = []

    async def pick_user(interaction, user):
        if not await q.kingdom_brief(db, user.id):
            await app.go(interaction, "admin", banner="❌ Người này chưa có đế chế.", res=res)
        else:
            await app.go(interaction, "admin", target=user.id, res=res)

    rows.append(app.row(app.user_select("Chọn người chơi", pick_user)))
    t = await q.kingdom_brief(db, target) if target else None
    if t:
        tres = await g.get_resources(target)
        lines.append(f"\nMục tiêu: {t['emblem']} **{t['name']}** (<@{target}>) · cấp {t['level']} · uy danh {fmt_num(t['prestige'])}")
        lines.append(f"{RESOURCE_ICONS[res]} {RESOURCE_LABELS[res]}: **{fmt_num(tres.get(res, 0))}**")

        async def pick_res(interaction, v):
            await app.go(interaction, "admin", target=target, res=v)

        rows.append(app.row(app.select("Loại tài nguyên", [(k, f"{RESOURCE_ICONS[k]} {RESOURCE_LABELS[k]}", None, None, k == res) for k in ADMIN_RES], pick_res)))
        B = app.btn

        def give(n):
            return B(f"+{fmt_num(n)}", app.act(lambda: adm.admin_give(db, uid, target, res, n), "admin", target=target, res=res), style=SUCCESS)

        rows.append(app.row(give(100), give(1000), give(10000), give(100000),
                            B("Đặt về 0", app.act(lambda: adm.admin_set_zero(db, uid, target, res), "admin", target=target, res=res), emoji="🧹", style=DANGER)))

        def adj(field, delta, label):
            return B(label, app.act(lambda: adm.admin_adjust(db, uid, target, field, delta), "admin", target=target, res=res))

        rows.append(app.row(adj("level", 1, "Cấp +1"), adj("level", -1, "Cấp −1"), adj("prestige", 100, "Uy danh +100"), adj("prestige", 1000, "Uy danh +1000"),
                            B("Xóa đế chế", app.confirm(f"Xóa vĩnh viễn đế chế **{t['name']}** của <@{target}>?", lambda: adm.admin_reset(db, uid, target), "admin"), emoji="🗑️", style=DANGER)))
    return _P("\n".join(lines), rows, parent=("home", {}), accent=_accent(d))


async def REGISTRY_HOME(app):
    from . import REGISTRY
    return await REGISTRY["home"](app)


# ------------------------------------------------------------------ confirm
@register("confirm")
async def page_confirm(app, **_):
    if not app.pending:
        return await REGISTRY_HOME(app)
    text, fn, back_page, back_state = app.pending

    async def yes(interaction):
        await app._defer(interaction)
        app.pending = None
        ok, msg = await fn()
        await app.go(interaction, back_page, banner=("✅ " if ok else "❌ ") + msg, **back_state)

    async def no(interaction):
        app.pending = None
        await app.go(interaction, back_page, **back_state)

    rows = [app.row(app.btn("Xác nhận", yes, emoji="✅", style=DANGER), app.btn("Hủy", no, emoji="✖️"))]
    return _P(f"## ⚠️ Xác nhận\n{text}", rows, accent=0xC0392B)
