"""Khung chung cho giao diện Discord Components V2."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Awaitable, Callable, Optional

import discord

from . import config
from .database import GameError

log = logging.getLogger("bakhi.ui")
TEXT_BUDGET = 3800            # Discord: tổng ký tự của mọi TextDisplay trong 1 tin nhắn ≤ 4000
ACCENT = discord.Colour.from_rgb(240, 180, 60)
VIEWS: dict[str, Callable] = {}


def register(name: str):
    def deco(cls):
        VIEWS[name] = cls
        return cls
    return deco


def make(name: str, bot, owner, **kw):
    return VIEWS[name](bot, owner, **kw)


async def economy_balance(uid: int) -> int:
    from . import economy
    return await economy.balance(uid)


def money(n: int) -> str:
    return f"{n:,} {config.MONEY}"


def bar(cur: float, mx: float, n: int = 10, fill: str = "🟩", empty: str = "⬛") -> str:
    ratio = 0 if mx <= 0 else max(0.0, min(1.0, cur / mx))
    k = int(round(ratio * n))
    return fill * k + empty * (n - k)


def vn_time(ts: int, fmt: str = "%d/%m %H:%M") -> str:
    return datetime.fromtimestamp(ts, config.VN).strftime(fmt)


def paginate(seq: list, page: int, size: int):
    pages = max(1, -(-len(seq) // size))
    page = max(0, min(page, pages - 1))
    return seq[page * size:(page + 1) * size], page, pages


class GameView(discord.ui.LayoutView):
    """View gốc: chỉ chủ nhân được bấm, tự khóa khi xử lý, tự vô hiệu khi hết hạn."""
    accent = ACCENT

    def __init__(self, bot, owner, *, timeout: float = 180, notice: str = ""):
        super().__init__(timeout=timeout)
        self.bot = bot
        self.owner = owner
        self.message: Optional[discord.Message] = None
        self.busy = False
        self.expired = False
        self.notice = notice
        self._chars = 0

    # ----- vòng đời
    async def load(self) -> None:
        self.build()

    def build(self) -> None:          # ghi đè ở lớp con
        raise NotImplementedError

    @property
    def off(self) -> bool:
        return self.busy or self.expired

    # ----- dựng giao diện
    def begin(self) -> discord.ui.Container:
        self.clear_items()
        self._chars = 0
        return discord.ui.Container(accent_colour=self.accent)

    def text(self, c: discord.ui.Container, s: str, limit: int = 1900) -> None:
        s = (s or "\u200b")[:limit]
        room = TEXT_BUDGET - self._chars
        if room < 20:
            return
        s = s[:room]
        self._chars += len(s)
        c.add_item(discord.ui.TextDisplay(s))

    def sep(self, c: discord.ui.Container) -> None:
        c.add_item(discord.ui.Separator())

    def finish(self, c: discord.ui.Container) -> None:
        self.add_item(c)

    def button(self, label: Optional[str], cb: Callable, *, style=discord.ButtonStyle.secondary, emoji=None,
               disabled: bool = False) -> discord.ui.Button:
        b = discord.ui.Button(label=label, style=style, emoji=emoji, disabled=disabled or self.off)
        b.callback = cb
        return b

    def select(self, placeholder: str, options: list, cb: Callable, disabled: bool = False) -> discord.ui.Select:
        s = discord.ui.Select(placeholder=placeholder, options=options[:25], disabled=disabled or self.off)

        async def _cb(interaction: discord.Interaction, _s=s):
            await cb(interaction, _s.values[0])
        s.callback = _cb
        return s

    def notice_block(self, c: discord.ui.Container) -> None:
        if self.notice:
            self.text(c, self.notice, 900)
            self.sep(c)

    # ----- kiểm tra quyền sở hữu & lỗi
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner.id:
            await interaction.response.send_message("🚫 Đây không phải giao diện của bạn. Hãy dùng `/luyenbakhi khi` để mở bảng riêng.",
                                                    ephemeral=True)
            return False
        return True

    async def on_timeout(self) -> None:
        self.expired = True
        try:
            self.build()
            if self.message:
                await self.message.edit(view=self)
        except Exception:
            pass

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        if isinstance(error, GameError):
            msg = f"⚠️ {error}"
        else:
            log.exception("Lỗi giao diện", exc_info=error)
            msg = "❌ Có lỗi xảy ra, vui lòng thử lại sau."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    # ----- hành động có trạng thái loading
    async def act(self, interaction: discord.Interaction, work: Callable[[], Awaitable[Optional[str]]]) -> None:
        self.busy = True
        self.notice = "⏳ Đang xử lý…"
        self.build()
        await interaction.response.edit_message(view=self)
        try:
            self.notice = (await work()) or ""
        except GameError as e:
            self.notice = f"⚠️ {e}"
        except Exception:
            log.exception("Lỗi khi xử lý thao tác")
            self.notice = "❌ Có lỗi xảy ra, thử lại sau."
        finally:
            self.busy = False
        try:
            await self.load()
        except GameError as e:
            self.notice = f"⚠️ {e}"
            self.build()
        await interaction.edit_original_response(view=self)

    async def go(self, interaction: discord.Interaction, view: "GameView") -> None:
        await view.load()
        self.stop()
        await interaction.response.edit_message(view=view)
        view.message = interaction.message

    async def goto(self, interaction: discord.Interaction, name: str, **kw) -> None:
        await self.go(interaction, make(name, self.bot, self.owner, **kw))


async def open_view(interaction: discord.Interaction, view: GameView, ephemeral: bool = False) -> None:
    await view.load()
    await interaction.response.send_message(view=view, ephemeral=ephemeral)
    view.message = await interaction.original_response()


class QtyModal(discord.ui.Modal):
    def __init__(self, title: str, label: str, callback: Callable, maximum: int = 99):
        super().__init__(title=title[:45], timeout=120)
        self.cb, self.maximum = callback, maximum
        self.qty = discord.ui.TextInput(label=label[:45], placeholder=f"1 - {maximum}", default="1", max_length=3, required=True)
        self.add_item(self.qty)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            n = int(str(self.qty.value).strip())
        except ValueError:
            return await interaction.response.send_message("⚠️ Số lượng không hợp lệ.", ephemeral=True)
        if not 1 <= n <= self.maximum:
            return await interaction.response.send_message(f"⚠️ Số lượng phải từ 1 đến {self.maximum}.", ephemeral=True)
        await self.cb(interaction, n)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        msg = f"⚠️ {error}" if isinstance(error, GameError) else "❌ Có lỗi xảy ra."
        if not isinstance(error, GameError):
            log.exception("Lỗi modal", exc_info=error)
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
