import os
import importlib
import logging
from discord.ext import commands

async def setup(bot: commands.Bot):
    # Lấy đường dẫn thư mục hiện tại (cogs/Mod)
    folder_path = os.path.dirname(__file__)
    
    # Quét tất cả file .py trong thư mục
    for filename in os.listdir(folder_path):
        if filename.endswith('.py') and not filename.startswith('_'):
            module_name = filename[:-3]
            
            try:
                # Import module (vd: from . import unban)
                module = importlib.import_module(f'.{module_name}', package=__name__)
                
                # Nếu có hàm setup, nạp vào bot
                if hasattr(module, 'setup'):
                    await module.setup(bot)
                    logging.info(f'Đã nạp cog: cogs.Weather.{module_name}')
            except Exception as e:
                logging.error(f'Lỗi khi nạp cog cogs..{module_name}: {e}')