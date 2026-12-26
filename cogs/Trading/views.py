"""Giao diện kiểu cũ (Components V2, discord.py 2.6+): 1 bảng (Thị trường/Tài sản/Lịch sử/Cập nhật) + ô chọn mã + Nạp/Rút/Mua/Bán,
tin nhắn biểu đồ nến riêng và màn xác nhận lệnh riêng. Backend: database.py / market.py (an toàn transaction, chống bấm 2 lần)."""
import asyncio
import time
import traceback
from decimal import Decimal, ROUND_FLOOR

import discord

from . import config, database as db, renderer
from .market import ASSETS, to_vnd, is_tradable
from .modals import AmountModal, QuantityModal, parse_amount, parse_decimal

MONEY = "ZenCash"
QUOTE_TTL = 60                                    # giá xem trước có hiệu lực 60 giây
STATUS_VN = {"live": "trực tiếp", "delayed": "có thể trễ", "simulated": "MÔ PHỎNG", "stale": "dữ liệu cũ", "unavailable": "chưa có dữ liệu"}
FAIL = {"insufficient": "Không đủ số dư.", "oversell": "Bạn không sở hữu đủ số lượng để bán.", "duplicate": "Giao dịch này đã được xử lý.",
        "no_account": "Bạn chưa có tài khoản ngân hàng. Hãy tạo bằng lệnh `bank` trước.", "min": f"Số tiền nạp tối thiểu {config.DEPOSIT_MIN:,} ZenCash.",
        "invalid": "Dữ liệu giao dịch không hợp lệ.", "error": "Lỗi hệ thống, giao dịch đã được hoàn tác."}


# ---------- tiện ích ----------
def unit_of(a) -> int:
    return 1 if a.kind == "stock" else db.CRYPTO_UNIT


def fmt_qty(a, qty: int) -> str:
    if a.kind == "stock":
        return f"{qty:,}"
    # Tách phần nguyên / phần lẻ bằng số nguyên -> không bao giờ cắt số 0 của phần nguyên (90 giữ nguyên 90).
    whole, frac = divmod(int(qty), db.CRYPTO_UNIT)
    if frac == 0:
        return f"{whole:,}"
    return f"{whole:,}." + f"{frac:08d}".rstrip("0")   # chỉ bỏ số 0 thừa của phần lẻ


def value_zc(a, qty: int, price) -> int:
    return int((Decimal(qty) * to_vnd(a, price) / unit_of(a) / config.ZEN_TO_VND).to_integral_value(rounding=ROUND_FLOOR))


def price_text(a, q) -> str:
    if q.status == "unavailable":
        return "Chưa có dữ liệu"
    v = f"{to_vnd(a, q.price):,.0f} VND"
    return v if a.kind == "stock" else f"{v} (≈ {q.price:,.2f} USD)"


def data_text(q) -> str:
    return "chưa có" if q.status == "unavailable" else f"{STATUS_VN.get(q.status, q.status)} · cập nhật <t:{int(q.ts)}:R>"


def make_view(title, lines, color=None, children=()):
    view = discord.ui.LayoutView(timeout=240)
    items = [discord.ui.TextDisplay(content=f"# {title}"), discord.ui.Separator(), discord.ui.TextDisplay(content="\n".join(lines))]
    items.extend(children)
    items.append(discord.ui.Separator(visible=False))
    items.append(discord.ui.TextDisplay(content="-# Zen Market • Giao dịch bằng tiền ảo • Không phải khuyến nghị đầu tư"))
    view.add_item(discord.ui.Container(*items, accent_colour=color or discord.Colour.blurple()))
    return view


def receipt_gallery(filename: str) -> discord.ui.MediaGallery:
    """Nhúng ảnh biên lai (đính kèm cùng tin nhắn) vào bên trong Components V2."""
    return discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{filename}", description="Ảnh biên lai giao dịch"))


async def make_chart_file(cog, symbol: str, tf: str = "1M") -> discord.File:
    def work():
        a = ASSETS[symbol]; q = cog.market.quote(symbol); candles = cog.market.candles(symbol, tf)
        title = f"{symbol}/{'USD' if a.kind == 'crypto' else 'VND'}"
        sub = f"{a.name} · {STATUS_VN.get(q.status, q.status)}" + (f" · {q.change_pct:+.2f}% so với đóng cửa trước" if q.status != "unavailable" else "")
        return renderer.draw_candlestick_chart(candles, title, tf, sub, decimals=0 if q.price >= 100 else 2)
    buf = await asyncio.to_thread(work)
    return discord.File(buf, filename=f"{symbol.lower()}_bieu_do.png")


