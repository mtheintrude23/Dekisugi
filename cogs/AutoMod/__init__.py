import os
import importlib
import logging as _logging
from discord.ext import commands

_log = _logging.getLogger()


async def setup(bot: commands.Bot):
    folder_path = os.path.dirname(__file__)

    for filename in sorted(os.listdir(folder_path)):
        if filename.endswith('.py') and not filename.startswith('_'):
            module_name = filename[:-3]
            try:
                module = importlib.import_module(f'.{module_name}', package=__name__)
                if hasattr(module, 'setup'):
                    await module.setup(bot)
                    _log.info(f'Loaded cog: {__name__}.{module_name}')
            except Exception:
                _log.exception(f'Failed to load cog {__name__}.{module_name}')