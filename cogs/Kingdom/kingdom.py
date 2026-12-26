import logging
from discord.ext import commands
from .database import db
from .services import KingdomService
from .scheduler import KingdomScheduler
from .commands.menu import MenuCommands
from .views.app import LauncherView
from .rendering.assets import ensure_dirs
log = logging.getLogger(__name__)


class KingdomEmpire(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.game = KingdomService(db)
        self.scheduler = KingdomScheduler(bot)

    async def cog_load(self):
        ensure_dirs()
        await self.game.initialize()
        await self.scheduler.start()
        await self.bot.add_cog(MenuCommands(self.bot, self.game))
        # Nút "Mở đế chế của tôi" trên bảng khởi chạy vẫn hoạt động sau khi bot khởi động lại.
        self.bot.add_view(LauncherView(self.bot, self.game))
        log.info("Kingdom Empire initialized")

    async def cog_unload(self):
        await self.scheduler.close()
        if self.bot.get_cog("MenuCommands") is not None:
            await self.bot.remove_cog("MenuCommands")


async def setup(bot):
    await bot.add_cog(KingdomEmpire(bot))
