import asyncio
import os
import threading

from bot import CustomBot
from discord.ext import commands

import config
import utils
# from run import app as bakhi_app  # API vẽ ảnh bàn Tiến lên (file tienlen_api.py + thư mục cards/)

async def main():
    utils.setup_logging()

    bot_kwargs = {
        'command_prefix': commands.when_mentioned_or('d', 'z', 'D', 'Z'),
        'intents': config.INTENTS,
        'allowed_mentions': config.ALLOWED_MENTIONS,
        'case_insensitive': True,
    }
    async with CustomBot(**bot_kwargs) as bot:
        await bot.start(os.getenv('BOT_TOKEN'), reconnect=True)


if __name__ == '__main__':
    asyncio.run(main())