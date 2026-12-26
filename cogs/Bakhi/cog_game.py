"""Cog chính V2: hai nhóm lệnh hybrid (slash + prefix) dùng chung một logic:
  • /luyenba  (alias: !lbk !lb !bk !game ...) — nhóm cốt lõi: tu luyện, đột phá/Thiên Kiếp, shop, chiến đấu…
  • /thegioi  (alias: !tg !bk2 ...)          — nhóm hệ thống mở rộng V2 (tách nhóm để không vượt trần 25 lệnh/nhóm của Discord)
Mọi hệ thống đều có nút trên bảng chính nên lệnh chỉ là đường tắt.
"""
from __future__ import annotations

import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

from . import boss, cultivation, inventory, items, players, progression, systems
from . import views_combat, views_core, views_market, views_misc, views_shop, views_systems, views_tribulation, views_congphap  # noqa: F401 (đăng ký các view)
from .database import GameError
from .ui import make

log = logging.getLogger("bakhi")


async def show(ctx: commands.Context, name: str, **kw) -> None:
    """Mở một giao diện Components V2 (hoạt động cho cả slash lẫn prefix)."""
    view = make(name, ctx.bot, ctx.author, **kw)
    await view.load()
    view.message = await ctx.send(view=view)


def _choices(rows, current: str):
    cur = (current or "").lower()
    out = []
    for it, label in rows:
        if cur in it.name.lower() or cur in it.id:
            out.append(app_commands.Choice(name=label[:100], value=it.id))
        if len(out) >= 25:
            break
    return out


