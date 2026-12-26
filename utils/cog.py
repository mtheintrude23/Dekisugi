from __future__ import annotations

from discord.ext import commands
from typing import TYPE_CHECKING, Union, TypeVar, ClassVar

import sys
import logging
import aiohttp


if TYPE_CHECKING:
    from bot import CustomBot


__all__ = ('Cog', 'setup_cog')

T = ClassVar[commands.Cog]

class Cog(commands.Cog):
    def __init__(self, *, bot: CustomBot):
        self.bot = bot


    async def cog_load(self) -> None:
        logging.info(f'Loaded {self.qualified_name}')


    async def cog_unload(self) -> None:
        logging.info(f'Unloaded {self.qualified_name}')

    
    @property
    def session(self) -> aiohttp.ClientSession:
        return self.bot.session
    

def setup_cog(cls: T) -> T:
    async def setup(bot: CustomBot):
        await bot.add_cog(cls(bot=bot))

    module = sys.modules[cls.__module__]
    if not hasattr(module, 'setup'):
        setattr(module, 'setup', setup)

    return cls
