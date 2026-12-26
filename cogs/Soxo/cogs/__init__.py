import os
from discord.ext import commands

async def setup_cogs(bot: commands.Bot):
    for filename in os.listdir(os.path.dirname(__file__)):
        if filename.endswith(".py") and filename != "__init__.py":
            # FIX: dùng __package__ thay vì hardcode "Soxo.cogs.<file>".
            # Vì folder Soxo nằm TRONG cogs/ (không phải ở gốc project),
            # đường dẫn import thật là "cogs.Soxo.cogs.<file>". __package__
            # tự động trả về đúng giá trị này dù Soxo được đặt ở đâu.
            ext_name = f"{__package__}.{filename[:-3]}"
            try:
                await bot.load_extension(ext_name)
                print(f"✅ Loaded cog: {ext_name}")
            except Exception as e:
                print(f"❌ Failed to load cog {filename[:-3]}: {e}")