# ---------- dữ liệu cho bảng (chạy trong thread) ----------
def gather(cog, owner_id: int, selected: str, page: str) -> dict:
    m = cog.market
    holds = db.holdings(owner_id)
    need = list(ASSETS) if page == "MARKET" else list({selected, *[h["symbol"] for h in holds if h["symbol"] in ASSETS]})
    m.prefetch(need)
    quotes = {s: m.quote(s) for s in need}
    bank = db.get_bank_account(owner_id)
    d = {"wallet": db.get_wallet(owner_id), "bank": int(bank["balance"]) if bank else 0, "quotes": quotes, "holds": holds}
    if page == "HISTORY":
        d["history"] = db.recent_all(owner_id, 8)
    return d


# ---------- bảng chính ----------
class TradingView(discord.ui.LayoutView):
    def __init__(self, cog, owner_id: int, selected: str, page: str, data: dict):
        super().__init__(timeout=600)
        self.cog, self.owner_id, self.selected, self.page = cog, owner_id, selected, page
        asset = ASSETS.get(selected) or ASSETS[config.DEFAULT_SYMBOL]
        q, quotes, w = data["quotes"].get(asset.symbol), data["quotes"], data["wallet"]
        holds = {h["symbol"]: h for h in data["holds"]}
        children = [discord.ui.TextDisplay(content="# 📈 ZEN MARKET • THỊ TRƯỜNG ẢO"),
                    discord.ui.TextDisplay(content="Chứng khoán Việt Nam • Tiền mã hóa • Giao dịch mô phỏng"), discord.ui.Separator()]
        if page == "HOME":
            hold_val = sum(value_zc(ASSETS[s], h["qty"], quotes[s].price) for s, h in holds.items() if s in quotes and is_tradable(quotes[s]))
            total = data["bank"] + w["balance"] + hold_val
            mine = ""
            if asset.symbol in holds and is_tradable(q):
                h = holds[asset.symbol]; un = value_zc(asset, h["qty"], q.price) - h["cost"]
                mine = f"\n**Đang giữ:** {fmt_qty(asset, h['qty'])} · lãi/lỗ chưa thực hiện **{un:+,} ZenCash** (chưa trừ phí bán)"
            chg = f"{q.change_pct:+.2f}% (so với giá đóng cửa trước, không phải so với giá bạn mua)" if q.status != "unavailable" else "--"
            banks = " · ".join(a.symbol for a in ASSETS.values() if a.symbol in config.BANK_SYMBOLS)
            stocks = " · ".join(a.symbol for a in ASSETS.values() if a.kind == "stock" and a.symbol not in config.BANK_SYMBOLS); cryptos = " · ".join(a.symbol for a in ASSETS.values() if a.kind == "crypto")
            children.append(discord.ui.TextDisplay(content=(
                f"## Tổng quan tài sản\n**Tổng tài sản:** {total:,} {MONEY} (ngân hàng + ví + danh mục)\n**Ví giao dịch:** {w['balance']:,} {MONEY}\n**Số dư ngân hàng:** {data['bank']:,} {MONEY}\n"
                f"**Đang chọn:** `{asset.symbol}` — {asset.name}\n**Giá mới nhất:** {price_text(asset, q)}\n**Biến động:** {chg}{mine}\n**Dữ liệu:** {data_text(q)}\n"
                f"**Tỷ giá:** 1 {MONEY} = {config.ZEN_TO_VND:,.0f} VND • **Phí:** {config.FEE_PERCENT_STOCK}% mỗi chiều\n\n**Cổ phiếu ngân hàng:** {banks}\n**Cổ phiếu khác:** {stocks}\n**Tiền mã hóa:** {cryptos}")))
        elif page == "PORTFOLIO":
            lines = [f"Ví giao dịch: **{w['balance']:,} {MONEY}**", f"Lãi/lỗ đã thực hiện: **{w['realized_pnl']:+,} {MONEY}**"]
            if not holds: lines.append("Bạn chưa nắm giữ tài sản nào.")
            for s, h in holds.items():
                a = ASSETS.get(s)
                if not a: lines.append(f"**{s}** · {h['qty']} · mã không còn trong danh mục"); continue
                avg = Decimal(h["cost"]) * config.ZEN_TO_VND * unit_of(a) / h["qty"]
                if is_tradable(quotes[s]):
                    val = value_zc(a, h["qty"], quotes[s].price); v = f"giá trị ~{val:,} {MONEY} · lãi/lỗ chưa thực hiện **{val - h['cost']:+,}**"
                else:
                    v = "chưa thể định giá do thiếu giá thị trường mới"
                lines.append(f"**{s}** · {fmt_qty(a, h['qty'])} · {v} · giá vốn TB {avg:,.0f} VND/đơn vị (đã gồm phí mua)")
            children.append(discord.ui.TextDisplay(content="## Danh mục tài sản\n" + "\n".join(lines)))
        elif page == "HISTORY":
            names = {"BUY": "MUA", "SELL": "BÁN", "DEPOSIT": "NẠP", "WITHDRAW": "RÚT"}
            lines = [f"`{names.get(r['action'], r['action'])}` **{r['symbol']}** · {int(r['amount']):,} {MONEY} · <t:{int(r['created_at'])}:R> · `{r['ref']}`" for r in data["history"]]
            children.append(discord.ui.TextDisplay(content="## Giao dịch gần đây\n" + ("\n".join(lines) if lines else "Chưa có giao dịch nào.")))
        elif page == "MARKET":
            lines = [f"**{a.symbol}** · {f'{to_vnd(a, quotes[a.symbol].price):,.0f} VND' if quotes[a.symbol].status != 'unavailable' else 'Chưa có giá'} · "
                     f"{f'{quotes[a.symbol].change_pct:+.2f}%' if quotes[a.symbol].status != 'unavailable' else '--'} · {'Cổ phiếu ' + a.exchange if a.kind == 'stock' else 'Tiền mã hóa'} · "
                     f"{STATUS_VN.get(quotes[a.symbol].status)}" for a in ASSETS.values()]
            children.append(discord.ui.TextDisplay(content="## Bảng giá thị trường\n" + "\n".join(lines)))
        children += [discord.ui.Separator(), discord.ui.TextDisplay(content=f"-# {cog.market.status()}. Giao dịch chỉ dùng {MONEY} mô phỏng.")]
        S, P, G, D = discord.ButtonStyle.secondary, discord.ButtonStyle.primary, discord.ButtonStyle.success, discord.ButtonStyle.danger
        def btn(label, style, cb):
            b = discord.ui.Button(label=label, style=style); b.callback = cb; return b
        controls = discord.ui.ActionRow(btn("Thị trường", P, self.go_market), btn("Tài sản", S, self.go_portfolio), btn("Lịch sử", S, self.go_history), btn("Cập nhật", S, self.go_home))
        actions = discord.ui.ActionRow(btn("Nạp tiền", G, self.deposit), btn("Rút tiền", S, self.withdraw), btn("Mua", G, self.buy), btn("Bán", D, self.sell))
        select = discord.ui.Select(placeholder="Chọn cổ phiếu hoặc crypto", min_values=1, max_values=1, options=[
            discord.SelectOption(label=f"{a.symbol} — {a.name}"[:100], value=a.symbol, default=a.symbol == asset.symbol,
                                 description=f"{'Cổ phiếu ' + a.exchange if a.kind == 'stock' else 'Tiền mã hóa'}"[:100]) for a in list(ASSETS.values())[:25]])
        select.callback = self.select_asset
        self.add_item(discord.ui.Container(*children, controls, discord.ui.ActionRow(select), actions, accent_colour=discord.Colour.from_rgb(38, 184, 132)))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Dùng lệnh `trading` để mở bảng giao dịch riêng của bạn.", ephemeral=True)
            return False
        return True

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        traceback.print_exception(type(error), error, error.__traceback__)
        try:
            if interaction.response.is_done(): await interaction.followup.send("Có lỗi xảy ra, hãy thử lại.", ephemeral=True)
            else: await interaction.response.send_message("Có lỗi xảy ra, hãy thử lại.", ephemeral=True)
        except discord.HTTPException:
            pass

    async def _edit(self, interaction, page=None, selected=None, force=False, chart=False):
        await interaction.response.defer()
        if force: self.cog.market.force_refresh()
        np, ns = page or self.page, selected or self.selected
        view = await build_panel(self.cog, self.owner_id, ns, np)
        await interaction.edit_original_response(view=view)
        self.cog.update_panel_state(interaction.message.id, selected=ns, page=np)
        if chart: await self.cog.update_chart_for_panel(interaction.message.id)

    async def go_market(self, i): await self._edit(i, "MARKET")
    async def go_portfolio(self, i): await self._edit(i, "PORTFOLIO")
    async def go_history(self, i): await self._edit(i, "HISTORY")
    async def go_home(self, i): await self._edit(i, "HOME", force=True, chart=True)

    async def select_asset(self, interaction):
        await self._edit(interaction, "HOME", interaction.data["values"][0], chart=True)

    async def deposit(self, i): await i.response.send_modal(AmountModal(self.cog, self.owner_id, "DEPOSIT"))
    async def withdraw(self, i): await i.response.send_modal(AmountModal(self.cog, self.owner_id, "WITHDRAW"))
    async def buy(self, i): await i.response.send_modal(QuantityModal(self.cog, self.owner_id, self.selected, "BUY"))
    async def sell(self, i): await i.response.send_modal(QuantityModal(self.cog, self.owner_id, self.selected, "SELL"))


