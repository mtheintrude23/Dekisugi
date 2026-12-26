"""V2 — Chợ Người Chơi (Components V2): duyệt hàng, rao bán (modal số lượng + giá), hủy rao, lịch sử."""
from __future__ import annotations

import discord

from . import config, items, market
from .database import GameError
from .inventory import get_inventory
from .players import require_profile
from .ui import GameView, QtyModal, economy_balance, register

B = discord.ButtonStyle
LIST_CAP = 25
PER_HISTORY = 10


def _it(iid: str) -> items.Item:
    it = items.CATALOG.get(iid)
    if not it:
        raise GameError("Vật phẩm không còn tồn tại trong danh mục.")
    return it


@register("market")
class MarketView(GameView):
    """Bảng chính Chợ Dân: duyệt lượt rao, mua có xác nhận."""

    def __init__(self, bot, owner, selected: int | None = None, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.selected = selected
        self.rows: list[dict] = []

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        self.balance = await economy_balance(self.owner.id)
        self.rows, self.total = await market.browse(LIST_CAP)
        if self.rows and self.selected not in {r["id"] for r in self.rows}:
            self.selected = self.rows[0]["id"]
        self.build()

    def build(self) -> None:
        c = self.begin()
        self.text(c, f"## 🛒 Chợ Người Chơi\n{config.MONEY} Số dư: **{self.balance:,}** • "
                     f"{len(self.rows)}/{self.total} lượt rao (mới nhất) • Phí sàn **{config.MARKET_FEE:.0%}**")
        self.sep(c)
        self.notice_block(c)
        sel = next((r for r in self.rows if r["id"] == self.selected), None)
        lines = []
        for r in self.rows:
            it = items.CATALOG.get(r["item_id"])
            if not it:
                continue
            mark = "🔹" if sel and r["id"] == sel["id"] else "▫️"
            lines.append(f"{mark} {it.label} x**{r['qty']}** — **{r['unit_price']:,}** {config.MONEY}/món "
                         f"• tổng **{r['unit_price'] * r['qty']:,}**\n-# Người bán: {r['seller_name'] or r['seller']}")
        self.text(c, "\n".join(lines) or "🪶 Chợ đang vắng khách — hãy là người đầu tiên rao hàng!", 1800)
        if sel:
            it = items.CATALOG.get(sel["item_id"])
            if it:
                total = sel["unit_price"] * sel["qty"]
                own = " (của bạn)" if sel["seller"] == self.owner.id else ""
                self.text(c, f"-# Đang chọn: **{it.label} x{sel['qty']}** — tổng **{total:,}** {config.MONEY}{own}\n"
                             f"-# {items.short_info(it)}", 700)
        self.sep(c)

        async def pick(i, v):
            self.selected = int(v)
            self.build()
            await i.response.edit_message(view=self)

        async def buy(i):
            if not sel:
                raise GameError("Hãy chọn một lượt rao trước.")
            if sel["seller"] == self.owner.id:
                raise GameError("Đây là lượt rao của bạn — dùng **Khoản của tôi** để hủy.")
            await self.go(i, ConfirmMarketBuy(self.bot, self.owner, sel["id"]))

        if self.rows:
            opts = []
            for r in self.rows[:LIST_CAP]:
                it = items.CATALOG.get(r["item_id"])
                if not it:
                    continue
                opts.append(discord.SelectOption(label=f"{it.name} x{r['qty']} — {r['unit_price']:,}", value=str(r["id"]),
                                                 emoji=it.emoji, description=f"bán bởi {r['seller_name'] or r['seller']}"[:100],
                                                 default=r["id"] == self.selected))
            c.add_item(discord.ui.ActionRow(self.select("Chọn lượt rao…", opts, pick)))
        c.add_item(discord.ui.ActionRow(
            self.button("Mua", buy, style=B.success, emoji="💰", disabled=sel is None),
            self.button("Đăng bán", lambda i: self.goto(i, "market-sell"), style=B.primary, emoji="📤"),
            self.button("Khoản của tôi", lambda i: self.goto(i, "market-mine"), emoji="📦"),
            self.button("Lịch sử", lambda i: self.goto(i, "market-history"), emoji="🧾"),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)


class ConfirmMarketBuy(GameView):
    def __init__(self, bot, owner, listing_id: int):
        super().__init__(bot, owner, timeout=90)
        self.listing_id = listing_id
        self.row: dict | None = None

    async def load(self) -> None:
        rows, _ = await market.browse(200)
        self.row = next((r for r in rows if r["id"] == self.listing_id), None)
        if not self.row:
            raise GameError("Lượt rao không tồn tại (có thể vừa được mua).")
        self.balance = await economy_balance(self.owner.id)
        self.build()

    def build(self) -> None:
        r, it = self.row, _it(self.row["item_id"])
        total = r["unit_price"] * r["qty"]
        c = self.begin()
        self.text(c, "## 💰 Xác nhận mua hàng (Chợ Dân)")
        self.sep(c)
        self.notice_block(c)
        after = self.balance - total
        self.text(c, f"{it.label} x**{r['qty']}** • {items.short_info(it)}\n"
                     f"Người bán: **{r['seller_name'] or r['seller']}**\n"
                     f"**Tổng:** {total:,} {config.MONEY} (giá {r['unit_price']:,}/món)\n"
                     f"{config.MONEY} Số dư: {self.balance:,} → " + (f"**{after:,}**" if after >= 0 else "**⚠️ không đủ tiền**"), 1500)
        self.sep(c)
        c.add_item(discord.ui.ActionRow(
            self.button("Xác nhận mua", self.confirm, style=B.success, emoji="✅", disabled=after < 0),
            self.button("Hủy", lambda i: self.goto(i, "market", notice="Đã hủy giao dịch."), style=B.danger, emoji="❌")))
        self.finish(c)

    async def confirm(self, interaction: discord.Interaction) -> None:
        self.busy, self.notice = True, "⏳ Đang xử lý giao dịch…"
        self.build()
        await interaction.response.edit_message(view=self)
        try:
            msg = await market.buy(self.owner.id, self.listing_id)
        except GameError as e:
            msg = f"⚠️ {e}"
        except Exception:
            msg = "❌ Có lỗi khi giao dịch, nếu bị trừ tiền hệ thống sẽ tự hoàn lại."
        v = MarketView(self.bot, self.owner, notice=msg)
        await v.load()
        self.busy = False
        self.stop()
        await interaction.edit_original_response(view=v)
        v.message = interaction.message


class PriceModal(discord.ui.Modal):
    def __init__(self, title: str, callback, maximum: int = config.MARKET_MAX_PRICE):
        super().__init__(title=title[:45], timeout=120)
        self.cb = callback
        self.price = discord.ui.TextInput(label="Giá bán mỗi món", placeholder=f"{config.MARKET_MIN_PRICE:,} - {maximum:,}",
                                          max_length=15, required=True)
        self.add_item(self.price)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            p = int(str(self.price.value).replace(",", "").replace(".", "").strip())
        except ValueError:
            return await interaction.response.send_message("⚠️ Giá không hợp lệ (chỉ nhập số).", ephemeral=True)
        if not (config.MARKET_MIN_PRICE <= p <= config.MARKET_MAX_PRICE):
            return await interaction.response.send_message(
                f"⚠️ Giá mỗi món phải từ {config.MARKET_MIN_PRICE:,} đến {config.MARKET_MAX_PRICE:,}.", ephemeral=True)
        await self.cb(interaction, p)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        msg = f"⚠️ {error}" if isinstance(error, GameError) else "❌ Có lỗi xảy ra."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)


@register("market-sell")
class MarketSellView(GameView):
    """Rao bán: chọn vật phẩm trong túi → (số lượng) → giá → xác nhận."""

    def __init__(self, bot, owner, selected: str | None = None, qty: int = 1, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.selected = selected
        self.qty = qty

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        self.inv = await get_inventory(self.owner.id)
        self.balance = await economy_balance(self.owner.id)
        self.list = sorted([items.CATALOG[k] for k in self.inv if k in items.CATALOG and items.CATALOG[k].sell > 0],
                           key=lambda i: (i.req, i.price))
        if self.list and self.selected not in {i.id for i in self.list}:
            self.selected = self.list[0].id
        self.build()

    def build(self) -> None:
        c = self.begin()
        sel = items.CATALOG.get(self.selected) if self.selected else None
        self.text(c, f"## 📤 Đăng bán — Chợ Người Chơi\n{config.MONEY} Phí sàn **{config.MARKET_FEE:.0%}** "
                     f"• tối đa **{config.MARKET_MAX_LISTINGS}** lượt rao\n"
                     f"-# Vật phẩm rao sẽ được giữ ký gửi (escrow) đến khi bán được hoặc bạn hủy.")
        self.sep(c)
        self.notice_block(c)
        if sel:
            have = self.inv.get(sel.id, 0)
            qty = min(self.qty, have)
            self.text(c, f"### {sel.label}\n{items.short_info(sel)}\n🎒 Đang có: **{have}** • "
                         f"Số lượng rao: **{qty}**\n"
                         f"💡 Giá gợi ý: **{sel.price:,}** {config.MONEY}/món (giá shop) — bạn tự đặt giá tự do.", 1100)
        else:
            self.text(c, "Túi đồ không có vật phẩm nào bán được. Ghé Shop hoặc săn quái trước nhé!")
        self.sep(c)

        async def pick(i, v):
            self.selected = v
            self.qty = 1
            self.build()
            await i.response.edit_message(view=self)

        async def post(i):
            if not sel:
                raise GameError("Không có vật phẩm để rao.")
            have = self.inv.get(sel.id, 0)
            if have <= 0:
                raise GameError("Bạn không có vật phẩm này.")

            def ask_price(inter, q: int):
                async def cb(ip: discord.Interaction, price: int):
                    v = ConfirmMarketSell(self.bot, self.owner, sel.id, q, price)
                    await v.load()
                    self.stop()
                    await ip.response.edit_message(view=v)
                    v.message = ip.message
                return cb

            async def qty_cb(inter, q):
                await inter.response.send_modal(PriceModal(f"Rao {sel.name} x{q}", ask_price(i, q)))

            if sel.stack > 1 and have > 1:
                await i.response.send_modal(QtyModal(f"Rao {sel.name}", "Số lượng rao", qty_cb, have))
            else:
                await qty_cb(i, 1)

        if self.list:
            opts = [discord.SelectOption(label=f"{it.name} x{self.inv[it.id]}", value=it.id, emoji=it.emoji,
                                         description=f"giá shop {it.price:,}"[:100], default=it.id == self.selected)
                    for it in self.list[:LIST_CAP]]
            c.add_item(discord.ui.ActionRow(self.select("Chọn vật phẩm rao…", opts, pick)))
        c.add_item(discord.ui.ActionRow(
            self.button("📤 Đăng bán", post, style=B.success, disabled=not sel),
            self.button("Chợ chính", lambda i: self.goto(i, "market"), emoji="🛒"),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)


class ConfirmMarketSell(GameView):
    def __init__(self, bot, owner, item_id: str, qty: int, unit_price: int):
        super().__init__(bot, owner, timeout=90)
        self.item_id, self.qty, self.unit_price = item_id, qty, unit_price

    async def load(self) -> None:
        self.balance = await economy_balance(self.owner.id)
        self.build()

    def build(self) -> None:
        it = _it(self.item_id)
        total = self.unit_price * self.qty
        payout = market.payout_of(self.unit_price, self.qty)
        fee = total - payout
        c = self.begin()
        self.text(c, "## 📤 Xác nhận đăng bán")
        self.sep(c)
        self.notice_block(c)
        self.text(c, f"{it.label} x**{self.qty}** • {items.short_info(it)}\n"
                     f"💰 Giá rao: **{self.unit_price:,}** {config.MONEY}/món\n"
                     f"📦 Tổng giá: **{total:,}** {config.MONEY}\n"
                     f"💸 Phí sàn ({config.MARKET_FEE:.0%}): {fee:,} → **Bạn nhận: {payout:,}** khi bán hết", 1400)
        self.sep(c)
        c.add_item(discord.ui.ActionRow(
            self.button("Xác nhận rao", self.confirm, style=B.success, emoji="✅"),
            self.button("Hủy", lambda i: self.goto(i, "market-sell", notice="Đã hủy đăng bán."), style=B.danger, emoji="❌")))
        self.finish(c)

    async def confirm(self, interaction: discord.Interaction) -> None:
        self.busy, self.notice = True, "⏳ Đang đăng bán…"
        self.build()
        await interaction.response.edit_message(view=self)
        try:
            msg = await market.list_item(self.owner.id, self.item_id, self.qty, self.unit_price)
        except GameError as e:
            msg = f"⚠️ {e}"
        except Exception:
            msg = "❌ Có lỗi khi đăng bán."
        v = MarketMineView(self.bot, self.owner, notice=msg)
        await v.load()
        self.busy = False
        self.stop()
        await interaction.edit_original_response(view=v)
        v.message = interaction.message


@register("market-mine")
class MarketMineView(GameView):
    def __init__(self, bot, owner, selected: int | None = None, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.selected = selected

    async def load(self) -> None:
        self.rows = await market.my_listings(self.owner.id)
        if self.rows and self.selected not in {r["id"] for r in self.rows}:
            self.selected = self.rows[0]["id"]
        self.build()

    def build(self) -> None:
        c = self.begin()
        self.text(c, f"## 📦 Khoản rao của tôi\n{len(self.rows)}/{config.MARKET_MAX_LISTINGS} lượt rao đang mở")
        self.sep(c)
        self.notice_block(c)
        lines = []
        for r in self.rows:
            it = items.CATALOG.get(r["item_id"])
            if not it:
                continue
            mark = "🔹" if r["id"] == self.selected else "▫️"
            lines.append(f"{mark} {it.label} x{r['qty']} — {r['unit_price']:,} {config.MONEY}/món "
                         f"(bán hết nhận {market.payout_of(r['unit_price'], r['qty']):,})")
        self.text(c, "\n".join(lines) or "Bạn chưa rao món nào. Dùng **Đăng bán** ở Chợ chính nhé!", 1600)
        self.sep(c)

        async def pick(i, v):
            self.selected = int(v)
            self.build()
            await i.response.edit_message(view=self)

        async def cancel(i):
            if not self.selected:
                raise GameError("Hãy chọn lượt rao muốn hủy.")
            await self.act(i, lambda: market.cancel(self.owner.id, self.selected))

        if self.rows:
            opts = []
            for r in self.rows:
                it = items.CATALOG.get(r["item_id"])
                if it:
                    opts.append(discord.SelectOption(label=f"{it.name} x{r['qty']} — {r['unit_price']:,}", value=str(r["id"]),
                                                     emoji=it.emoji, default=r["id"] == self.selected))
            c.add_item(discord.ui.ActionRow(self.select("Chọn lượt rao…", opts, pick)))
        c.add_item(discord.ui.ActionRow(
            self.button("Hủy rao", cancel, style=B.danger, emoji="↩️", disabled=not self.rows),
            self.button("Đăng bán", lambda i: self.goto(i, "market-sell"), style=B.primary, emoji="📤"),
            self.button("Chợ chính", lambda i: self.goto(i, "market"), emoji="🛒"),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)


@register("market-history")
class MarketHistoryView(GameView):
    async def load(self) -> None:
        await require_profile(self.owner.id)
        self.rows = await market.history(self.owner.id, PER_HISTORY)
        self.build()

    def build(self) -> None:
        c = self.begin()
        self.text(c, "## 🧾 Lịch sử Chợ Dân\n10 giao dịch gần nhất liên quan đến bạn")
        self.sep(c)
        self.notice_block(c)
        lines = []
        for r in self.rows:
            it = items.CATALOG.get(r["item_id"])
            name = it.label if it else r["item_id"]
            if r["status"] == "sold":
                role = "📤 Bán" if r["seller"] == self.owner.id else "📥 Mua"
                lines.append(f"`{r['id']}` {role} **{name}** x{r['qty']} • {r['unit_price']:,} {config.MONEY}/món "
                             f"(phí {r['fee']:,})")
            else:
                lines.append(f"`{r['id']}` ↩️ Hủy rao **{name}** x{r['qty']}")
        self.text(c, "\n".join(lines) or "Chưa có giao dịch nào.", 1700)
        self.sep(c)
        c.add_item(discord.ui.ActionRow(
            self.button("Làm mới", lambda i: self.act(i, self._noop), emoji="🔄"),
            self.button("Chợ chính", lambda i: self.goto(i, "market"), emoji="🛒"),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)

    async def _noop(self) -> str:
        return ""
