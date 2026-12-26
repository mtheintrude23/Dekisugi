"""Khung giao diện nút bấm: MỘT tin nhắn, bấm nút là đổi trang tại chỗ.

Mỗi trang là một hàm async ``page_xxx(app, **state) -> Page`` (xem views/pages_*.py).
Trang dựng các nút/menu bằng ``app.btn`` / ``app.select`` / ``app.user_select``;
mọi callback đều được kiểm tra chủ sở hữu và bắt lỗi ở đây.
"""
import logging
from dataclasses import dataclass, field
from pathlib import Path

import discord
from discord import ui

log = logging.getLogger(__name__)

MAX_TEXT = 3800  # giới hạn 4000 ký tự chữ cho cả tin nhắn Components V2
DEFAULT_ACCENT = 0xD9A441


@dataclass
class Page:
    text: str
    rows: list = field(default_factory=list)      # danh sách ui.ActionRow
    image: object = None                           # đường dẫn ảnh/GIF (Path|str) hoặc None
    accent: int = None
    parent: tuple = None                           # (tên_trang, {state}) cho nút Quay lại


class KingdomApp(ui.LayoutView):
    def __init__(self, bot, game, owner_id, *, timeout=600):
        super().__init__(timeout=timeout)
        self.bot, self.game = bot, game
        self.owner_id = int(owner_id)
        self.page, self.state = "home", {}
        self.banner = None
        self.message = None
        self.last_interaction = None
        self.pending = None            # dùng cho trang xác nhận
        self.session = {}              # dữ liệu nhiều bước (vd. đăng bán)
        self._file = None

    # ------------------------------------------------------------------ widgets
    def _guard(self, handler):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.owner_id:
                await interaction.response.send_message(
                    "Đây không phải bảng điều khiển của bạn. Hãy bấm nút **Mở đế chế** hoặc dùng lệnh mở menu để có bảng riêng.",
                    ephemeral=True)
                return
            self.last_interaction = interaction
            try:
                await handler(interaction)
            except Exception:
                log.exception("Kingdom UI handler failed (page=%s)", self.page)
                try:
                    await self.go(interaction, self.page, banner="❌ Có lỗi khi thực hiện thao tác. Dữ liệu game vẫn an toàn, hãy thử lại.", **self.state)
                except Exception:
                    log.exception("Kingdom UI could not even render the error banner")
        return callback

    def btn(self, label, handler, *, emoji=None, style=discord.ButtonStyle.secondary, disabled=False):
        b = ui.Button(label=str(label)[:80], emoji=emoji, style=style, disabled=disabled)
        b.callback = self._guard(handler)
        return b

    def select(self, placeholder, options, on_pick, *, disabled=False):
        """options: [(value, label, description|None, emoji|None, selected)]; tối đa 25."""
        opts = [discord.SelectOption(label=str(l)[:100], value=str(v)[:100], description=(str(d)[:100] if d else None),
                                     emoji=e, default=bool(s)) for v, l, d, e, s in options[:25]]
        sel = ui.Select(placeholder=placeholder[:150], options=opts, min_values=1, max_values=1, disabled=disabled)

        async def handler(interaction):
            await on_pick(interaction, sel.values[0])
        sel.callback = self._guard(handler)
        return sel

    def user_select(self, placeholder, on_pick):
        sel = ui.UserSelect(placeholder=placeholder[:150], min_values=1, max_values=1)

        async def handler(interaction):
            await on_pick(interaction, sel.values[0])
        sel.callback = self._guard(handler)
        return sel

    @staticmethod
    def row(*items):
        return ui.ActionRow(*items)

    # ------------------------------------------------------------- handler kits
    def nav(self, page, **state):
        async def handler(interaction):
            await self.go(interaction, page, **state)
        return handler

    def act(self, fn, page=None, **state):
        """Chạy fn() -> (ok, msg) rồi vẽ lại trang với banner kết quả."""
        async def handler(interaction):
            await self._defer(interaction)
            ok, msg = await fn()
            target = page or self.page
            await self.go(interaction, target, banner=("✅ " if ok else "❌ ") + str(msg), **(state if page else self.state))
        return handler

    def confirm(self, text, fn, back_page, **back_state):
        """Chuyển sang trang xác nhận; fn() -> (ok, msg)."""
        async def handler(interaction):
            self.pending = (text, fn, back_page, back_state)
            await self.go(interaction, "confirm")
        return handler

    # ----------------------------------------------------------------- render
    async def _defer(self, interaction):
        if not interaction.response.is_done():
            await interaction.response.defer()

    async def go(self, interaction, page, banner=None, **state):
        await self._defer(interaction)
        self.page, self.state, self.banner = page, state, banner
        files = await self.build()
        await interaction.edit_original_response(view=self, attachments=files)

    async def build(self):
        """Dựng lại toàn bộ layout cho trang hiện tại; trả về danh sách discord.File."""
        from . import pages
        self.clear_items()
        func = pages.get_page(self.page)
        pg = await func(self, **self.state)
        text = pg.text
        if self.banner:
            quoted = "\n".join("> " + ln for ln in str(self.banner).splitlines() if ln.strip())
            text = f"{quoted}\n\n{text}"
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT - 1] + "…"
        container = ui.Container(ui.TextDisplay(text), accent_colour=discord.Colour(pg.accent or DEFAULT_ACCENT))
        files = []
        if pg.image:
            path = Path(pg.image)
            files.append(discord.File(path, filename=path.name))
            container.add_item(ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{path.name}")))
        self.add_item(container)
        for r in pg.rows:
            self.add_item(r)
        self.add_item(self._footer(pg))
        return files

    def _footer(self, pg):
        items = []
        if self.page != "home":
            items.append(self.btn("Trang chủ", self.nav("home"), emoji="🏠"))
            if pg.parent:
                items.append(self.btn("Quay lại", self.nav(pg.parent[0], **pg.parent[1]), emoji="↩️"))
        items.append(self.btn("Làm mới", self.nav(self.page, **self.state), emoji="🔄"))
        return ui.ActionRow(*items)

    async def start(self, *, ctx=None, interaction=None, ephemeral=False):
        """Gửi tin nhắn đầu tiên (từ lệnh mở menu hoặc từ nút Mở đế chế)."""
        files = await self.build()
        kwargs = {"view": self}
        if files:
            kwargs["files"] = files
        if interaction is not None:
            self.last_interaction = interaction
            self.message = await interaction.followup.send(ephemeral=ephemeral, wait=True, **kwargs)
        else:
            if ephemeral:
                kwargs["ephemeral"] = True
            self.message = await ctx.send(**kwargs)
        return self.message

    async def on_timeout(self):
        for item in self.walk_children():
            if isinstance(item, (ui.Button, ui.Select, ui.UserSelect)):
                item.disabled = True
        try:
            if self.last_interaction is not None:
                await self.last_interaction.edit_original_response(view=self)
            elif self.message is not None:
                await self.message.edit(view=self)
        except discord.HTTPException:
            pass
        except Exception:
            log.debug("could not disable expired Kingdom view", exc_info=True)


class LauncherView(ui.LayoutView):
    """Bảng khởi chạy bền vững: người chơi chỉ cần bấm nút để có bảng điều khiển riêng (ẩn)."""
    def __init__(self, bot, game):
        super().__init__(timeout=None)
        self.bot, self.game = bot, game
        self.add_item(ui.Container(ui.TextDisplay(
            "## 🏰 Kingdom Empire\nXây thành, luyện quân, giao thương và chinh phục — **mọi thao tác chỉ bằng nút bấm**.\n"
            "Bấm nút bên dưới để mở bảng điều khiển riêng của bạn (chỉ mình bạn nhìn thấy)."),
            accent_colour=discord.Colour(DEFAULT_ACCENT)))
        b = ui.Button(label="Mở đế chế của tôi", emoji="🏰", style=discord.ButtonStyle.success, custom_id="kingdom:launcher:open")
        b.callback = self._open
        self.add_item(ui.ActionRow(b))

    async def _open(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        app = KingdomApp(self.bot, self.game, interaction.user.id)
        try:
            await app.start(interaction=interaction, ephemeral=True)
        except Exception:
            log.exception("Kingdom launcher failed")
            await interaction.followup.send("Không mở được bảng điều khiển lúc này, hãy thử lại.", ephemeral=True)