async def build_panel(cog, owner_id: int, selected: str = config.DEFAULT_SYMBOL, page: str = "HOME") -> TradingView:
    data = await asyncio.to_thread(gather, cog, owner_id, selected, page)
    return TradingView(cog, owner_id, selected, page, data)


# ---------- nạp / rút ----------
async def do_money(cog, interaction: discord.Interaction, action: str, text: str) -> None:
    uid = interaction.user.id
    acc = await asyncio.to_thread(db.get_bank_account, uid)
    if not acc:
        return await interaction.response.send_message(FAIL["no_account"], ephemeral=True)
    w = await asyncio.to_thread(db.get_wallet, uid)
    amount = parse_amount(text, acc["balance"] if action == "DEPOSIT" else w["balance"])
    if not amount or amount <= 0:
        return await interaction.response.send_message("Hãy nhập số ZenCash nguyên hợp lệ (VD: 50000, 50k, 2m, all).", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    ref = db.new_ref("DP" if action == "DEPOSIT" else "WD")
    try:
        r = await asyncio.to_thread(db.deposit if action == "DEPOSIT" else db.withdraw, ref, uid, amount)
    except Exception:
        traceback.print_exc(); r = {"ok": False, "reason": "error"}
    if r["ok"]:
        lines = [f"{'Đã nạp' if action == 'DEPOSIT' else 'Đã rút'} **{amount:,} {MONEY}**.", f"Mã GD: `{ref}`",
                 f"Số dư ngân hàng: **{r['bank_balance']:,} {MONEY}**", f"Số dư ví giao dịch: **{r['wallet_balance']:,} {MONEY}**"]
    else:
        lines = [FAIL.get(r["reason"], "Không thể hoàn tất."), "Không có khoản tiền nào bị thay đổi.", f"Số dư ví giao dịch: **{w['balance']:,} {MONEY}**"]
    if r["ok"]:
        # Nạp và rút thành công đều gửi ảnh biên lai PNG.
        try:
            receipt = await asyncio.to_thread(
                renderer.draw_money_receipt, ref, str(interaction.user), action, amount,
                r["bank_balance"], r["wallet_balance"]
            )
            fname = f"bien_lai_{ref}.png"
            await interaction.followup.send(
                view=make_view("🧾 BIÊN LAI NẠP/RÚT ZENCASH", lines, discord.Colour.green(), children=[receipt_gallery(fname)]),
                file=discord.File(receipt, filename=fname),
                ephemeral=True,
            )
        except Exception:
            traceback.print_exc()
            await interaction.followup.send(
                view=make_view("⚠️ GIAO DỊCH THÀNH CÔNG · KHÔNG TẠO ĐƯỢC ẢNH BIÊN LAI", lines, discord.Colour.green()),
                ephemeral=True,
            )
    else:
        await interaction.followup.send(
            view=make_view("GIAO DỊCH THẤT BẠI", lines, discord.Colour.red()),
            ephemeral=True,
        )
    if r["ok"]: await cog.refresh_panels_of(uid)


# ---------- mua / bán ----------
async def plan_trade(cog, uid: int, symbol: str, side: str, qty_text: str):
    """Trả (plan, None) hoặc (None, lỗi). Khóa giá 60s để 'lãi/lỗ dự kiến' khớp đúng với lệnh khớp."""
    a = ASSETS.get(symbol)
    if not a: return None, "Không tìm thấy tài sản."
    q = await asyncio.to_thread(cog.market.quote, symbol)
    if not is_tradable(q):
        return None, "Chưa lấy được giá thị trường mới cho mã này. Hãy bấm **Cập nhật** sau ít phút; bot không cho đặt lệnh bằng giá dự phòng."
    d = parse_decimal(qty_text)
    if d is None: return None, "Số lượng không hợp lệ."
    units = d * unit_of(a)
    if units != units.to_integral_value(): return None, "Số lượng có quá nhiều chữ số thập phân (crypto tối đa 8)."
    qty = int(units)
    lot = config.LOT_SIZE.get(a.exchange, 1)
    if a.kind == "stock" and side == "BUY" and qty % lot:
        return None, f"{a.symbol} ({a.exchange}) phải mua theo lô {lot} cổ phiếu."
    w = await asyncio.to_thread(db.get_wallet, uid)
    hold = next((h for h in await asyncio.to_thread(db.holdings, uid) if h["symbol"] == symbol), None)
    price_vnd = to_vnd(a, q.price); gross = value_zc(a, qty, q.price)
    if gross <= 0: return None, "Giá trị lệnh quá nhỏ."
    pct = config.FEE_PERCENT_STOCK if a.kind == "stock" else config.FEE_PERCENT_CRYPTO
    fee = db.fee_for(gross, pct)
    if side == "BUY":
        if gross + fee > w["balance"]:
            return None, f"Không đủ số dư ví giao dịch: cần {gross + fee:,} {MONEY}, hiện có {w['balance']:,}. Hãy bấm **Nạp tiền** trước."
        f_ = Decimal(pct) / 100; be = to_vnd(a, q.price * (1 + f_) / (1 - f_))
        total, label = gross + fee, "Số tiền dự kiến cần trả"
        extra = f"**Giá hòa vốn:** ≥ {be:,.0f} VND (đủ bù phí mua + bán {pct}%/chiều)"
    else:
        if not hold or qty > hold["qty"]:
            return None, f"Bạn chỉ đang giữ {fmt_qty(a, hold['qty']) if hold else 0} {symbol}."
        total, label = gross - fee, "Số tiền dự kiến nhận"
        cost_part = hold["cost"] * qty // hold["qty"]; pnl = total - cost_part
        pc = Decimal(pnl) / Decimal(cost_part) * 100 if cost_part else Decimal(0)
        extra = f"**Giá vốn phần bán:** {cost_part:,} {MONEY} (đã gồm phí mua)\n**Lãi/lỗ dự kiến:** {pnl:+,} {MONEY} ({pc:+.2f}%) {'🟢' if pnl >= 0 else '🔴'}"
    text = (f"**{'MUA' if side == 'BUY' else 'BÁN'} {symbol}**\n**Số lượng:** {fmt_qty(a, qty)}\n**Giá tham khảo:** {price_vnd:,.0f} VND ({STATUS_VN.get(q.status)})\n"
            f"**{label}:** {total:,} {MONEY} (phí {fee:,})\n{extra}\n**Tỷ giá:** 1 {MONEY} = {config.ZEN_TO_VND:,.0f} VND\n-# Giá khóa trong {QUOTE_TTL} giây. Lệnh thị trường mô phỏng.")
    return dict(symbol=symbol, side=side, qty=qty, price_vnd=price_vnd, pct=pct, gross=gross, fee=fee, ref=db.new_ref("T"), expires=time.time() + QUOTE_TTL, text=text), None


async def start_trade(cog, interaction: discord.Interaction, symbol: str, side: str, qty_text: str) -> None:
    plan, err = await plan_trade(cog, interaction.user.id, symbol, side, qty_text)
    if err:
        return await interaction.response.send_message(f"⚠️ {err}", ephemeral=True)
    await interaction.response.send_message(view=ConfirmTradeView(cog, interaction.user.id, plan), ephemeral=True)


class ConfirmTradeView(discord.ui.LayoutView):
    def __init__(self, cog, owner_id: int, plan: dict):
        super().__init__(timeout=60)
        self.cog, self.owner_id, self.plan = cog, owner_id, plan
        self.done = False
        self.lock = asyncio.Lock()
        ok = discord.ui.Button(label="Xác nhận", style=discord.ButtonStyle.success); ok.callback = self.confirm
        no = discord.ui.Button(label="Hủy", style=discord.ButtonStyle.danger); no.callback = self.cancel
        self.add_item(discord.ui.Container(discord.ui.TextDisplay(content=f"# Xác nhận {'mua' if plan['side'] == 'BUY' else 'bán'} mô phỏng"),
                                           discord.ui.TextDisplay(content=plan["text"]), discord.ui.ActionRow(ok, no), accent_colour=discord.Colour.green()))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Lệnh này thuộc về người dùng khác.", ephemeral=True); return False
        if self.done:
            await interaction.response.send_message("Lệnh này đã được xử lý.", ephemeral=True); return False
        return True

    async def confirm(self, interaction: discord.Interaction) -> None:
        async with self.lock:
            if self.done:
                return await interaction.response.send_message("Lệnh này đã được xử lý.", ephemeral=True)
            self.done = True                                   # khóa ngay, bấm lần 2 bị chặn
            p = self.plan
            if time.time() > p["expires"]:
                await interaction.response.edit_message(view=make_view("LỆNH ĐÃ HẾT HẠN", ["Giá xem trước đã hết hiệu lực. Hãy đặt lại lệnh."], discord.Colour.orange()))
                return self.stop()
            a = ASSETS[p["symbol"]]
            try:
                r = await asyncio.to_thread(db.trade, p["ref"], self.owner_id, p["symbol"], a.kind, p["side"], p["qty"], p["price_vnd"], p["pct"])
            except Exception:
                traceback.print_exc(); r = {"ok": False, "reason": "error"}
            if r["ok"]:
                lines = [f"{'Đã mua' if p['side'] == 'BUY' else 'Đã bán'} {fmt_qty(a, p['qty'])} {p['symbol']} @ {p['price_vnd']:,.0f} VND",
                         f"Giá trị {r['gross']:,} {MONEY} · phí {r['fee']:,}"]
                if p["side"] == "SELL": lines.append(f"Lãi/lỗ thực hiện: **{r['pnl']:+,} {MONEY}**")
                lines += [f"Mã GD: `{p['ref']}`", f"Ví giao dịch: **{r['wallet']:,} {MONEY}**"]
            else:
                lines = [FAIL.get(r["reason"], "Không thể hoàn tất."), "Không có tài sản hoặc số dư nào bị thay đổi."]
            await interaction.response.edit_message(view=make_view("LỆNH THÀNH CÔNG" if r["ok"] else "LỆNH THẤT BẠI", lines, discord.Colour.green() if r["ok"] else discord.Colour.red()))
            self.stop()
        if r["ok"]:
            # Cả lệnh MUA và BÁN thành công đều gửi ảnh biên lai PNG.
            try:
                receipt = await asyncio.to_thread(
                    renderer.draw_trade_receipt, p["ref"], str(interaction.user), p["side"],
                    p["symbol"], fmt_qty(a, p["qty"]), p["price_vnd"], r["gross"],
                    r["fee"], r.get("pnl", 0), r["wallet"]
                )
                await interaction.followup.send(
                    view=make_view("🧾 BIÊN LAI MUA/BÁN", [
                        f"Mã giao dịch: `{p['ref']}`",
                        f"Tài sản: **{p['symbol']}** · {'MUA' if p['side'] == 'BUY' else 'BÁN'}",
                        f"Khối lượng: **{fmt_qty(a, p['qty'])}**",
                        f"Giá khớp: **{p['price_vnd']:,.0f} VND**",
                        f"Giá trị: **{r['gross']:,} {MONEY}** · phí **{r['fee']:,} {MONEY}**",
                        *( [f"Lãi/lỗ: **{r['pnl']:+,} {MONEY}**"] if p['side'] == 'SELL' else [] ),
                        f"Số dư ví: **{r['wallet']:,} {MONEY}**",
                    ], discord.Colour.green(), children=[receipt_gallery(f"bien_lai_{p['ref']}.png")]),
                    file=discord.File(receipt, filename=f"bien_lai_{p['ref']}.png"),
                    ephemeral=True,
                )
            except Exception:
                traceback.print_exc()
            await self.cog.refresh_panels_of(self.owner_id)

    async def cancel(self, interaction: discord.Interaction) -> None:
        self.done = True
        await interaction.response.edit_message(view=make_view("ĐÃ HỦY LỆNH", ["Không có tài sản hoặc số dư nào bị thay đổi."], discord.Colour.orange()))
        self.stop()
