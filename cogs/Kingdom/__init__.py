"""Kingdom Empire package.

Có thể nạp bằng một trong hai cách:
    await bot.load_extension("cogs.Kingdom")
    await bot.load_extension("cogs.Kingdom.kingdom")
"""


async def setup(bot):
    from .kingdom import setup as _setup
    await _setup(bot)
