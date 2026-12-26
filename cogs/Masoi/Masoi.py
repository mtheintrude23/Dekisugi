"""Discord Cog. Registers exactly ONE command: `masoi` (alias `ms`). Everything else is buttons/menus/modals.

Load:   await bot.load_extension("cogs.Masoi")
Config: env MASOI_DB (sqlite path, default ./masoi.sqlite3), MASOI_ASSET_ROOT (default /home/container/masoi).
Set USE_HYBRID = True if your bot registers hybrid (prefix+slash) commands.
"""
from __future__ import annotations

import asyncio
import logging
import os

import discord
from discord.ext import commands

from .utils.Masoi import GameConfig, GameManager, MasoiDB, RoomError

log = logging.getLogger("masoi")
USE_HYBRID = False
_deco = commands.hybrid_command if USE_HYBRID else commands.command


class MasoiCog(commands.Cog, name="Masoi"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = MasoiDB(os.environ.get("MASOI_DB", "masoi.sqlite3"))
        self.manager = GameManager(bot, self.db)
        self._recover_task: asyncio.Task | None = None

    async def cog_load(self) -> None:
        await self.db.init()
        self._recover_task = asyncio.create_task(self._recover_when_ready())

    async def _recover_when_ready(self) -> None:
        await self.bot.wait_until_ready()
        n = await self.manager.recover()
        if n:
            log.info("Recovered %d Ma Soi game(s)", n)

    async def cog_unload(self) -> None:
        if self._recover_task:
            self._recover_task.cancel()
        await self.manager.shutdown()

    @_deco(name="masoi", aliases=["ms"], description="Mở phòng chơi Ma Sói")
    @commands.guild_only()
    async def masoi(self, ctx: commands.Context) -> None:
        """Mở phòng chờ Ma Sói trong kênh này. Mọi thao tác khác dùng nút bấm."""
        try:
            await self.manager.create_room(ctx.guild.id, ctx.channel, ctx.author.id, ctx.author.display_name, GameConfig())
        except RoomError as e:
            await ctx.reply(f"❌ {e}", mention_author=False)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        await self.manager.on_member_remove(member.guild.id, member.id)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(MasoiCog(bot))
