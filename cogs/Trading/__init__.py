async def setup(bot):
    """Cho phép: await bot.load_extension("Trading"). Import trì hoãn để config/database/market/renderer dùng được không cần discord."""
    from .trading import setup as _setup
    await _setup(bot)
