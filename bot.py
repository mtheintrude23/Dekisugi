from discord import app_commands
from discord.ext import commands
from typing import Optional, Union

import discord
import asyncpg
import logging
import aiohttp
import utils
import os
import config
import time
import collections
import asyncio
import aiosqlite

# ID duy nhất được miễn trị tuyệt đối
ADMIN_ID = 1219514896778133594
DB_PATH = os.getenv("ECONOMY_DB", "economy.db")

# Cấu hình chống spam: >= SPAM_LIMIT lệnh trong SPAM_WINDOW giây là bị ban-bot
SPAM_LIMIT = 5
SPAM_WINDOW = 5.0


# ================= HELP (menu theo danh mục, Components V2) =================
HELP_TIMEOUT = 180
HELP_ACCENT = discord.Colour.blurple()
HELP_HIDDEN_COGS = {"Jishaku"}   # cog không hiện trong help
HELP_NO_COG = "Chung"            # nhóm cho lệnh không thuộc cog nào
HELP_HOME = "home"
HELP_OTHER = "Tiện ích"          # cog chưa khai báo bên dưới sẽ vào đây

# (tên danh mục, emoji, các cog thuộc danh mục)
HELP_CATEGORIES = (
    ("Kinh tế", "💰", ("Economy", "BankCog", "TradingCog")),
    ("Trò chơi", "🎲", ("BauCua", "BlackjackCog", "Masoi", "RaceCog", "SoxoCog", "TaiXiu", "UnoCog", "TuDien")),
    ("Luyện Bá Khí", "⚔️", ("Luyện Bá Khí", "Thế Giới Luyện Bá Khí")),
    ("Quản trị", "🛡️", ("AutoMod", "Moderation", "RoleManager", "UnbanCog")),
    (HELP_OTHER, "🧰", ()),
)


def _short(text: Optional[str], limit: int = 90) -> str:
    text = (text or "Không có mô tả").strip().split("\n")[0]
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _usage(prefix: str, cmd: commands.Command) -> str:
    sig = f" {cmd.signature}" if cmd.signature else ""
    return f"{prefix}{cmd.qualified_name}{sig}"


async def _help_visible(ctx: commands.Context, cmd: commands.Command) -> bool:
    parent = cmd
    while parent is not None:
        if parent.hidden or not parent.enabled:
            return False
        parent = parent.parent
    try:
        return await cmd.can_run(ctx)
    except Exception:
        return False


async def _collect_help_categories(ctx: commands.Context) -> dict:
    """Trả về {danh mục: (emoji, [tên lệnh])}, bỏ danh mục rỗng."""
    cog_to_category = {cog: name for name, _, cogs in HELP_CATEGORIES for cog in cogs}
    found = {name: (emoji, []) for name, emoji, _ in HELP_CATEGORIES}
    for cmd in sorted(ctx.bot.walk_commands(), key=lambda c: c.qualified_name):
        cog = cmd.cog_name or HELP_NO_COG
        if cog in HELP_HIDDEN_COGS or not await _help_visible(ctx, cmd):
            continue
        found[cog_to_category.get(cog, HELP_OTHER)][1].append(cmd.qualified_name)
    return {name: value for name, value in found.items() if value[1]}


class HelpView(discord.ui.LayoutView):
    def __init__(self, ctx: commands.Context, categories: dict):
        super().__init__(timeout=HELP_TIMEOUT)
        self.ctx = ctx
        self.categories = categories
        self.current = HELP_HOME
        self.message: Optional[discord.Message] = None
        self._disabled = False
        self._build()

    def _build(self) -> None:
        self.clear_items()
        prefix = self.ctx.clean_prefix

        if self.current == HELP_HOME:
            title = "## 🏠 Trợ giúp"
            body = "\n".join(
                f"{emoji} **{name}** · {len(cmds)} lệnh"
                for name, (emoji, cmds) in self.categories.items()
            ) or "Không có lệnh nào khả dụng."
        else:
            emoji, cmds = self.categories[self.current]
            title = f"## {emoji} {self.current}"
            body = "  ".join(f"`{n}`" for n in cmds)[:3500]

        c = discord.ui.Container(accent_colour=HELP_ACCENT)
        c.add_item(discord.ui.TextDisplay(title))
        c.add_item(discord.ui.TextDisplay(body))
        c.add_item(discord.ui.Separator())
        c.add_item(discord.ui.TextDisplay(f"-# Xem cách dùng: {prefix}help <tên lệnh>"))

        if self.categories:
            options = [discord.SelectOption(label="Trang chủ", value=HELP_HOME, emoji="🏠")]
            options += [
                discord.SelectOption(label=name, value=name, emoji=emoji, default=name == self.current)
                for name, (emoji, _) in self.categories.items()
            ]
            select = discord.ui.Select(placeholder="Chọn danh mục...", options=options, disabled=self._disabled)

            async def on_select(interaction: discord.Interaction):
                self.current = select.values[0]
                self._build()
                await interaction.response.edit_message(view=self)

            select.callback = on_select
            c.add_item(discord.ui.ActionRow(select))

        self.add_item(c)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message("Đây không phải bảng help của bạn.", ephemeral=True)
            return False
        return True

    async def on_timeout(self) -> None:
        self._disabled = True
        self._build()
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


