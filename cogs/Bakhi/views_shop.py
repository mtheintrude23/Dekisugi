"""Shop, xác nhận mua, túi đồ, chế tạo."""
from __future__ import annotations

import discord

from . import config, inventory, items
from .database import GameError, connect, many
from .players import get_profile, require_profile
from .ui import GameView, QtyModal, economy_balance, money, paginate, register

B = discord.ButtonStyle
PER_PAGE_SHOP, PER_PAGE_INV = 5, 6


def rarity_tag(it) -> str:
    return f"{config.RARITY_EMOJI[it.rarity]} {config.RARITY_NAMES[it.rarity]}"


def detail_text(it, have: int = 0, equipped: bool = False) -> str:
    lines = [f"### {it.label}", f"{rarity_tag(it)} • Yêu cầu **cấp {it.req}** ({config.realm_label(it.req)})", it.desc]
    if it.stats:
        lines.append(f"📊 {items.stat_text(it.stats)}")
    if it.use:
        extra = []
        if it.daily:
            extra.append(f"tối đa {it.daily}/ngày")
        if it.cd:
            extra.append(f"hồi {it.cd}s")
        if extra:
            lines.append("⏱️ " + ", ".join(extra))
    if it.id in items.RECIPES:
        lines.append(f"🔨 Công thức: {inventory.recipe_text(it.id)}")
    lines.append(f"{config.MONEY} Giá **{it.price:,}**" + (f" • Bán lại **{it.sell:,}**" if it.sell else "")
                 + f"\n🎒 Đang có: **{have}**" + (" • 🎽 Đang trang bị" if equipped else ""))
    return "\n".join(lines)


def cat_options(selected: str, with_all: bool = False, shop: bool = True) -> list:
    cats = items.SHOP_CATEGORIES if shop else items.CATEGORIES
    opts = [discord.SelectOption(label="Tất cả", value="all", emoji="📦", default=selected == "all")] if with_all else []
    opts += [discord.SelectOption(label=n, value=k, emoji=e, default=selected == k) for k, n, e in cats]
    return opts


