import discord

from .ui import *
from .cog import *
from .const import *
from .types import *
from .format import *
from .context import *
from .decorator import *
from discord.utils import *


class Embed(discord.Embed):
    def user_footer(self, user: discord.User, icon_url: str = None) -> None:
        """Set the footer of the embed to the user's name and avatar."""
        if icon_url is None:
            icon_url = user.display_avatar.url

        self.set_footer(text=user.name, icon_url=icon_url)