def _help_detail_view(ctx: commands.Context, cmd: commands.Command, subs: list) -> discord.ui.LayoutView:
    prefix = ctx.clean_prefix
    view = discord.ui.LayoutView(timeout=None)
    c = discord.ui.Container(accent_colour=HELP_ACCENT)
    c.add_item(discord.ui.TextDisplay(f"## 📖 {prefix}{cmd.qualified_name}"))
    c.add_item(discord.ui.Separator())
    body = f"{cmd.help or cmd.description or 'Không có mô tả.'}\n\n**Cách dùng**\n`{_usage(prefix, cmd)}`"
    if cmd.aliases:
        body += "\n\n**Tên gọi khác**\n" + ", ".join(f"`{a}`" for a in cmd.aliases)
    body += f"\n\n**Nhóm**: {cmd.cog_name or HELP_NO_COG}"
    c.add_item(discord.ui.TextDisplay(body[:3000]))
    if subs:
        c.add_item(discord.ui.Separator())
        lines = "\n".join(f"`{_usage(prefix, s)}`\n-# {_short(s.short_doc or s.description)}" for s in subs[:15])
        c.add_item(discord.ui.TextDisplay(f"**Lệnh con**\n{lines}"[:1500]))
    view.add_item(c)
    return view


@commands.hybrid_command(name="help", aliases=["h", "commands"], description="Xem danh sách lệnh của bot")
async def help_cmd(ctx: commands.Context, *, command: Optional[str] = None):
    """Xem danh sách lệnh, hoặc chi tiết một lệnh: help <tên lệnh>"""
    if command:
        name = command.lower().removeprefix(ctx.clean_prefix.lower()).strip()
        cmd = ctx.bot.get_command(name)
        if cmd is None or not await _help_visible(ctx, cmd):
            return await ctx.send(f"Không tìm thấy lệnh `{discord.utils.escape_markdown(command)}`.")
        subs = []
        if isinstance(cmd, commands.Group):
            subs = [s for s in cmd.walk_commands() if await _help_visible(ctx, s)]
        return await ctx.send(view=_help_detail_view(ctx, cmd, subs))

    view = HelpView(ctx, await _collect_help_categories(ctx))
    view.message = await ctx.send(view=view)


@help_cmd.autocomplete("command")
async def help_cmd_autocomplete(interaction: discord.Interaction, current: str):
    current = current.lower()
    names = sorted(c.qualified_name for c in interaction.client.walk_commands() if not c.hidden)
    return [app_commands.Choice(name=n, value=n) for n in names if current in n.lower()][:25]

# =====================================================================


class SpamGuardTree(app_commands.CommandTree):
    """Chặn slash command của người bị ban / đang spam (điểm chặn DUY NHẤT cho slash)."""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await self.client._gate_interaction(interaction)