@register("shop")
class ShopView(GameView):
    def __init__(self, bot, owner, cat: str = "weapon", page: int = 0, selected: str | None = None,
                 detail: bool = False, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.cat, self.page, self.selected, self.detail = cat, page, selected, detail

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        self.balance = await economy_balance(self.owner.id)
        self.inv = await inventory.get_inventory(self.owner.id)
        self.events = {e["event"] for e in await inventory.active_events()}
        self.list = sorted([i for i in items.CATALOG.values() if i.cat == self.cat and i.buyable],
                           key=lambda i: (i.req, i.price))
        self.build()

    def build(self) -> None:
        page_items, self.page, pages = paginate(self.list, self.page, PER_PAGE_SHOP)
        if page_items and (self.selected not in {i.id for i in page_items}):
            self.selected = page_items[0].id
        sel = items.CATALOG.get(self.selected) if self.selected else None
        eqs = set(self.prof.equipment.values())
        c = self.begin()
        name = items.CAT_NAME[self.cat]
        self.text(c, f"## 🏪 Cửa hàng — {items.CAT_EMOJI[self.cat]} {name}\n{config.MONEY} Số dư: **{self.balance:,}** • Cấp **{self.prof.level}**"
                     f" • Trang {self.page + 1}/{pages}")
        self.sep(c)
        self.notice_block(c)
        lines = []
        for it in page_items:
            mark = "🎽" if it.id in eqs else ("✅" if self.inv.get(it.id) else ("🔒" if self.prof.level < it.req else "▫️"))
            if it.event and it.event not in self.events:
                mark = "⛔"
            lines.append(f"{mark} {it.label} {config.RARITY_EMOJI[it.rarity]} • Lv.{it.req} • **{it.price:,}** {config.MONEY}\n"
                         f"-# {items.short_info(it)}")
        self.text(c, "\n".join(lines) or "Chưa có vật phẩm nào trong danh mục này.")
        if sel and self.detail:
            self.sep(c)
            self.text(c, detail_text(sel, self.inv.get(sel.id, 0), sel.id in eqs), 900)
        elif sel:
            self.text(c, f"-# Đang chọn: **{sel.label}** • bấm 🔍 để xem chi tiết • ⛔ sự kiện chưa mở • 🔒 chưa đủ cấp")
        self.sep(c)

        async def on_cat(i, v):
            await self.goto(i, "shop", cat=v)

        async def on_item(i, v):
            self.selected = v
            self.build()
            await i.response.edit_message(view=self)

        async def prev(i):
            self.page -= 1
            self.build()
            await i.response.edit_message(view=self)

        async def nxt(i):
            self.page += 1
            self.build()
            await i.response.edit_message(view=self)

        async def tog(i):
            self.detail = not self.detail
            self.build()
            await i.response.edit_message(view=self)

        async def buy(i):
            if not sel:
                raise GameError("Hãy chọn vật phẩm trước.")
            await self.go(i, ConfirmBuyView(self.bot, self.owner, sel.id, 1, self.cat, self.page))

        async def buy_many(i):
            if not sel or sel.stack == 1:
                raise GameError("Vật phẩm này chỉ mua từng cái một.")

            async def after(inter, qty):
                v = ConfirmBuyView(self.bot, self.owner, sel.id, qty, self.cat, self.page)
                await v.load()
                self.stop()
                await inter.response.edit_message(view=v)
                v.message = inter.message
            await i.response.send_modal(QtyModal(f"Mua {sel.name}", "Số lượng", after, min(99, sel.stack)))

        c.add_item(discord.ui.ActionRow(self.select("Chọn danh mục…", cat_options(self.cat), on_cat)))
        if page_items:
            opts = [discord.SelectOption(label=it.name[:100], value=it.id, description=f"Lv.{it.req} • {it.price:,}"[:100],
                                         emoji=it.emoji, default=it.id == self.selected) for it in page_items]
            c.add_item(discord.ui.ActionRow(self.select("Chọn vật phẩm…", opts, on_item)))
        c.add_item(discord.ui.ActionRow(
            self.button("Trước", prev, emoji="◀️", disabled=self.page <= 0),
            self.button("Sau", nxt, emoji="▶️", disabled=self.page >= pages - 1),
            self.button("Chi tiết", tog, emoji="🔍", style=B.primary if self.detail else B.secondary)))
        c.add_item(discord.ui.ActionRow(
            self.button("Mua", buy, style=B.success, emoji="🛒", disabled=sel is None),
            self.button("Mua nhiều", buy_many, emoji="📦", disabled=sel is None or sel.stack == 1),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)


class ConfirmBuyView(GameView):
    def __init__(self, bot, owner, item_id: str, qty: int, cat: str = "weapon", page: int = 0):
        super().__init__(bot, owner, timeout=90)
        self.item = items.CATALOG[item_id]
        self.qty, self.cat, self.page = qty, cat, page

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        self.balance = await economy_balance(self.owner.id)
        self.build()

    def build(self) -> None:
        it, total = self.item, self.item.price * self.qty
        c = self.begin()
        self.text(c, f"## 🛒 Xác nhận mua hàng")
        self.sep(c)
        self.notice_block(c)
        after = self.balance - total
        self.text(c, f"{detail_text(it)}\n\n**Số lượng:** {self.qty}\n**Tổng tiền:** {total:,} {config.MONEY}\n"
                     f"{config.MONEY} Số dư hiện tại: {self.balance:,} → sau khi mua: "
                     + (f"**{after:,}**" if after >= 0 else "**⚠️ không đủ tiền**"), 1500)
        self.sep(c)
        c.add_item(discord.ui.ActionRow(
            self.button("Xác nhận mua", self.confirm, style=B.success, emoji="✅", disabled=after < 0),
            self.button("Hủy", self.cancel, style=B.danger, emoji="❌")))
        self.finish(c)

    async def cancel(self, interaction) -> None:
        await self.go(interaction, ShopView(self.bot, self.owner, cat=self.cat, page=self.page, selected=self.item.id,
                                            notice="Đã hủy giao dịch."))

    async def confirm(self, interaction) -> None:
        self.busy, self.notice = True, "⏳ Đang xử lý giao dịch…"
        self.build()
        await interaction.response.edit_message(view=self)
        try:
            msg = await inventory.buy(self.owner.id, self.item.id, self.qty)
        except GameError as e:
            msg = f"⚠️ {e}"
        except Exception:
            msg = "❌ Có lỗi khi mua hàng, nếu bị trừ tiền hệ thống sẽ tự hoàn lại."
        v = ShopView(self.bot, self.owner, cat=self.cat, page=self.page, selected=self.item.id, notice=msg)
        await v.load()
        self.busy = False
        self.stop()
        await interaction.edit_original_response(view=v)
        v.message = interaction.message


@register("buy")
def _make_buy(bot, owner, item_id: str = "", qty: int = 1, **kw):
    it = items.CATALOG.get(item_id)
    if not it:
        raise GameError("Vật phẩm không tồn tại.")
    return ConfirmBuyView(bot, owner, item_id, qty, it.cat if it.cat != "material" else "weapon")


@register("inventory")
class InventoryView(GameView):
    def __init__(self, bot, owner, cat: str = "all", page: int = 0, selected: str | None = None, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.cat, self.page, self.selected = cat, page, selected

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        self.inv = await inventory.get_inventory(self.owner.id)
        self.balance = await economy_balance(self.owner.id)
        self.list = sorted([items.CATALOG[k] for k in self.inv if k in items.CATALOG and (self.cat == "all" or items.CATALOG[k].cat == self.cat)],
                           key=lambda i: (list(items.CAT_NAME).index(i.cat), i.req, i.price))
        self.build()

    def build(self) -> None:
        page_items, self.page, pages = paginate(self.list, self.page, PER_PAGE_INV)
        if page_items and self.selected not in {i.id for i in page_items}:
            self.selected = page_items[0].id
        sel = items.CATALOG.get(self.selected) if page_items and self.selected else None
        eqs = self.prof.equipment
        c = self.begin()
        self.text(c, f"## 🎒 Túi đồ — {'Tất cả' if self.cat == 'all' else items.CAT_NAME[self.cat]}\n"
                     f"{config.MONEY} **{self.balance:,}** • Trang {self.page + 1}/{pages} • {len(self.list)} loại")
        self.sep(c)
        self.notice_block(c)
        slots = []
        for slot, label in items.SLOT_NAME.items():
            it = items.CATALOG.get(eqs.get(slot, ""))
            slots.append(f"{label}: **{it.label if it else '—'}**")
        self.text(c, "🎽 " + " • ".join(slots))
        lines = []
        for it in page_items:
            mark = "🎽" if it.id in eqs.values() else "▫️"
            lines.append(f"{mark} {it.label} x**{self.inv[it.id]}** {config.RARITY_EMOJI[it.rarity]}\n-# {items.short_info(it)}")
        self.text(c, "\n".join(lines) or "Túi đồ trống. Hãy ghé Shop hoặc đi săn quái!")
        if sel:
            self.text(c, f"-# Đang chọn: **{sel.label}**" + (" (đang trang bị)" if sel.id in eqs.values() else ""))
        self.sep(c)

        async def on_cat(i, v):
            await self.goto(i, "inventory", cat=v)

        async def on_item(i, v):
            self.selected = v
            self.build()
            await i.response.edit_message(view=self)

        async def prev(i):
            self.page -= 1
            self.build()
            await i.response.edit_message(view=self)

        async def nxt(i):
            self.page += 1
            self.build()
            await i.response.edit_message(view=self)

        uid = self.owner.id

        async def equip(i):
            await self.act(i, lambda: inventory.equip(uid, sel.id))

        async def unequip(i):
            await self.act(i, lambda: inventory.unequip(uid, sel.slot))

        async def use(i):
            if "chest" in (sel.use or {}) and self.inv.get(sel.id, 0) > 1:
                async def after(inter, qty):
                    self.busy, self.notice = True, "⏳ Đang mở…"
                    self.build()
                    await inter.response.edit_message(view=self)
                    try:
                        self.notice = await inventory.use_item(uid, sel.id, qty)
                    except GameError as e:
                        self.notice = f"⚠️ {e}"
                    self.busy = False
                    await self.load()
                    await inter.edit_original_response(view=self)
                return await i.response.send_modal(QtyModal(f"Mở {sel.name}", "Số rương muốn mở", after, min(10, self.inv[sel.id])))
            await self.act(i, lambda: inventory.use_item(uid, sel.id, 1))

        async def sell(i):
            async def after(inter, qty):
                self.busy, self.notice = True, "⏳ Đang bán…"
                self.build()
                await inter.response.edit_message(view=self)
                try:
                    self.notice = await inventory.sell(uid, sel.id, qty)
                except GameError as e:
                    self.notice = f"⚠️ {e}"
                self.busy = False
                await self.load()
                await inter.edit_original_response(view=self)
            if sel.stack == 1 or self.inv.get(sel.id, 0) == 1:
                return await self.act(i, lambda: inventory.sell(uid, sel.id, 1))
            await i.response.send_modal(QtyModal(f"Bán {sel.name}", "Số lượng bán", after, self.inv[sel.id]))

        c.add_item(discord.ui.ActionRow(self.select("Lọc theo danh mục…", cat_options(self.cat, True, shop=False), on_cat)))
        if page_items:
            opts = [discord.SelectOption(label=it.name[:100], value=it.id, description=f"x{self.inv[it.id]}",
                                         emoji=it.emoji, default=it.id == self.selected) for it in page_items]
            c.add_item(discord.ui.ActionRow(self.select("Chọn vật phẩm…", opts, on_item)))
        c.add_item(discord.ui.ActionRow(
            self.button("Trước", prev, emoji="◀️", disabled=self.page <= 0),
            self.button("Sau", nxt, emoji="▶️", disabled=self.page >= pages - 1),
            self.button("Chế tạo", lambda i: self.goto(i, "craft"), emoji="🔨"),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        is_eq = bool(sel and sel.id in eqs.values())
        c.add_item(discord.ui.ActionRow(
            self.button("Trang bị", equip, style=B.success, emoji="🎽", disabled=not (sel and sel.slot) or is_eq),
            self.button("Tháo", unequip, emoji="🧰", disabled=not is_eq),
            self.button("Dùng", use, style=B.primary, emoji="💊", disabled=not (sel and sel.use)),
            self.button("Bán", sell, style=B.danger, emoji="💱", disabled=not (sel and sel.sell > 0) or is_eq)))
        self.finish(c)


@register("craft")
class CraftView(GameView):
    def __init__(self, bot, owner, selected: str | None = None, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.selected = selected or next(iter(items.RECIPES))

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        self.inv = await inventory.get_inventory(self.owner.id)
        self.build()

    def build(self) -> None:
        c = self.begin()
        self.text(c, "## 🔨 Chế tạo\nDùng nguyên liệu rơi từ quái để chế tạo đan dược.")
        self.sep(c)
        self.notice_block(c)
        lines = []
        for rid, rec in items.RECIPES.items():
            it = items.CATALOG[rid]
            can = all(self.inv.get(m, 0) >= n for m, n in rec.items()) and self.prof.level >= it.req
            lines.append(f"{'✅' if can else '▫️'} {it.label} (Lv.{it.req})\n-# {inventory.recipe_text(rid)}")
        self.text(c, "\n".join(lines))
        mats = [f"{items.CATALOG[k].emoji}{items.CATALOG[k].name} x{v}" for k, v in self.inv.items() if items.CATALOG[k].cat == "material"]
        self.text(c, "🪨 Nguyên liệu của bạn: " + (", ".join(mats) or "chưa có"), 800)
        self.sep(c)
        uid = self.owner.id

        async def pick(i, v):
            self.selected = v
            self.build()
            await i.response.edit_message(view=self)

        async def make_it(i):
            await self.act(i, lambda: inventory.craft(uid, self.selected))

        opts = [discord.SelectOption(label=items.CATALOG[r].name, value=r, emoji=items.CATALOG[r].emoji,
                                     default=r == self.selected) for r in items.RECIPES]
        c.add_item(discord.ui.ActionRow(self.select("Chọn công thức…", opts, pick)))
        c.add_item(discord.ui.ActionRow(
            self.button("Chế tạo", make_it, style=B.success, emoji="🔨"),
            self.button("Quay lại", lambda i: self.goto(i, "inventory"), emoji="⬅️")))
        self.finish(c)
