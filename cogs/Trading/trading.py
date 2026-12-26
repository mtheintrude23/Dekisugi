"""Cog Virtual Stock Market (discord.py 2.6+). Dùng chung bank.db với bank.py; không sửa bất kỳ Cog nào khác."""
import asyncio
import os
import time
from decimal import Decimal, InvalidOperation

import discord
from discord.ext import commands, tasks

from . import config, database as db
from .market import MarketData, FX, ASSETS
from .views import build_panel, make_chart_file, make_view
from .modals import parse_amount


async def _is_trading_admin(ctx: commands.Context) -> bool:
    ids = {int(x) for x in os.environ.get(config.OWNER_IDS_ENV, "").replace(" ", "").split(",") if x.isdigit()}
    if ctx.author.id in ids or await ctx.bot.is_owner(ctx.author):
        return True
    perms = getattr(ctx.author, "guild_permissions", None)
    return bool(perms and perms.administrator)


def admin_only():
    return commands.check(_is_trading_admin)


class TradingCog(commands.Cog):
    PANEL_LIFETIME = 14 * 60            # tin nhắn ephemeral chỉ sửa được ~15 phút

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.market = MarketData()
        self.active_panels: dict[int, dict] = {}

    async def cog_load(self) -> None:
        await asyncio.to_thread(db.init_db)
        for key, attr in (("fee_stock", "FEE_PERCENT_STOCK"), ("fee_crypto", "FEE_PERCENT_CRYPTO")):
            v = await asyncio.to_thread(db.get_setting, key)
            if v:
                setattr(config, attr, Decimal(v))
        src = await asyncio.to_thread(db.get_setting, "source")
        if src in ("yahoo", "http", "simulated"):
            self.market.source = src
        if not self.market_refresh_loop.is_running():
            self.market_refresh_loop.start()

    def cog_unload(self) -> None:
        self.market_refresh_loop.cancel()

    # ---------- bảng điều khiển ----------
    def register_panel(self, panel, chart, owner_id: int, selected: str = config.DEFAULT_SYMBOL, page: str = "HOME") -> None:
        self.active_panels[panel.id] = {"panel": panel, "chart": chart, "owner_id": owner_id, "selected": selected, "page": page, "t": time.time()}

    def update_panel_state(self, message_id: int, selected=None, page=None) -> None:
        st = self.active_panels.get(message_id)
        if st:
            if selected is not None: st["selected"] = selected
            if page is not None: st["page"] = page

    async def update_chart_for_panel(self, message_id: int) -> None:
        st = self.active_panels.get(message_id)
        if not st or not st.get("chart"):
            return
        try:
            await st["chart"].edit(attachments=[await make_chart_file(self, st["selected"])])
        except Exception:
            st["chart"] = None             # tin nhắn biểu đồ hết hạn; lần mở bảng sau sẽ tạo lại

    async def _refresh_panel(self, mid: int, st: dict) -> None:
        try:
            await st["panel"].edit(view=await build_panel(self, st["owner_id"], st["selected"], st["page"]))
        except Exception:
            self.active_panels.pop(mid, None)

    async def refresh_panels_of(self, owner_id: int) -> None:
        """Sau nạp/rút/khớp lệnh: cập nhật số dư trên bảng của người đó."""
        for mid, st in list(self.active_panels.items()):
            if st["owner_id"] == owner_id:
                await self._refresh_panel(mid, st)

    @tasks.loop(seconds=60)
    async def market_refresh_loop(self) -> None:
        now = time.time()
        for mid, st in list(self.active_panels.items()):
            if now - st["t"] > self.PANEL_LIFETIME:
                self.active_panels.pop(mid, None)
        if not self.active_panels:
            return
        await asyncio.to_thread(self.market.prefetch, list(ASSETS))
        for mid, st in list(self.active_panels.items()):
            await self._refresh_panel(mid, st)
            await self.update_chart_for_panel(mid)

    @market_refresh_loop.before_loop
    async def _before_loop(self) -> None:
        await self.bot.wait_until_ready()

    # ---------- lệnh người dùng ----------
    @commands.hybrid_command(name="trading", aliases=["stock", "ck", "market", "chungkhoan"], description="Mở thị trường chứng khoán và crypto mô phỏng")
    async def trading(self, ctx: commands.Context) -> None:
        eph = ctx.interaction is not None
        if eph:
            await ctx.defer(ephemeral=True)
        self.market.force_refresh()
        view = await build_panel(self, ctx.author.id)
        panel = await ctx.send(view=view, ephemeral=eph)      # Components V2 không gộp được với embed/content
        chart = await ctx.send(file=await make_chart_file(self, config.DEFAULT_SYMBOL), ephemeral=eph)
        self.register_panel(panel, chart, ctx.author.id, config.DEFAULT_SYMBOL, "HOME")

    @commands.hybrid_command(name="marketchart", aliases=["bieudo"], description="Xem biểu đồ nến (1D, 1W, 1M, 3M, 1Y)")
    async def marketchart(self, ctx: commands.Context, symbol: str = config.DEFAULT_SYMBOL, tf: str = "1M") -> None:
        eph = ctx.interaction is not None
        if eph:
            await ctx.defer(ephemeral=True)
        symbol, tf = symbol.upper(), tf.upper()
        if symbol not in ASSETS or tf not in ("1D", "1W", "1M", "3M", "1Y"):
            return await ctx.send("Không tìm thấy mã hoặc khung thời gian. Thử `marketchart SSI 1M`, `BTC 1D`... (khung: 1D 1W 1M 3M 1Y).", ephemeral=eph)
        await ctx.send(file=await make_chart_file(self, symbol, tf), ephemeral=eph)

    @commands.hybrid_command(name="tradinghelp", aliases=["huongdan", "stockhelp"], description="Hướng dẫn sử dụng thị trường giao dịch")
    async def tradinghelp(self, ctx: commands.Context) -> None:
        lines = ["`trading` — mở bảng thị trường", "`marketchart SSI 1M` — xem biểu đồ nến",
                 "**Nạp tiền / Rút tiền**: chuyển ZenCash giữa ngân hàng ảo và ví giao dịch (hỗ trợ `50k`, `2m`, `all`).",
                 "**Chọn mã** ở ô chọn → **Mua/Bán** → nhập số lượng → xem lãi/lỗ dự kiến → **Xác nhận**.",
                 f"Tỷ giá: **1 ZenCash = {config.ZEN_TO_VND:,.0f} VND**. Phí {config.FEE_PERCENT_STOCK}% mỗi chiều: cần giá tăng hơn ~{Decimal(config.FEE_PERCENT_STOCK) * 2}% mới có lãi (xem **Giá hòa vốn** khi mua).",
                 "Con số % trên bảng là so với giá đóng cửa trước, không phải so với giá bạn mua. Xem lãi/lỗ thật ở **Tài sản**.",
                 "Giá lấy từ Yahoo Finance, có thể trễ. Nếu không có giá mới, bot khóa đặt lệnh.", "Cổ phiếu mua theo lô 100; crypto tối đa 8 chữ số thập phân."]
        await ctx.send(view=make_view("TRADING HELP", lines), ephemeral=ctx.interaction is not None)

    # ---------- admin ----------
    @commands.hybrid_group(name="tradeadmin", description="Quản trị thị trường", invoke_without_command=True)
    @admin_only()
    async def tradeadmin(self, ctx: commands.Context) -> None:
        await ctx.send("Lệnh: `grant`, `fee`, `source`, `status`, `audit`.", ephemeral=True)

    @tradeadmin.command(name="grant", description="Cấp/trừ tiền ví giao dịch (bắt buộc có lý do)")
    @admin_only()
    async def grant(self, ctx: commands.Context, member: discord.Member, amount: int, *, reason: str) -> None:
        r = await asyncio.to_thread(db.admin_grant, ctx.author.id, member.id, amount, reason)
        if not r["ok"]:
            return await ctx.send("Thất bại: cần lý do, số tiền khác 0 và không làm ví âm.", ephemeral=True)
        await ctx.send(f"Đã điều chỉnh ví của {member.mention}: {amount:+,} ZC → còn {r['balance']:,}. Đã ghi audit.", ephemeral=True)

    @tradeadmin.command(name="fee", description="Đặt phí giao dịch (%) cho stock/crypto")
    @admin_only()
    async def fee(self, ctx: commands.Context, kind: str, percent: str, *, reason: str = "cấu hình phí") -> None:
        kind = kind.lower()
        try:
            p = Decimal(percent)
        except InvalidOperation:
            return await ctx.send("Phần trăm không hợp lệ.", ephemeral=True)
        if kind not in ("stock", "crypto") or not (Decimal(0) <= p <= Decimal(5)):
            return await ctx.send("Dùng `stock` hoặc `crypto`, phí từ 0 đến 5 (%).", ephemeral=True)
        setattr(config, "FEE_PERCENT_STOCK" if kind == "stock" else "FEE_PERCENT_CRYPTO", p)
        await asyncio.to_thread(db.set_setting, f"fee_{kind}", str(p))
        await asyncio.to_thread(db.audit, ctx.author.id, "SET_FEE", kind, None, f"{p}% — {reason}")
        await ctx.send(f"Đã đặt phí {kind} = {p}%.", ephemeral=True)

    @tradeadmin.command(name="source", description="Chọn nguồn giá: yahoo | http | simulated")
    @admin_only()
    async def source(self, ctx: commands.Context, mode: str, *, reason: str = "đổi nguồn dữ liệu") -> None:
        mode = mode.lower()
        if mode not in ("yahoo", "http", "simulated"):
            return await ctx.send("Chọn `yahoo`, `http` hoặc `simulated`.", ephemeral=True)
        self.market.source = mode
        self.market.q_cache.clear(); self.market.c_cache.clear()
        await asyncio.to_thread(db.set_setting, "source", mode)
        await asyncio.to_thread(db.audit, ctx.author.id, "SET_SOURCE", mode, None, reason)
        await ctx.send(f"Nguồn giá: **{mode}**. Cache đã xóa.", ephemeral=True)

    @tradeadmin.command(name="status", description="Xem trạng thái dữ liệu thị trường")
    @admin_only()
    async def status(self, ctx: commands.Context) -> None:
        await ctx.send(f"Nguồn: `{self.market.source}`\nTrạng thái: {self.market.status()}\n"
                       f"Phí: cổ phiếu {config.FEE_PERCENT_STOCK}% • crypto {config.FEE_PERCENT_CRYPTO}%\n"
                       f"Mã đang cache: {len(self.market.q_cache)} • Tỉ giá USD/VND: {Decimal(str(FX['usd_vnd'])):,.0f}", ephemeral=True)

    @tradeadmin.command(name="audit", description="Xem nhật ký điều chỉnh gần đây")
    @admin_only()
    async def audit(self, ctx: commands.Context, limit: int = 10) -> None:
        rows = await asyncio.to_thread(db.audit_list, max(1, min(limit, 25)))
        txt = "\n".join(f"`#{r['id']}` <t:{r['created_at']}:f> <@{r['admin_id']}> **{r['action']}** {r['target'] or ''} {r['amount'] or ''} — {r['reason']}" for r in rows) or "Chưa có nhật ký."
        await ctx.send(txt[:1900], ephemeral=True)

    async def cog_command_error(self, ctx: commands.Context, error: Exception) -> None:
        if isinstance(error, commands.CheckFailure):
            await ctx.send("Bạn không có quyền dùng lệnh quản trị này.", ephemeral=True)
        else:
            raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TradingCog(bot))
