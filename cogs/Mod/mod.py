
import discord
from discord.ext import commands


class RoleManager(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def get_role(self, ctx, role_input):
        if ctx.guild is None:
            return None

        if isinstance(role_input, discord.Role):
            return role_input

        role_id = role_input.strip("<@&> ")

        if role_id.isdigit():
            return ctx.guild.get_role(int(role_id))

        return discord.utils.get(
            ctx.guild.roles,
            name=role_input
        )

    @commands.command(name="addrole")
    @commands.is_owner()
    async def addrole(
        self,
        ctx,
        member: discord.Member,
        *,
        role_input: str
    ):
        role = await self.get_role(ctx, role_input)

        if role is None:
            return await ctx.send("❌ Không tìm thấy role.")

        if role.is_default() or role.managed:
            return await ctx.send(
                "❌ Không thể thêm role @everyone hoặc role được tích hợp."
            )

        if role >= ctx.guild.me.top_role:
            return await ctx.send(
                "❌ Role của bot không đủ cao để thêm role này."
            )

        try:
            await member.add_roles(
                role,
                reason=f"Addrole by {ctx.author}"
            )
            await ctx.send(
                f"✅ Đã thêm {role.mention} cho {member.mention}."
            )
        except discord.Forbidden:
            await ctx.send("❌ Bot thiếu quyền hoặc role nằm quá cao.")
        except discord.HTTPException as e:
            await ctx.send(f"❌ Discord API lỗi: {e}")

    @commands.command(name="unrole")
    @commands.is_owner()
    async def unrole(
        self,
        ctx,
        member: discord.Member,
        *,
        role_input: str
    ):
        role = await self.get_role(ctx, role_input)

        if role is None:
            return await ctx.send("❌ Không tìm thấy role.")

        if role.is_default() or role.managed:
            return await ctx.send(
                "❌ Không thể gỡ role @everyone hoặc role được tích hợp."
            )

        if role >= ctx.guild.me.top_role:
            return await ctx.send(
                "❌ Role của bot không đủ cao để gỡ role này."
            )

        if role not in member.roles:
            return await ctx.send(
                f"ℹ️ {member.mention} không có role {role.mention}."
            )

        try:
            await member.remove_roles(
                role,
                reason=f"Unrole by {ctx.author}"
            )
            await ctx.send(
                f"✅ Đã gỡ {role.mention} khỏi {member.mention}."
            )
        except discord.Forbidden:
            await ctx.send("❌ Bot thiếu quyền hoặc role nằm quá cao.")
        except discord.HTTPException as e:
            await ctx.send(f"❌ Discord API lỗi: {e}")

    @addrole.error
    @unrole.error
    async def role_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("❌ Mày cần quyền Manage Roles để dùng lệnh.")
        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send(
                "❌ Cú pháp: `!addrole @member role_id` hoặc "
                "`!unrole @member role_id`"
            )
        elif isinstance(error, commands.MemberNotFound):
            await ctx.send("❌ Không tìm thấy thành viên.")


async def setup(bot):
    await bot.add_cog(RoleManager(bot))