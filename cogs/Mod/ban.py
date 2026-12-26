import discord
from discord.ext import commands

class UnbanCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_command(
        name="unbanbot", 
        description="Gỡ ban-bot cho người dùng bị cấm do spam (Chỉ Admin)"
    )
    async def unban(self, ctx: commands.Context, user: discord.User):
        if ctx.author.id != 1219514896778133594:
            return await ctx.send("❌ Bạn không có quyền sử dụng lệnh này!", ephemeral=True)
        
        # Dọn dẹp lịch sử spam tạm thời của người gọi lệnh (nếu có)
        if ctx.author.id in self.bot.command_timestamps:
            self.bot.command_timestamps[ctx.author.id].clear()
            
        # Gọi hàm unban từ bot.py (tự động xoá khỏi RAM và Database)
        removed = await self.bot._unban_user(user.id)

        if removed:
            await ctx.send(f"✅ Đã gỡ ban-bot và reset lịch sử spam cho {user.mention} (`{user.id}`).")
        else:
            await ctx.send(f"ℹ️ {user.mention} (`{user.id}`) hiện không bị ban-bot.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(UnbanCog(bot))