class CustomBot(commands.AutoShardedBot):
    def __init__(
        self,
        command_prefix: str,
        intents: discord.Intents,
        allowed_mentions: discord.AllowedMentions,
        case_insensitive: bool=False,
        strip_after_prefix: bool=False, *, 
        pool: Optional[asyncpg.Pool]=None
    ):
        super().__init__(
            command_prefix=command_prefix,
            intents=intents,
            allowed_mentions=allowed_mentions,
            case_insensitive=case_insensitive,
            strip_after_prefix=strip_after_prefix,
            owner_ids=config.OWNER_IDS,
            tree_cls=SpamGuardTree,
            help_command=None  # tắt help mặc định, dùng help_cmd bên dưới
        )

        self.pool: Optional[asyncpg.Pool] = pool

        # --- HỆ THỐNG CHỐNG SPAM VÀ BAN-BOT ---
        self.command_timestamps = collections.defaultdict(collections.deque)
        self.banned_users = {}
        self.ban_history = collections.defaultdict(int)

    # ================= LOGIC CHỐNG SPAM & DATABASE =================
    def _is_exempt(self, user_id: int) -> bool:
        """Chỉ miễn trị cho Admin ID này."""
        return user_id == ADMIN_ID

    def _is_spamming(self, user_id: int) -> bool:
        """Ghi nhận 1 lệnh và trả về True nếu vượt ngưỡng spam. Chỉ gọi 1 lần / lệnh."""
        if self._is_exempt(user_id):
            return False

        now = time.time()
        dq = self.command_timestamps[user_id]
        while dq and now - dq[0] >= SPAM_WINDOW:
            dq.popleft()
        dq.append(now)
        return len(dq) >= SPAM_LIMIT

    def _is_bot_banned(self, user_id: int) -> bool:
        if self._is_exempt(user_id):
            return False

        unban_time = self.banned_users.get(user_id)
        if unban_time is None:
            return False
        if time.time() < unban_time:
            return True

        # Hết hạn ban trong RAM, xoá và cập nhật DB
        self.banned_users.pop(user_id, None)
        self.loop.create_task(self._remove_ban_from_db(user_id))
        return False

    async def _ban_user_from_bot(
        self,
        user_id: int,
        channel: Optional[discord.abc.Messageable],
        interaction: Optional[discord.Interaction] = None,
    ) -> None:
        if self._is_exempt(user_id):
            return
        # Đang bị ban rồi (vd: spam dồn dập nhiều lệnh cùng lúc) thì không ban chồng / không tăng cấp
        if self._is_bot_banned(user_id):
            return

        now = time.time()
        self.ban_history[user_id] += 1
        ban_count = self.ban_history[user_id]

        if ban_count == 1:
            ban_duration = 10 * 60
            ban_str = "10 phút"
        elif ban_count == 2:
            ban_duration = 2 * 60 * 60
            ban_str = "2 giờ"
        else:
            ban_duration = 24 * 60 * 60
            ban_str = "1 ngày"

        unban_time = int(now + ban_duration)
        # Set vào RAM TRƯỚC mọi thao tác await => các lệnh đến sau bị chặn ngay
        self.banned_users[user_id] = unban_time
        self.command_timestamps[user_id].clear()

        text = f"⚠️ <@{user_id}>, bạn đã bị ban-bot trong **{ban_str}** do spam lệnh. Vui lòng kiên nhẫn chờ đợi."

        # Gửi thông báo trước (không để lỗi DB làm mất thông báo / mất ban)
        try:
            if interaction is not None and not interaction.response.is_done():
                await interaction.response.send_message(text, ephemeral=True)
            elif channel is not None:
                await channel.send(text, delete_after=10)
        except discord.HTTPException:
            pass

        # Lưu vào Database
        try:
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "CREATE TABLE IF NOT EXISTS bot_bans ("
                    "user_id INTEGER PRIMARY KEY,"
                    "unban_time INTEGER NOT NULL,"
                    "ban_count INTEGER NOT NULL DEFAULT 1)"
                )
                await db.execute(
                    "INSERT INTO bot_bans (user_id, unban_time, ban_count) VALUES (?, ?, ?) "
                    "ON CONFLICT(user_id) DO UPDATE SET unban_time = ?, ban_count = ?",
                    (user_id, unban_time, ban_count, unban_time, ban_count)
                )
                await db.commit()
        except Exception:
            logging.exception("Không lưu được ban-bot vào DB")

    async def _remove_ban_from_db(self, user_id: int):
        """Xoá lệnh ban khỏi DB khi hết hạn."""
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("DELETE FROM bot_bans WHERE user_id = ?", (user_id,))
            await db.commit()

    async def _load_bans_from_db(self):
        """Nạp danh sách ban từ DB khi bot khởi động."""
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "CREATE TABLE IF NOT EXISTS bot_bans ("
                "user_id INTEGER PRIMARY KEY,"
                "unban_time INTEGER NOT NULL,"
                "ban_count INTEGER NOT NULL DEFAULT 1)"
            )
            async with db.execute("SELECT user_id, unban_time, ban_count FROM bot_bans") as cur:
                rows = await cur.fetchall()
                now = time.time()
                expired = []

                for user_id, unban_time, ban_count in rows:
                    if unban_time > now:
                        self.banned_users[user_id] = unban_time
                        self.ban_history[user_id] = ban_count
                    else:
                        expired.append(user_id)

                # Dọn dẹp các ban đã hết hạn trong DB
                if expired:
                    await db.executemany("DELETE FROM bot_bans WHERE user_id = ?", [(uid,) for uid in expired])
                    await db.commit()

    async def _unban_user(self, user_id: int) -> bool:
        """Hàm hỗ trợ cho lệnh /unban để gỡ ban thủ công."""
        removed = False
        if user_id in self.banned_users:
            del self.banned_users[user_id]
            removed = True
        if user_id in self.ban_history:
            del self.ban_history[user_id]
            removed = True
        self.command_timestamps.pop(user_id, None)

        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute("DELETE FROM bot_bans WHERE user_id = ?", (user_id,))
            await db.commit()
            if cur.rowcount > 0:
                removed = True

        return removed

    async def _gate_interaction(self, interaction: discord.Interaction) -> bool:
        """Cổng chặn cho SLASH command (được gọi từ SpamGuardTree.interaction_check)."""
        user_id = interaction.user.id
        if self._is_exempt(user_id):
            return True

        if self._is_bot_banned(user_id):
            try:
                remain = int(self.banned_users[user_id] - time.time())
                await interaction.response.send_message(
                    f"⛔ Bạn đang bị ban-bot, còn khoảng **{max(remain, 1) // 60 + 1} phút**.",
                    ephemeral=True
                )
            except (discord.HTTPException, KeyError):
                pass
            return False

        if self._is_spamming(user_id):
            await self._ban_user_from_bot(user_id, interaction.channel, interaction=interaction)
            return False
        return True

    # =====================================================

    async def setup_hook(self) -> None:
        self.add_dynamic_items(utils.DynamicQuitButton)
        self.session = aiohttp.ClientSession(loop=self.loop)
        self.START_TIME = discord.utils.utcnow()

        # Nạp danh sách ban từ Database
        await self._load_bans_from_db()

        self.add_command(help_cmd)  # đăng ký lệnh help (prefix + slash)
        await self.__load_cogs()
        synced = await self.tree.sync()
        logging.info(f'Synced {len(synced)} application commands')

    async def apply_display_name_style(self, guild: discord.Guild) -> None:
        if not config.DISPLAY_NAME_STYLE_ENABLED:
            return
        route = discord.http.Route('PATCH', '/guilds/{guild_id}/members/@me', guild_id=guild.id)
        try:
            await self.http.request(route, json=config.DISPLAY_NAME_STYLE)
            logging.info(f'Applied display name style for guild {guild.id}')
        except discord.HTTPException as e:
            logging.warning(f'Failed to apply display name style for guild {guild.id}: {e}')
        except Exception:
            logging.exception(f'Unexpected error applying display name style for guild {guild.id}')

    async def _apply_display_name_style_all(self) -> None:
        for guild in list(self.guilds):
            await self.apply_display_name_style(guild)
        logging.info('Finished applying display name style for all guilds')

    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self.apply_display_name_style(guild)

    async def on_ready(self):
        if not getattr(self, '_style_applied', False):
            self._style_applied = True
            self.loop.create_task(self._apply_display_name_style_all())

        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.watching,
                name=config.ACTIVITY_NAME,
                state=f'Developed by Terry T',
            )
        )
        logging.info(f'Logged as {self.user}')

    async def on_command_error(self, ctx: utils.Context, error: commands.CommandError) -> None:
        if isinstance(error, commands.CommandNotFound):
            return  # gõ sai lệnh: im lặng, không log, không trả lời
        await super().on_command_error(ctx, error)  # lỗi khác giữ nguyên mặc định

    async def on_command_completion(self, ctx: utils.Context) -> None:
        pass

    @discord.utils.copy_doc(commands.AutoShardedBot.get_context)
    async def get_context(
        self, 
        origin: Union[utils.Interaction, discord.Message], 
        *, 
        cls=utils.Context,
    ):  
        ctx = await super().get_context(origin, cls=cls)
        return ctx

    async def __load_cogs(self) -> None:
        for folder in os.listdir('cogs'):
            if folder not in ('__pycache__', ):
                await self.load_extension(f'cogs.{folder}')
        await self.load_extension('jishaku')

    @discord.utils.copy_doc(commands.AutoShardedBot.close)
    async def close(self) -> None:
        await self.session.close()
        await super().close()

    async def on_message(self, message):
        if message.author.bot:
            return

        user_id = message.author.id

        if self._is_bot_banned(user_id):
            return

        # Tự dựng context (thay cho process_commands) để biết CHÍNH XÁC tin nhắn có phải lệnh không.
        # Không dựa vào self.command_prefix vì nó là callable (when_mentioned_or) nên không so sánh chuỗi được.
        ctx = await self.get_context(message)

        if ctx.valid and not self._is_exempt(user_id):
            if self._is_spamming(user_id):
                await self._ban_user_from_bot(user_id, message.channel)
                return

        await self.invoke(ctx)

    async def get_or_fetch_member(self, guild: discord.Guild, member_id: int) -> Optional[discord.Member]:
        if member := guild.get_member(member_id):
            return member
        
        shard: discord.ShardInfo = self.get_shard(guild.shard_id)
        if shard.is_ws_ratelimited():
            try:
                return await guild.fetch_member(member_id)
            except discord.HTTPException:
                return None

        members = await guild.query_members(limit=1, user_ids=[member_id], cache=True)
        if not members:
            return None
        return members[0]