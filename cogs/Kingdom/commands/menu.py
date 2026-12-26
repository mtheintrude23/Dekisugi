"""Điểm vào duy nhất: mở bảng điều khiển. Mọi thao tác game sau đó đều bằng nút bấm."""
from discord.ext import commands

from ..views.app import KingdomApp, LauncherView


class MenuCommands(commands.Cog):
    def __init__(self, bot, game):
        self.bot, self.game = bot, game

    @commands.hybrid_command(name="kingdom", aliases=["k", "menu"], description="Mở bảng điều khiển đế chế (chơi hoàn toàn bằng nút bấm)")
    async def kingdom(self, ctx):
        slash = ctx.interaction is not None
        await ctx.defer(ephemeral=slash)
        app = KingdomApp(self.bot, self.game, ctx.author.id)
        await app.start(ctx=ctx, ephemeral=slash)

    @commands.hybrid_command(name="kingdompanel", description="Đăng bảng khởi chạy Kingdom Empire (cần quyền Quản lý máy chủ)")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def kingdompanel(self, ctx):
        await ctx.send(view=LauncherView(self.bot, self.game))
