from __future__ import annotations

from discord.ext import commands
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from bot import CustomBot

import discord
import aiohttp


__all__ = ('Interaction', 'Context')

class Interaction(discord.Interaction):
    client: CustomBot


class Context(commands.Context):
    bot: CustomBot

    @property
    def session(self) -> aiohttp.ClientSession:
        return self.bot.session


    @discord.utils.cached_property
    def replied_reference(self) -> Optional[discord.MessageReference]:
        ref = self.message.reference
        if ref and isinstance(ref.resolved, discord.Message):
            return ref.resolved.to_reference()
        return None


    @discord.utils.cached_property
    def replied_message(self) -> Optional[discord.Message]:
        ref = self.message.reference
        if ref and isinstance(ref.resolved, discord.Message):
            return ref.resolved
        return None