import json
import logging
import math
import os
import re
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands
from discord.ui import (
    ActionRow, Button, Container, LayoutView, MediaGallery, Section, Separator,
    TextDisplay, Thumbnail,
)

import utils
from top_renderer import render_top_image
from wallet import VN, Wallet

MONEY = "<:cun_money:1581528656772206603>"
NO_PING = discord.AllowedMentions.none()


HISTORY_PAGE_SIZE = 8

ESC = "\u001b"  # ký tự ESC thật, bắt buộc có thì Discord mới hiện màu ANSI
BLUE = f"{ESC}[1;34m"  # xanh: tiền vào
RED = f"{ESC}[1;31m"   # đỏ: tiền ra
RESET = f"{ESC}[0m"
MENTION_RE = re.compile(r"<@!?(\d+)>")


class HistoryView(LayoutView):
    """Lịch sử giao dịch (Components V2, có màu theo tiền vào/ra) + nút chuyển trang."""

    def __init__(self, viewer_id: int, target: discord.abc.User, guild: discord.Guild | None = None):
        super().__init__(timeout=180)
        self.viewer_id = viewer_id
        self.target = target
        self.guild = guild
        self.page = 0
        self.message: discord.Message | None = None

    async def on_timeout(self) -> None:
        for item in self.walk_children():
            if isinstance(item, Button):
                item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self, allowed_mentions=NO_PING)
            except discord.HTTPException:
                pass

    def _plain(self, reason: str) -> str:
        """Khối code không hiện được @mention nên đổi <@id> thành tên hiển thị."""

        def repl(m: re.Match) -> str:
            uid = int(m.group(1))
            member = self.guild.get_member(uid) if self.guild else None
            return "@" + (member.display_name if member else f"ID {uid}")

        return MENTION_RE.sub(repl, reason).replace("`", "'")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.viewer_id:
            await interaction.response.send_message(
                "Đây không phải bảng lịch sử của bạn!", ephemeral=True
            )
            return False
        return True

    async def render(self) -> None:
        uid = self.target.id
        total = await Wallet.history_count(uid)
        pages = max(1, math.ceil(total / HISTORY_PAGE_SIZE))
        self.page = max(0, min(self.page, pages - 1))
        rows = await Wallet.history(uid, HISTORY_PAGE_SIZE, self.page * HISTORY_PAGE_SIZE)
        balance = await Wallet.balance(uid)

        if rows:
            entries = []
            for delta, after, reason, ts in rows:
                colour_code = BLUE if delta > 0 else RED
                when = datetime.fromtimestamp(ts, VN).strftime("%d/%m %H:%M")
                entries.append(
                    f"{colour_code}{delta:+,} ZenCash | {self._plain(reason or '')[:200]}{RESET}\n"
                    f"  {when} | Số dư sau: {after:,}"
                )
            body = "```ansi\n" + "\n".join(entries) + "\n```"
        else:
            body = "Chưa có giao dịch nào."

        net = sum(r[0] for r in rows)
        colour = (
            discord.Colour.green() if net > 0
            else discord.Colour.red() if net < 0
            else discord.Colour.blurple()
        )

        children = [
            TextDisplay(f"# {MONEY} Lịch sử giao dịch\n{self.target.mention} • Số dư: **{balance:,}** {MONEY}"),
            Separator(visible=True),
            TextDisplay(body),
            Separator(visible=True),
            TextDisplay(f"-# Trang {self.page + 1}/{pages} • {total:,} giao dịch"),
        ]
        if pages > 1:
            prev_btn = Button(label="◀", style=discord.ButtonStyle.secondary, disabled=self.page == 0)
            next_btn = Button(
                label="▶", style=discord.ButtonStyle.secondary, disabled=self.page >= pages - 1
            )
            prev_btn.callback = self._prev
            next_btn.callback = self._next
            children.append(ActionRow(prev_btn, next_btn))

        self.clear_items()
        self.add_item(Container(*children, accent_colour=colour))

    async def _prev(self, interaction: discord.Interaction) -> None:
        self.page -= 1
        await self.render()
        await interaction.response.edit_message(view=self, allowed_mentions=NO_PING)

    async def _next(self, interaction: discord.Interaction) -> None:
        self.page += 1
        await self.render()
        await interaction.response.edit_message(view=self, allowed_mentions=NO_PING)


