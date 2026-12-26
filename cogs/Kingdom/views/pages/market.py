from ... import queries as q
from ...constants import RESOURCE_ICONS, RESOURCE_LABELS
from ...systems.trading import NPC_STOCK, buy_market_stock, buy_order, cancel_order, create_order, get_market_stock
from ...utils import fmt_num
from . import register
from .core import PRIMARY, SUCCESS, _P, _accent

SELLABLE = ("wood", "stone", "food", "iron", "gems", "research")
QTY_CHOICES = (10, 50, 100, 250, 500, 1000, 2500, 5000)
PRICE_LADDER = (1, 2, 3, 5, 8, 10, 12, 15, 20, 25, 30, 40, 50, 75, 100, 150, 200, 300, 500, 750, 1000, 2000, 5000)


def _res_name(k):
    return f"{RESOURCE_ICONS.get(k, '')} {RESOURCE_LABELS.get(k, k)}"


async def _has_market(app):
    return any(b["kind"] == "market" and b["level"] >= 1 for b in await app.game.get_buildings(app.owner_id))


@register("market")
async def page_market(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    stock, refresh_at = await get_market_stock(g.database)
    orders = await q.open_orders(g.database, limit=8)
    res = await g.get_resources(uid)
    has = await _has_market(app)
    lines = ["## 🛒 Chợ vương quốc", f"🪙 Vàng của bạn: **{fmt_num(res.get('gold', 0))}**"]
    if not has:
        lines.append("⚠️ Bạn cần xây **Chợ** để mua/bán.")
    lines.append("\n### 📦 Hàng NPC (làm mới <t:%d:R>)" % refresh_at)
    for r in stock:
        lines.append(f"{_res_name(r['resource'])} · **{fmt_num(r['quantity'])}** · {fmt_num(r['price_each'])} vàng/đv")
    lines.append("\n### 🤝 Người chơi đang bán")
    if orders:
        for o in orders:
            lines.append(f"`#{o['id']}` {_res_name(o['resource'])} ×{fmt_num(o['remaining'])} · {fmt_num(o['price_each'])} vàng/đv · <@{o['seller_id']}>")
    else:
        lines.append("Chưa có đơn của người chơi.")
    B = app.btn
    rows = [app.row(B("Mua hàng NPC", app.nav("market_npc"), emoji="📦", style=PRIMARY), B("Mua của người chơi", app.nav("market_p2p"), emoji="🤝"),
                    B("Đăng bán", app.nav("market_sell"), emoji="📤", style=SUCCESS), B("Đơn của tôi", app.nav("market_mine"), emoji="📋"),
                    B("Lịch sử", app.nav("market_history"), emoji="🧾"))]
    return _P("\n".join(lines), rows, parent=("home", {}), accent=_accent(d))


@register("market_npc")
async def page_market_npc(app, good="food", **_):
    g, uid, d = app.game, app.owner_id, app.kd
    stock, _r = await get_market_stock(g.database)
    by = {r["resource"]: r for r in stock}
    item = by.get(good) or stock[0]
    good = item["resource"]
    gold = (await g.get_resources(uid)).get("gold", 0)
    price = int(item["price_each"])
    maxn = min(int(item["quantity"]), gold // price if price else 0, 100000)
    has = await _has_market(app)
    lines = ["## 📦 Mua hàng NPC", f"{_res_name(good)} · còn **{fmt_num(item['quantity'])}** · **{fmt_num(price)}** vàng/đv",
             f"🪙 Vàng: **{fmt_num(gold)}** · mua tối đa lúc này: **{fmt_num(maxn)}**"]
    if not has:
        lines.append("⚠️ Cần xây Chợ trước.")

    def buy(n):
        return app.btn(f"×{n}", app.act(lambda: buy_market_stock(g.database, uid, good, n)), emoji="🛍️", style=SUCCESS, disabled=(not has or maxn < n))

    async def pick(interaction, value):
        await app.go(interaction, "market_npc", good=value)

    opts = [(r["resource"], f"{_res_name(r['resource'])}", f"{fmt_num(r['price_each'])} vàng/đv · còn {fmt_num(r['quantity'])}", None, r["resource"] == good) for r in stock]
    max_btn = app.btn(f"Tối đa ({fmt_num(maxn)})", app.act(lambda: buy_market_stock(g.database, uid, good, maxn)), emoji="💪", style=PRIMARY, disabled=(not has or maxn < 1))
    rows = [app.row(app.select("Chọn mặt hàng", opts, pick)), app.row(buy(10), buy(50), buy(100), buy(500), max_btn)]
    return _P("\n".join(lines), rows, parent=("market", {}), accent=_accent(d))


@register("market_p2p")
async def page_market_p2p(app, order=0, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    orders = await q.open_orders(g.database, exclude_user=uid)
    gold = (await g.get_resources(uid)).get("gold", 0)
    has = await _has_market(app)
    lines = ["## 🤝 Mua của người chơi", f"🪙 Vàng: **{fmt_num(gold)}**"]
    if not has:
        lines.append("⚠️ Cần xây Chợ trước.")
    rows = []

    async def pick(interaction, value):
        await app.go(interaction, "market_p2p", order=int(value))

    if not orders:
        lines.append("Hiện chưa có đơn bán nào của người chơi khác.")
    else:
        opts = [(str(o["id"]), f"#{o['id']} · {RESOURCE_LABELS.get(o['resource'], o['resource'])} ×{fmt_num(o['remaining'])}",
                 f"{fmt_num(o['price_each'])} vàng/đv", RESOURCE_ICONS.get(o["resource"]), o["id"] == order) for o in orders]
        rows.append(app.row(app.select("Chọn đơn hàng", opts, pick)))
    cur = next((o for o in orders if o["id"] == order), None)
    if cur:
        price = int(cur["price_each"])
        maxn = min(int(cur["remaining"]), gold // price if price else 0)
        lines.append(f"\nĐơn **#{cur['id']}**: {_res_name(cur['resource'])} ×{fmt_num(cur['remaining'])} · {fmt_num(price)} vàng/đv · <@{cur['seller_id']}>")
        lines.append(f"Mua tối đa lúc này: **{fmt_num(maxn)}**")
        sizes = [n for n in (10, 50, 100) if n < maxn]
        btns = [app.btn(f"×{n}", app.act(lambda n=n: buy_order(g.database, uid, cur["id"], n), "market_p2p"), emoji="🛍️", style=SUCCESS, disabled=not has) for n in sizes]
        btns.append(app.btn(f"Tối đa ({fmt_num(maxn)})", app.act(lambda: buy_order(g.database, uid, cur["id"], maxn), "market_p2p"), emoji="💪", style=PRIMARY, disabled=(not has or maxn < 1)))
        rows.append(app.row(*btns))
    return _P("\n".join(lines), rows, parent=("market", {}), accent=_accent(d))


@register("market_sell")
async def page_market_sell(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    s = app.session.setdefault("sell", {"res": None, "qty": None, "price": None})
    res = await g.get_resources(uid)
    has = await _has_market(app)
    stock, _r = await get_market_stock(g.database)
    ref = {r["resource"]: r["price_each"] for r in stock}
    lines = ["## 📤 Đăng bán", "Chọn tài nguyên, số lượng và giá — rồi bấm **Đăng bán**. Hàng được ký gửi an toàn tại chợ.", ""]
    if not has:
        lines.append("⚠️ Cần xây Chợ trước.")
    if s["res"]:
        have = res.get(s["res"], 0)
        if s["qty"] and s["qty"] > have:
            s["qty"] = have or None
        lines.append(f"Tài nguyên: {_res_name(s['res'])} (đang có **{fmt_num(have)}**)" + (f" · giá NPC tham khảo **{ref[s['res']]}**" if s["res"] in ref else ""))
    else:
        lines.append("Tài nguyên: *chưa chọn*")
    lines.append(f"Số lượng: **{fmt_num(s['qty'])}**" if s["qty"] else "Số lượng: *chưa chọn*")
    lines.append(f"Giá mỗi đơn vị: **{fmt_num(s['price'])}** vàng" if s["price"] else "Giá mỗi đơn vị: *chưa chọn*")
    ready = bool(s["res"] and s["qty"] and s["price"])
    if ready:
        lines.append(f"\n💰 Tổng nếu bán hết: **{fmt_num(s['qty'] * s['price'])}** vàng (trước phí chợ)")

    async def pick_res(interaction, v):
        s["res"], s["qty"] = v, None
        await app.go(interaction, "market_sell")

    async def pick_qty(interaction, v):
        s["qty"] = res.get(s["res"], 0) if v == "all" else int(v)
        await app.go(interaction, "market_sell")

    async def pick_price(interaction, v):
        s["price"] = int(v)
        await app.go(interaction, "market_sell")

    rows = [app.row(app.select("① Chọn tài nguyên", [(k, _res_name(k), f"Đang có {fmt_num(res.get(k, 0))}", None, k == s["res"]) for k in SELLABLE], pick_res))]
    if s["res"]:
        have = res.get(s["res"], 0)
        qopts = [(str(n), f"{fmt_num(n)}", None, None, n == s["qty"]) for n in QTY_CHOICES if n <= have]
        if have > 0:
            qopts.append(("all", f"Tất cả ({fmt_num(have)})", None, None, s["qty"] == have))
        if qopts:
            rows.append(app.row(app.select("② Chọn số lượng", qopts, pick_qty)))
        else:
            lines.append("⚠️ Bạn không có tài nguyên này để bán.")
        rows.append(app.row(app.select("③ Chọn giá (vàng/đơn vị)", [(str(p), f"{fmt_num(p)} vàng", None, None, p == s["price"]) for p in PRICE_LADDER], pick_price)))

    async def submit():
        ok, msg = await create_order(g.database, uid, s["res"], s["qty"], s["price"])
        if ok:
            app.session["sell"] = {"res": None, "qty": None, "price": None}
        return ok, msg

    async def go_sell(interaction):
        await app._defer(interaction)
        ok, msg = await submit()
        await app.go(interaction, "market_mine" if ok else "market_sell", banner=("📤 " if ok else "❌ ") + msg)

    rows.append(app.row(app.btn("Đăng bán", go_sell, emoji="📤", style=SUCCESS, disabled=(not ready or not has))))
    return _P("\n".join(lines), rows, parent=("market", {}), accent=_accent(d))


@register("market_mine")
async def page_market_mine(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    orders = await q.my_orders(g.database, uid)
    lines = ["## 📋 Đơn bán của tôi"]
    rows = []
    if not orders:
        lines.append("Bạn chưa có đơn nào đang mở.")
    else:
        for o in orders:
            lines.append(f"`#{o['id']}` {_res_name(o['resource'])} ×{fmt_num(o['remaining'])} · {fmt_num(o['price_each'])} vàng/đv")

        async def cancel(interaction, v):
            ok, msg = await cancel_order(g.database, uid, int(v))
            await app.go(interaction, "market_mine", banner=("↩️ " if ok else "❌ ") + msg)

        opts = [(str(o["id"]), f"Hủy #{o['id']} · {RESOURCE_LABELS.get(o['resource'], o['resource'])} ×{fmt_num(o['remaining'])}", f"{fmt_num(o['price_each'])} vàng/đv", "↩️", False) for o in orders]
        rows.append(app.row(app.select("Chọn đơn để hủy (hoàn lại hàng chưa bán)", opts, cancel)))
    rows.append(app.row(app.btn("Đăng bán thêm", app.nav("market_sell"), emoji="📤", style=SUCCESS)))
    return _P("\n".join(lines), rows, parent=("market", {}), accent=_accent(d))


@register("market_history")
async def page_market_history(app, **_):
    g, uid, d = app.game, app.owner_id, app.kd
    hist = await q.trade_history(g.database, uid)
    lines = ["## 🧾 Lịch sử giao dịch"]
    for r in hist:
        side = "🛍️ Mua" if r["buyer_id"] == uid else "📤 Bán"
        src = "NPC" if r["seller_id"] == 0 else f"đơn #{r['order_id']}"
        lines.append(f"{side} {_res_name(r['resource'])} ×{fmt_num(r['quantity'])} · {fmt_num(r['quantity'] * r['price_each'])} vàng · {src} · <t:{r['created_at']}:R>")
    if not hist:
        lines.append("Bạn chưa có giao dịch nào.")
    return _P("\n".join(lines), [], parent=("market", {}), accent=_accent(d))
