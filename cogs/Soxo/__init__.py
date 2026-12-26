from .cogs import setup_cogs


async def setup(bot):
    """Entry point mà discord.py tìm khi bot load extension `cogs.Soxo`."""
    await setup_cogs(bot)