CONFIRM_SECONDS = 30


class GiveConfirm(discord.ui.View):
    """Xác nhận chuyển tiền: chỉ người gửi bấm được."""

    def __init__(self, sender: discord.abc.User, receiver: discord.abc.User, amount: int):
        super().__init__(timeout=CONFIRM_SECONDS)
        self.sender = sender
        self.receiver = receiver
        self.amount = amount
        self.message: discord.Message | None = None
        self.finished = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.sender.id:
            await interaction.response.send_message(
                "Đây không phải giao dịch của bạn!", ephemeral=True
            )
            return False
        return not self.finished

    def _lock(self) -> None:
        for item in self.children:
            item.disabled = True

    @discord.ui.button(label="Xác nhận", emoji="✅", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.finished = True
        self.stop()
        await interaction.response.defer()
        try:
            await interaction.message.delete()
        except discord.HTTPException:
            pass

        if await Wallet.transfer(self.sender.id, self.receiver.id, self.amount):
            await interaction.followup.send(
                f"**{self.sender.mention}** đã chuyển **{self.amount:,} {MONEY}** "
                f"cho **{self.receiver.mention}** thành công!"
            )
        else:
            await interaction.followup.send(
                f"**{self.sender.mention}**, Bạn không đủ {MONEY} để chuyển!"
            )

    @discord.ui.button(label="Hủy", emoji="❌", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.finished = True
        self.stop()
        self._lock()
        await interaction.response.edit_message(
            content=f"**{self.sender.mention}**, Bạn đã hủy giao dịch.", view=self
        )

    async def on_timeout(self) -> None:
        if self.finished or self.message is None:
            return
        self._lock()
        try:
            await self.message.edit(
                content=f"**{self.sender.mention}**, Giao dịch đã bị hủy do hết thời gian xác nhận.",
                view=self,
            )
        except discord.HTTPException:
            pass


PINK = 0xEC8686

# ---------- Danh sách admin bot (lưu file JSON, owner mới được thêm/xóa) ----------
ADMIN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "eco_admins.json")


def load_admins() -> set[int]:
    try:
        with open(ADMIN_FILE, encoding="utf-8") as f:
            return {int(x) for x in json.load(f)}
    except (OSError, ValueError, TypeError):
        return set()


def save_admins(ids: set[int]) -> None:
    os.makedirs(os.path.dirname(ADMIN_FILE), exist_ok=True)
    with open(ADMIN_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(sorted(ids), f)
    os.replace(ADMIN_FILE + ".tmp", ADMIN_FILE)


def eco_admin():
    """Owner hoặc người đã được /eco addadmin mới dùng được lệnh eco."""

    async def predicate(ctx: commands.Context) -> bool:
        return await ctx.bot.is_owner(ctx.author) or ctx.author.id in load_admins()

    return commands.check(predicate)


class Notice(LayoutView):
    """Thông báo cute dạng Components V2: card màu hồng, có thể kèm avatar bên phải."""

    def __init__(self, text: str, avatar_url: str | None = None, colour: int = PINK):
        super().__init__()
        body = (
            Section(TextDisplay(text), accessory=Thumbnail(avatar_url))
            if avatar_url else TextDisplay(text)
        )
        self.add_item(Container(body, accent_colour=colour))


@utils.setup_cog
class Economy(utils.Cog):
    """Hệ thống tiền tệ ZenCash: daily, cash, give, top, history và lệnh admin.
    Mọi lệnh là hybrid: dùng được cả slash (/daily) lẫn prefix (<prefix>daily)."""

    # ---------- Người chơi ----------
    @commands.hybrid_command(name="daily", description="Điểm danh nhận ZenCash mỗi ngày")
    async def daily(self, ctx: commands.Context) -> None:
        user = ctx.author
        ok, reward, streak, nxt = await Wallet.claim_daily(user.id)
        if ok:
            msg = (
                f"{MONEY}| **{user.mention}**, Bạn đã nhận được {MONEY} **{reward:,} ZenCash!**\n"
                f"📅| Bạn đã điểm danh được **{streak} ngày!**\n"
                f"⏰| Lần điểm danh tiếp theo của bạn sẽ trong: **<t:{nxt}:R>**"
            )
        else:
            msg = (
                f"⏰| **{user.mention}**, Bạn đã điểm danh rồi!\n"
                f"📅| Chuỗi hiện tại: **{streak} ngày**\n"
                f"⏰| Lần điểm danh tiếp theo của bạn sẽ trong: **<t:{nxt}:R>**"
            )
        await ctx.send(msg)

    @commands.hybrid_command(
        name="cash", aliases=["bal", "balance"], description="Xem số ZenCash của bạn hoặc người khác"
    )
    @app_commands.describe(user="Người muốn xem (bỏ trống = bản thân)")
    async def cash(self, ctx: commands.Context, user: discord.User | None = None) -> None:
        target = user or ctx.author
        bal = await Wallet.balance(target.id)
        who = "bạn" if target.id == ctx.author.id else "hiện"
        await ctx.send(
            f"**{MONEY} | {target.mention}**, {who} có **{bal:,} {MONEY}** trong tài khoản của mình.",
            allowed_mentions=NO_PING,
        )

    @commands.hybrid_command(name="give", description="Chuyển ZenCash cho người khác")
    @app_commands.describe(user="Người nhận", amount="Số ZenCash muốn chuyển")
    @commands.guild_only()
    async def give(self, ctx: commands.Context, user: discord.User, amount: int) -> None:
        me = ctx.author
        if user.bot or user.id == me.id:
            await ctx.send(f"**{me.mention}**, Bạn phải tag người nhận khác bạn hoặc nhập user ID hợp lệ!")
            return
        if amount <= 0:
            await ctx.send(f"**{me.mention}**, Bạn phải nhập số {MONEY} hợp lệ để chuyển!")
            return
        if await Wallet.balance(me.id) < amount:
            await ctx.send(f"**{me.mention}**, Bạn không đủ {MONEY} để chuyển!")
            return

        embed = discord.Embed(
            colour=discord.Colour.orange(),
            description=(
                "Để xác nhận giao dịch này, hãy bấm ✅ **Xác nhận**.\n"
                "Để hủy giao dịch này, hãy bấm ❌ **Hủy**.\n\n"
                "⚠️ *Nghiêm cấm giao dịch ZenCash bằng tiền thật, crypto, nitro hoặc vật phẩm "
                "có giá trị ngoài đời. Bạn sẽ bị **cấm vĩnh viễn** nếu vi phạm.*\n\n"
                f"{me.mention} **sẽ gửi** {user.mention}:\n"
                f"```\n{amount:,} ZenCash\n```"
            ),
        )
        view = GiveConfirm(me, user, amount)
        view.message = await ctx.send(embed=embed, view=view)

    @give.error
    async def give_error(self, ctx: commands.Context, error: commands.CommandError) -> None:
        """Gõ sai kiểu prefix (thiếu/sai người nhận hoặc số tiền) thì báo đúng thông báo."""
        err = getattr(error, "original", error)
        me = ctx.author
        if isinstance(err, (commands.UserNotFound, commands.MemberNotFound)) or (
            isinstance(err, commands.MissingRequiredArgument) and err.param.name == "user"
        ):
            await ctx.send(f"**{me.mention}**, Bạn phải tag người nhận khác bạn hoặc nhập user ID hợp lệ!")
        elif isinstance(err, (commands.BadArgument, commands.MissingRequiredArgument)):
            await ctx.send(f"**{me.mention}**, Bạn phải nhập số {MONEY} hợp lệ để chuyển!")
        elif isinstance(err, commands.NoPrivateMessage):
            await ctx.send("Lệnh này chỉ dùng trong server nha.")
        else:
            logging.getLogger(__name__).error("Lỗi lệnh give", exc_info=error)
            await ctx.send(f"**{me.mention}**, Có lỗi khi chuyển tiền, thử lại sau nha.")

    @commands.hybrid_command(
        name="history", aliases=["lichsu", "his"], description="Xem lịch sử tiền vào/ra và lý do"
    )
    @app_commands.describe(user="Người muốn xem (chỉ chủ bot xem được người khác)")
    @commands.guild_only()
    async def history(self, ctx: commands.Context, user: discord.User | None = None) -> None:
        target = user or ctx.author
        if target.id != ctx.author.id and not await self.bot.is_owner(ctx.author):
            await ctx.send("Bạn chỉ xem được lịch sử của chính mình!", ephemeral=True)
            return
        view = HistoryView(ctx.author.id, target, ctx.guild)
        await view.render()
        view.message = await ctx.send(view=view, allowed_mentions=NO_PING)

    @commands.hybrid_command(name="top", description="Bảng xếp hạng người giàu nhất")
    async def top(self, ctx: commands.Context) -> None:
        rows = await Wallet.top(10)
        if not rows:
            await ctx.send(view=Notice("chưa có ai có tiền cả~ 🌸"))
            return
        try:
            async with ctx.typing():  # slash command: tự defer vì tải avatar có thể >3s
                file = await render_top_image(self.bot, rows, ctx.guild, tz=VN)
        except Exception:
            logging.getLogger(__name__).exception("Không vẽ được ảnh top, dùng bảng chữ dự phòng")
            medals = ["🥇", "🥈", "🥉"]
            lines = [
                f"{medals[i] if i < 3 else f'`#{i + 1}`'} <@{uid}> — **{cash:,}** {MONEY}"
                for i, (uid, cash) in enumerate(rows)
            ]
            await ctx.send(
                view=Notice(f"# {MONEY} Top ZenCash\n" + "\n".join(lines)),
                allowed_mentions=NO_PING,
            )
            return

        me = ctx.author.id
        pos = next((i for i, (uid, _) in enumerate(rows, 1) if uid == me), None)
        if pos:
            footer = f"🎀 bạn đang đứng hạng **#{pos}**, giỏi quá trời~"
        else:
            footer = f"🌸 bạn đang có **{await Wallet.balance(me):,}** {MONEY}, cố lên nha~"

        view = LayoutView()
        view.add_item(Container(
            TextDisplay(f"# {MONEY} top 10 zencash~"),
            MediaGallery(discord.MediaGalleryItem(f"attachment://{file.filename}")),
            Separator(visible=True),
            TextDisplay(f"{footer}\n-# yêu cầu bởi {ctx.author.display_name}"),
            accent_colour=PINK,
        ))
        await ctx.send(view=view, file=file, allowed_mentions=NO_PING)

    # ---------- Admin ----------
    @commands.hybrid_group(
        name="eco", description="Lệnh admin quản lý tiền tệ", invoke_without_command=True
    )
    @commands.guild_only()
    async def eco(self, ctx: commands.Context) -> None:
        if not (await self.bot.is_owner(ctx.author) or ctx.author.id in load_admins()):
            raise commands.CheckFailure()
        await ctx.send(view=Notice(
            "### 🎀 lệnh admin nè~\n"
            "`eco add | remove | set | resetdaily`\n"
            "`eco addadmin | removeadmin | admins` *(chỉ owner)*"
        ))

    @eco.command(name="add", description="Cộng tiền cho người dùng")
    @app_commands.describe(user="Người nhận", amount="Số tiền cộng")
    async def eco_add(self, ctx: commands.Context, user: discord.User, amount: int) -> None:
        # Ai cũng gõ được: tag bot -> chỉ cảm ơn, KHÔNG cộng/trừ tiền của ai.
        if user.id == self.bot.user.id:
            if amount <= 0:
                await ctx.send("Số tiền phải lớn hơn 0.")
                return
            await ctx.send(
                view=Notice(
                    f"### 🎀 cảm ơn bạn đã donate nha~\n"
                    f"{ctx.author.mention} tặng **{amount:,}** {MONEY} cho mình, "
                    f"mình xin nhận tấm lòng thôi nè 🌸",
                    user.display_avatar.url,
                ),
                allowed_mentions=NO_PING,
            )
            return
        # Không phải admin mà tag người khác: im re, không cộng tiền.
        if not (await self.bot.is_owner(ctx.author) or ctx.author.id in load_admins()):
            if ctx.interaction:  # slash bắt buộc phải phản hồi -> defer rồi xóa cho khỏi hiện gì
                await ctx.defer(ephemeral=True)
                await ctx.interaction.delete_original_response()
            return
        if amount <= 0:
            await ctx.send("Số tiền phải lớn hơn 0.")
            return
        new = await Wallet.give(user.id, amount, f"Admin {ctx.author.mention} cộng tiền")
        await ctx.send(
            f"✅ Đã cộng **{amount:,}** {MONEY} cho {user.mention}. Số dư mới: **{new:,}** {MONEY}",
            allowed_mentions=NO_PING,
        )

    @eco.command(name="remove", description="Trừ tiền của người dùng (không xuống dưới 0)")
    @app_commands.describe(user="Người bị trừ", amount="Số tiền trừ")
    @eco_admin()
    async def eco_remove(self, ctx: commands.Context, user: discord.User, amount: int) -> None:
        if amount <= 0:
            await ctx.send("Số tiền phải lớn hơn 0.")
            return
        bal = await Wallet.balance(user.id)
        taken = min(amount, bal)
        if taken:
            await Wallet.take(user.id, taken, f"Admin {ctx.author.mention} trừ tiền")
        await ctx.send(
            f"✅ Đã trừ **{taken:,}** {MONEY} của {user.mention}. Số dư mới: **{bal - taken:,}** {MONEY}",
            allowed_mentions=NO_PING,
        )

    @eco.command(name="set", description="Đặt số dư của người dùng")
    @app_commands.describe(user="Người được đặt", amount="Số dư mới")
    @eco_admin()
    async def eco_set(self, ctx: commands.Context, user: discord.User, amount: int) -> None:
        if amount < 0:
            await ctx.send("Số dư không được âm.")
            return
        await Wallet.set(user.id, amount, f"Admin {ctx.author.mention} đặt số dư")
        await ctx.send(
            f"✅ Đã đặt số dư của {user.mention} thành **{amount:,}** {MONEY}",
            allowed_mentions=NO_PING,
        )

    @eco.command(name="resetdaily", description="Cho người dùng điểm danh lại ngay (giữ streak)")
    @eco_admin()
    @app_commands.describe(user="Người được reset")
    async def eco_resetdaily(self, ctx: commands.Context, user: discord.User) -> None:
        await Wallet.reset_daily(user.id)
        await ctx.send(f"✅ Đã reset daily của {user.mention}.", allowed_mentions=NO_PING)

    # ---------- Quản lý admin (chỉ owner) ----------
    @eco.command(name="addadmin", description="Thêm admin được dùng lệnh eco (chỉ owner)")
    @app_commands.describe(user="Người được thêm làm admin")
    @commands.is_owner()
    async def eco_addadmin(self, ctx: commands.Context, user: discord.User) -> None:
        if user.bot:
            await ctx.send(view=Notice("bot thì không làm admin được đâu nha~ 🤖"))
            return
        ids = load_admins()
        if user.id in ids or await self.bot.is_owner(user):
            await ctx.send(
                view=Notice(f"{user.mention} đã là admin rồi nè~ 🌸", user.display_avatar.url),
                allowed_mentions=NO_PING,
            )
            return
        ids.add(user.id)
        save_admins(ids)
        await ctx.send(
            view=Notice(
                f"### 🎀 thêm admin thành công!\n{user.mention} giờ là admin rồi nha~\n"
                f"-# hiện có {len(ids)} admin • thêm bởi {ctx.author.display_name}",
                user.display_avatar.url,
            ),
            allowed_mentions=NO_PING,
        )

    @eco.command(name="removeadmin", description="Gỡ quyền admin eco (chỉ owner)")
    @app_commands.describe(user="Người bị gỡ quyền")
    @commands.is_owner()
    async def eco_removeadmin(self, ctx: commands.Context, user: discord.User) -> None:
        ids = load_admins()
        if user.id not in ids:
            await ctx.send(
                view=Notice(f"{user.mention} đâu có trong danh sách admin~ 🌸"),
                allowed_mentions=NO_PING,
            )
            return
        ids.discard(user.id)
        save_admins(ids)
        await ctx.send(
            view=Notice(
                f"### 💔 đã gỡ admin\n{user.mention} không còn là admin nữa nha~",
                user.display_avatar.url,
            ),
            allowed_mentions=NO_PING,
        )

    @eco.command(name="admins", description="Xem danh sách admin eco (chỉ owner)")
    @commands.is_owner()
    async def eco_admins(self, ctx: commands.Context) -> None:
        ids = sorted(load_admins())
        body = "\n".join(f"🎀 <@{uid}>" for uid in ids) if ids else "chưa có admin nào cả~"
        await ctx.send(
            view=Notice(f"### 🌸 danh sách admin\n{body}\n-# owner luôn có toàn quyền"),
            allowed_mentions=NO_PING,
        )
