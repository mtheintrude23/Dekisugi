from __future__ import annotations

from discord.ext import commands
from typing import TYPE_CHECKING, List, Optional, Union, Any, Dict, TypeVar, Generic

from discord.ui import (
    Button, Select, TextInput,
    button, select, 
    RoleSelect, UserSelect, 
    ChannelSelect, MentionableSelect,
    DynamicItem,
    LayoutView as _DiscordLayoutView,
    Container, TextDisplay, Section, Thumbnail,
    MediaGallery, Separator, ActionRow, File as FileDisplay
)
from discord import (
    SelectOption, TextStyle, ButtonStyle, MediaGalleryItem
)

import discord
import asyncio
import utils
import logging
import re
import config


ItemType = Union[Button, Select, TextInput]

_T = TypeVar('_T')


class ItemOnCooldown(commands.CommandError):
    def __init__(self, retry_after: float):
        self.retry_after = retry_after


class View(discord.ui.View):
    children: List[ItemType]
    message: Union[discord.InteractionMessage, discord.WebhookMessage, discord.Message]
    cooldown: commands.CooldownMapping

    def __init__(
        self, 
        context: utils.Context,
        *,
        timeout: Optional[float]=180,
        rate: float=3,
        per: float=5.0,
        quit_button: bool=True
    ) -> None:
        super().__init__(timeout=timeout)

        self.context = context
        self.message = None
        self.cooldown = commands.CooldownMapping.from_cooldown(rate, per, lambda itr: itr.user)

        if quit_button:
            self.add_item(DynamicQuitButton(context.author.id))


    def _ratelimit(self, itr: utils.Interaction) -> float:
        retry_after = self.cooldown.update_rate_limit(itr)
        return retry_after or None


    async def interaction_check(self, interaction: utils.Interaction) -> bool:
        if retry_after := self._ratelimit(interaction):
            raise ItemOnCooldown(retry_after)

        if self.context is None or interaction.user.id == self.context.author.id:
            return True

        await interaction.response.send_message(
            content=f'{config.RED_TICK} **Bạn không thể tương tác với tin nhắn/câu lệnh của người khác!**',
            ephemeral=True
        )

        return False


    async def on_error(self, interaction: utils.Interaction, error: Exception, item: ItemType) -> None:
        if isinstance(error, ItemOnCooldown):
            await interaction.response.send_message(
                content=f"You click/select too fast! Please retry after **{error.retry_after :.2f}**s",
                ephemeral=True
            )
        else:
            logging.exception("View error", exc_info=error)


    async def on_timeout(self) -> None:
        try:
            await self.message.edit(view=None)
        except discord.errors.NotFound:
            pass


    def disable_all_items(self) -> None:
        for child in self.children:
            child.disabled = True


    def enable_all_items(self) -> None:
        for child in self.children:
            child.disabled = False


    async def start(self, message: Optional[discord.Message] = None) -> bool:
        if message is not None:
            self.message = message

        return await self.wait()
    

class LayoutView(_DiscordLayoutView):
    """Lớp cơ sở cho các giao diện dùng Components V2 (thay thế cho ``Embed`` + ``View`` cũ).

    Hoạt động tương tự :class:`View` (cooldown, kiểm tra quyền tương tác, timeout...)
    nhưng dùng để chứa các component V2 (:class:`Container`, :class:`TextDisplay`, ...)
    thay vì embed truyền thống.
    """

    children: List[ItemType]
    message: Union[discord.InteractionMessage, discord.WebhookMessage, discord.Message]
    cooldown: commands.CooldownMapping

    def __init__(
        self,
        context: Optional[utils.Context] = None,
        *,
        timeout: Optional[float] = 180,
        rate: float = 3,
        per: float = 5.0,
    ) -> None:
        super().__init__(timeout=timeout)

        self.context = context
        self.message = None
        self.cooldown = commands.CooldownMapping.from_cooldown(rate, per, lambda itr: itr.user)

    def _ratelimit(self, itr: utils.Interaction) -> float:
        retry_after = self.cooldown.update_rate_limit(itr)
        return retry_after or None

    async def interaction_check(self, interaction: utils.Interaction) -> bool:
        if retry_after := self._ratelimit(interaction):
            raise ItemOnCooldown(retry_after)

        if self.context is None or interaction.user.id == self.context.author.id:
            return True

        await interaction.response.send_message(
            content=f'{config.RED_TICK} **Bạn không thể tương tác với tin nhắn/câu lệnh của người khác!**',
            ephemeral=True
        )

        return False

    async def on_error(self, interaction: utils.Interaction, error: Exception, item: ItemType) -> None:
        if isinstance(error, ItemOnCooldown):
            await interaction.response.send_message(
                content=f"You click/select too fast! Please retry after **{error.retry_after :.2f}**s",
                ephemeral=True
            )
        else:
            logging.exception("LayoutView error", exc_info=error)

    async def on_timeout(self) -> None:
        try:
            for item in self.walk_children():
                if hasattr(item, 'disabled'):
                    item.disabled = True

            await self.message.edit(view=self)
        except discord.errors.NotFound:
            pass

    async def start(self, message: Optional[discord.Message] = None) -> bool:
        if message is not None:
            self.message = message

        return await self.wait()