# ==============================================================================================
# NHÓM MỞ RỘNG V2 — /thegioi
# ==============================================================================================
class TheGioi(commands.Cog, name="Thế Giới Luyện Bá Khí"):
    """Hệ thống mở rộng V2. Tách nhóm riêng vì Discord giới hạn 25 lệnh con mỗi nhóm."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.hybrid_group(name="thegioi", aliases=["tg", "world", "the-gioi", "bk2", "hethong"], fallback="menu",
                           invoke_without_command=True,
                           description="Các hệ thống mở rộng: Chợ Dân, Linh Thú, Bí Cảnh, Tháp, Tông Môn…")
    async def thegioi(self, ctx: commands.Context) -> None:
        """Mở bảng chính — mọi hệ thống đều có nút trên bảng chính /luyenba."""
        await players.require_profile(ctx.author.id)
        await show(ctx, "main", notice=(
            "🏰 **Thế Giới V2** — dùng nút trên bảng chính hoặc lệnh nhanh:\n"
            "`thegioi chodan` 🛒 • `thegioi raoban` 📤 • `thegioi pet` 🐉 • `thegioi bicanh` 🌀 • `thegioi thap` 🗼 • "
            "`thegioi bequan` 🧘 • `thegioi tongmon` 🏯 • `thegioi truyen-thua` 📜 • `thegioi dongphu` 🏡 • "
            "`thegioi maton` 👑 • `thegioi muapvp` 🏆"))

    @thegioi.command(name="cho-dan", aliases=["chodan", "market", "thi-truong", "thitruong", "cho-nguoi-choi", "trade"],
                     description="Chợ Người Chơi: mua - bán đồ giữa người chơi (phí sàn 5%)")
    async def cho_dan(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "market")

    @thegioi.command(name="rao-ban", aliases=["raoban", "ban-do", "bando", "sell", "dang-ban", "dangban"],
                     description="Rao bán vật phẩm lên Chợ Người Chơi")
    async def rao_ban(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "market-sell")

    @thegioi.command(name="linh-thu", aliases=["linhthu", "pet", "thu-phuc", "thuphuc", "thu-cung", "thucung"],
                     description="Panel Linh Thú: thu phục, bồi dưỡng Linh Quả, tiến hóa bằng Tiên Lộ")
    async def linh_thu(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "pet")

    @thegioi.command(name="cong-phap", aliases=["congphap", "cp", "kinh-thu", "tam-phap"],
                     description="Công Pháp: dùng điểm chiến đấu (giết quái) để roll công pháp 5 bậc, trang bị để dùng khi đánh nhau")
    async def cong_phap(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "congphap")

    @thegioi.command(name="bi-canh", aliases=["bicanh", "realm", "kham-pha", "khampha", "explore"],
                     description="Bí Cảnh ngẫu nhiên: kho báu, yêu thú, bẫy, tiền bối, truyền thừa (4 lượt/ngày)")
    async def bi_canh(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "realm")

    @thegioi.command(name="thap-vo-tan", aliases=["thapvotan", "tower", "thap", "votan"],
                     description="Tháp Vô Tận: leo tầng, boss mỗi 10 tầng, thưởng tuần theo kỷ lục")
    async def thap_vo_tan(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "tower")

    @thegioi.command(name="be-quan", aliases=["bequan", "meditate", "nghi-duong", "an-tu", "antu"],
                     description="Bế Quan: 1/4/8/24 giờ, Ngưng Thần Hương x2 EXP, rời sớm nhận 60%")
    async def be_quan(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "seclusion")

    @thegioi.command(name="be-quan-nhan", aliases=["bequannhan", "xuat-quan", "xuatquan"],
                     description="Nhận thành quả Bế Quan (hoặc mở bảng Bế Quan)")
    async def be_quan_nhan(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "seclusion", notice="Bấm **🚪 Nhận thành quả** để xuất quan.")

    @thegioi.command(name="tong-mon", aliases=["tongmon", "sect", "bang-hoi", "banghoi", "guild", "mon-pha", "monpha"],
                     description="Tông Môn: lập môn phái, góp quỹ thăng cấp, buff EXP toàn môn")
    async def tong_mon(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "sect")

    @thegioi.command(name="truyen-thua", aliases=["truyenthua", "inheritance", "dao-pha", "daopha", "chon-dao"],
                     description="Truyền Thừa: chọn con đường đạo (+EXP, +tỉ lệ đột phá, không đổi được)")
    async def truyen_thua(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "inherit")

    @thegioi.command(name="dong-phu", aliases=["dongphu", "cave", "nha", "phu"],
                     description="Động Phủ: khai phá, nâng cấp, thu hoạch linh thạch theo thời gian")
    async def dong_phu(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "cave")

    @thegioi.command(name="ma-ton", aliases=["maton", "demon-lord", "maton-giang-the", "demon"],
                     description="Ma Tôn giáng thế: chém boss server 3 đòn/ngày, nhận thưởng theo ATK")
    async def ma_ton(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "demon")

    @thegioi.command(name="pvp-mua", aliases=["pvpmua", "season", "mua-pvp", "mua-giai"],
                     description="Xem điểm PvP mùa hiện tại")
    async def pvp_mua(self, ctx: commands.Context) -> None:
        msg = await systems.season_info(ctx.author.id)
        await show(ctx, "main", notice=msg)


# ==============================================================================================
# NHÓM CỐT LÕI — /luyenba
# ==============================================================================================
class LuyenBaKhi(commands.Cog, name="Luyện Bá Khí"):
    """Game tu tiên Luyện Bá Khí."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        await systems.init()
        self.maintenance.start()

    async def cog_unload(self) -> None:
        self.maintenance.cancel()

    @tasks.loop(seconds=45)
    async def maintenance(self) -> None:
        try:
            await boss.ensure_world_bosses()
        except Exception:
            log.exception("Lỗi bảo trì boss thế giới")

    @maintenance.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()

    async def cog_command_error(self, ctx: commands.Context, error: Exception) -> None:
        err = getattr(error, "original", error)
        if isinstance(err, GameError):
            msg = f"⚠️ {err}"
        elif isinstance(error, commands.MissingRequiredArgument):
            msg = f"⚠️ Thiếu tham số `{error.param.name}`. Dùng `{ctx.clean_prefix}help {ctx.command.qualified_name}` để xem cách dùng."
        elif isinstance(error, (commands.BadArgument, commands.BadLiteralArgument, commands.RangeError)):
            msg = "⚠️ Tham số không hợp lệ."
        elif isinstance(error, commands.CommandOnCooldown):
            msg = f"⏳ Vui lòng thử lại sau {error.retry_after:.0f}s."
        elif isinstance(error, commands.CheckFailure):
            msg = "⚠️ Bạn không thể dùng lệnh này."
        else:
            log.exception("Lỗi lệnh luyenba", exc_info=error)
            msg = "❌ Có lỗi xảy ra, vui lòng thử lại sau."
        try:
            await ctx.send(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    @commands.hybrid_group(name="luyenba", aliases=["lbk", "lb", "bk", "ba-khi", "bachi", "luyen-ba", "game"],
                           fallback="khi", invoke_without_command=True,
                           description="Mở giao diện chính Luyện Bá Khí (lần đầu sẽ tạo nhân vật)")
    async def luyenba(self, ctx: commands.Context) -> None:
        """Mở giao diện chính (lần đầu sẽ tạo nhân vật)."""
        _, created = await players.ensure_player(ctx.author.id, ctx.author.display_name)
        note = ("🎉 Chào mừng đạo hữu bước vào con đường **Luyện Bá Khí**! Hãy bắt đầu bằng **Tu luyện** 🧘 và ghé **Shop** 🏪."
                if created else "")
        await show(ctx, "main", notice=note)

    @luyenba.command(name="ho-so", aliases=["hs", "hoso", "profile", "me", "char", "nhan-vat", "nv-info"], description="Xem hồ sơ nhân vật")
    @app_commands.describe(nguoi="Người chơi muốn xem (bỏ trống = bạn)")
    async def ho_so(self, ctx: commands.Context, nguoi: Optional[discord.Member] = None) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "profile", target=nguoi or ctx.author)

    @luyenba.command(name="tu-luyen", aliases=["tu", "tl", "tu-uyen", "tuyen", "cultivate", "train", "luyen", "luyenkhi", "tx"], description="Tu luyện một lần để nhận EXP")
    async def tu_luyen(self, ctx: commands.Context) -> None:
        msg = await cultivation.cultivate(ctx.author.id)
        await show(ctx, "main", notice=msg)

    @luyenba.command(name="dot-pha", aliases=["dp", "breakthrough", "dotpha", "pha-canh", "len-canh-gioi", "thang-cap", "viet-kiep"],
                     description="Đột phá: vượt Cửu Cửu Thiên Kiếp để lên cảnh giới mới")
    async def dot_pha(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "tribulation")

    @luyenba.command(name="thien-kiep", aliases=["thienkiep", "kiep", "tk", "loikiep", "luyen-kiep", "luyenkiep", "tribulation"],
                     description="Mở bảng Cửu Cửu Thiên Kiếp: vượt kiếp khi đột phá, luyện kiếp lấy tài nguyên")
    async def thien_kiep(self, ctx: commands.Context) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "tribulation")

    @luyenba.command(name="ho-phap", aliases=["hopha", "npc-ho-phap", "thue-ho-phap", "guardian"],
                     description="Thuê NPC Hộ Pháp: giảm sát thương kiếp + cứu một lần khi vỡ kiếp")
    async def ho_phap(self, ctx: commands.Context) -> None:
        msg = await cultivation.hire_guardian(ctx.author.id)
        await show(ctx, "main", notice=msg)

    @luyenba.command(name="shop", aliases=["s", "cuahang", "cua-hang", "store", "tiem", "chowt", "shopnpc"],
                     description="Cửa hàng NPC (gồm mục Chợ Thiên Kiếp: pháp bảo, đan hộ kiếp, bùa)")
    async def shop(self, ctx: commands.Context) -> None:
        await show(ctx, "shop")

    @luyenba.command(name="mua", aliases=["buy", "purchase", "mua-do", "muado", "shop-mua"], description="Mua vật phẩm (có bước xác nhận)")
    @app_commands.describe(item="Tên vật phẩm (mã vật phẩm khi dùng prefix)", so_luong="Số lượng (1-99)")
    async def mua(self, ctx: commands.Context, item: str, so_luong: commands.Range[int, 1, 99] = 1) -> None:
        await players.require_profile(ctx.author.id)
        await show(ctx, "buy", item_id=item, qty=so_luong)

    @mua.autocomplete("item")
    async def _mua_ac(self, interaction: discord.Interaction, current: str):
        rows = [(i, f"{i.emoji} {i.name} • {i.price:,} tiền") for i in sorted(items.CATALOG.values(), key=lambda x: (x.cat, x.price))
                if i.buyable]
        return _choices(rows, current)

    @luyenba.command(name="tu-do", aliases=["td", "tudo", "inv", "inventory", "bag", "tui-do", "tuido", "kho"], description="Xem túi đồ")
    async def tu_do(self, ctx: commands.Context) -> None:
        await show(ctx, "inventory")

    @luyenba.command(name="trang-bi", aliases=["tb", "equip", "trangbi", "mac", "trang-suc", "wear"], description="Trang bị vũ khí / giáp / phụ kiện đã sở hữu")
    @app_commands.describe(item="Vật phẩm trong túi đồ")
    async def trang_bi(self, ctx: commands.Context, item: str) -> None:
        msg = await inventory.equip(ctx.author.id, item)
        await show(ctx, "inventory", notice=msg, cat="all")

    @trang_bi.autocomplete("item")
    async def _tb_ac(self, interaction: discord.Interaction, current: str):
        inv = await inventory.get_inventory(interaction.user.id)
        return _choices([(items.CATALOG[k], f"{items.CATALOG[k].emoji} {items.CATALOG[k].name} ({items.SLOT_NAME[items.CATALOG[k].slot]})")
                         for k in inv if k in items.CATALOG and items.CATALOG[k].slot], current)

    @luyenba.command(name="thao-trang-bi", aliases=["thao-tb", "untb", "thao", "thao-trangbi", "unequip", "go-do"], description="Tháo trang bị (weapon / armor / accessory)")
    async def thao_trang_bi(self, ctx: commands.Context, o: str) -> None:
        if o not in ("weapon", "armor", "accessory"):
            await ctx.send("⚠️ Ô trang bị phải là weapon / armor / accessory.", ephemeral=True)
            return
        msg = await inventory.unequip(ctx.author.id, o)
        await show(ctx, "inventory", notice=msg)

    @luyenba.command(name="su-dung", aliases=["sd", "use", "dung", "dung-do", "dungdo", "su-dung-do", "item-use"], description="Sử dụng vật phẩm (đan dược, rương...)")
    @app_commands.describe(item="Vật phẩm trong túi đồ", so_luong="Số lượng (chỉ áp dụng cho rương)")
    async def su_dung(self, ctx: commands.Context, item: str, so_luong: commands.Range[int, 1, 10] = 1) -> None:
        msg = await inventory.use_item(ctx.author.id, item, so_luong)
        await show(ctx, "inventory", notice=msg)

    @su_dung.autocomplete("item")
    async def _sd_ac(self, interaction: discord.Interaction, current: str):
        inv = await inventory.get_inventory(interaction.user.id)
        return _choices([(items.CATALOG[k], f"{items.CATALOG[k].emoji} {items.CATALOG[k].name} x{v}")
                         for k, v in inv.items() if k in items.CATALOG and items.CATALOG[k].use], current)

    @luyenba.command(name="che-tao", aliases=["ct", "craft", "chetao", "luyen-dan", "luyendan", "tao-do", "che"], description="Chế tạo đan dược từ nguyên liệu")
    @app_commands.describe(item="Vật phẩm muốn chế tạo")
    async def che_tao(self, ctx: commands.Context, item: str) -> None:
        msg = await inventory.craft(ctx.author.id, item)
        await show(ctx, "inventory", notice=msg)

    @che_tao.autocomplete("item")
    async def _ct_ac(self, interaction: discord.Interaction, current: str):
        return _choices([(items.CATALOG[k], f"{items.CATALOG[k].emoji} {items.CATALOG[k].name}") for k in items.RECIPES], current)

    @luyenba.command(name="chien-dau", aliases=["cd", "pve", "chien", "danh-quai", "danhquai", "farm", "fight", "combat"], description="Chọn khu vực và đánh quái (PvE)")
    async def chien_dau(self, ctx: commands.Context) -> None:
        await show(ctx, "combat")

    @luyenba.command(name="pvp", aliases=["dau", "thach-dau", "thachdau", "challenge", "pk", "arena"], description="Thách đấu người chơi khác")
    @app_commands.describe(doi_thu="Người bạn muốn thách đấu")
    async def pvp(self, ctx: commands.Context, doi_thu: discord.Member) -> None:
        await views_combat.send_challenge(ctx.bot, ctx.author, doi_thu, lambda v: ctx.send(view=v))

    @luyenba.command(name="boss", aliases=["b", "danh-boss", "danhboss", "world-boss", "wb"], description="Xem và đánh boss")
    async def boss_cmd(self, ctx: commands.Context) -> None:
        await show(ctx, "boss")

    @luyenba.command(name="nhiem-vu", aliases=["nv", "quest", "nhiemvu", "nhiem-vu-hang-ngay", "missions", "mission"], description="Nhiệm vụ hằng ngày và dài hạn")
    async def nhiem_vu(self, ctx: commands.Context) -> None:
        await show(ctx, "quests", tab="daily")

    @luyenba.command(name="thanh-tuu", aliases=["tt", "ach", "achievement", "achievements", "thanhtuu", "moc"], description="Xem và nhận thưởng thành tựu")
    async def thanh_tuu(self, ctx: commands.Context) -> None:
        await show(ctx, "quests", tab="ach")

    @luyenba.command(name="diem-danh", aliases=["dd", "checkin", "daily", "nhan-thuong", "nhanthuong", "diemdanh"], description="Điểm danh nhận thưởng hằng ngày")
    async def diem_danh(self, ctx: commands.Context) -> None:
        msg = await progression.daily_checkin(ctx.author.id)
        await show(ctx, "main", notice=msg)

    @luyenba.command(name="top", aliases=["rank", "bxh", "leaderboard", "xep-hang", "xephang", "top-player"], description="Bảng xếp hạng")
    async def top(self, ctx: commands.Context) -> None:
        await show(ctx, "top")

    @luyenba.command(name="lich-su", aliases=["ls", "history", "lichsu", "log", "transactions", "nhat-ky"], description="Lịch sử giao dịch và trận đấu")
    async def lich_su(self, ctx: commands.Context) -> None:
        await show(ctx, "history")


async def setup(bot) -> None:
    await bot.add_cog(LuyenBaKhi(bot))
    await bot.add_cog(TheGioi(bot))