class PaginatorPages(Generic[_T]):
    def __init__(self, items: List[_T], *, per_page: int = 1) -> None:
        self.items = items

        self.current_page = 0
        self.per_page = per_page
        self.max_pages = len(items) // per_page + (1 if len(items) % per_page else 0)

    
    async def prepare(self) -> None:
        raise NotImplementedError

    
    def get_page(self, page: int) -> List[_T]:
        self.current_page = page
        return self.items[page * self.per_page:(page + 1) * self.per_page]
    

    def format_page(self, pages: List[_T], paginator: 'Paginator') -> Union[Dict[str, Any], str, discord.Embed]:
        raise NotImplementedError


    def __len__(self) -> int:
        return self.max_pages

    

class Paginator(View):
    def __init__(self, ctx: utils.Context, pages: PaginatorPages, /, *,
        timeout: Optional[float]=180, 
    ) -> None:
        super().__init__(ctx, timeout=timeout, quit_button=False)

        self.pages = pages
        self.current_page = 0

        if len(pages) == 1:
            self.remove_item(self.previous_page)
            self.remove_item(self.next_page)

    
    async def refresh_message(self, current_page: int) -> None:
        self.current_page = current_page

        if len(self.pages) > 1:
            self.previous_page.disabled = (self.current_page <= 0)
            self.next_page.disabled = (self.current_page >= len(self.pages) - 1)

        kwargs = {'content': None, 'embed': None}

        pages = await self.pages.format_page(self.pages.get_page(current_page), self)
        if isinstance(pages, dict):
            kwargs.update(pages)
        elif isinstance(pages, str):
            kwargs['content'] = pages
        elif isinstance(pages, discord.Embed):
            kwargs['embed'] = pages

        await self.message.edit(**kwargs, view=self)

        
    @button(label='◀️', style=ButtonStyle.blurple, row=4)
    async def previous_page(self, itr: utils.Interaction, item: utils.Button) -> None:
        await itr.response.defer()
        await self.refresh_message(self.current_page - 1)


    @button(label='▶️', style=ButtonStyle.blurple, row=4)
    async def next_page(self, itr: utils.Interaction, item: utils.Button) -> None:
        await itr.response.defer()
        await self.refresh_message(self.current_page + 1)

    
    async def start(self) -> bool:
        await self.pages.prepare()
        self.message = await self.context.reply("Đang tải...")
        await self.refresh_message(self.current_page)

        return await super().start()


class ConfirmationView(View):
    def __init__(self, ctx: utils.Context) -> None:
        super().__init__(ctx, quit_button=False)
    
        self.confirmed = False

    
    @button(label='Xác nhận', style=ButtonStyle.green, emoji=config.GREEN_TICK, row=0)
    async def confirm_btn(self, itr: utils.Interaction, item: utils.Button) -> None:
        await itr.response.defer()
        self.confirmed = True
        await self.message.delete()
        self.stop()


    @button(label='Hủy bỏ', style=ButtonStyle.red, emoji=config.RED_TICK, row=0)
    async def cancel_btn(self, itr: utils.Interaction, item: utils.Button) -> None:
        await itr.response.defer()
        self.confirmed = False
        await self.message.delete()
        self.stop()

    
    async def start(self, description: str) -> bool:
        embed = utils.Embed(
            description=description,
            color=config.EMBED_COLOR
        )
        
        m = await self.context.reply(embed=embed, view=self)
        return await super().start(m)


class Modal(discord.ui.Modal):
    itr: utils.Interaction

    async def on_submit(self, interaction: utils.Interaction) -> None:
        self.itr = interaction
        self.stop()
        

    async def start(self, interaction: utils.Interaction) -> bool:
        await interaction.response.send_modal(self)
        return await self.wait()


class DynamicQuitButton(DynamicItem[Button], template=r'quit:(?P<user_id>[0-9]+)'):
    def __init__(self, user_id: int) -> None:
        self.user_id: int = user_id
        super().__init__(
            Button(
                label='Hủy bỏ',
                style=ButtonStyle.red,
                custom_id=f'quit:{user_id}'
            )
        )


    @classmethod
    async def from_custom_id(cls, itr: discord.Interaction, item: Button, match: re.Match[str], /):
        user_id = int(match['user_id'])
        return cls(user_id)


    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id


    async def callback(self, itr: discord.Interaction) -> None:
        await itr.response.defer()
        try:
            self.view.stop()
        except Exception as e:
            pass

        await itr.delete_original_response()


class URLButton(Button):
    def __init__(
        self, label: str, emoji: Optional[discord.PartialEmoji]=None, *,
        url: str, row: Optional[int]=None
    ):
        super().__init__(
            style=ButtonStyle.url, 
            label=label, 
            url=url, 
            emoji=emoji,
            row=row
        )


class DisabledButton(Button):
    def __init__(
        self, label: str, emoji: Optional[discord.PartialEmoji]=None, *,
        style: Optional[ButtonStyle]=ButtonStyle.secondary, row: Optional[int]=None
    ):
        super().__init__(
            label=label,
            emoji=emoji,
            style=style,
            row=row,
            disabled=True
        )
