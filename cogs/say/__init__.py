from typing import Optional

import discord
import logging
import re
import utils
import config


# Cú pháp: [channel_id] nội dung cần gửi (có thể xuống dòng, kèm file đính kèm)
SAY_PATTERN = re.compile(r'^\[\s*(\d+)\s*\]\s*(.*)$', re.DOTALL)


@utils.setup_cog
class Say(utils.Cog):
    """DM cho bot theo cú pháp `[channel_id] nội dung` để bot copy y hệt và gửi vào channel đó.

    Hỗ trợ cả sticker: gửi `[channel_id]` kèm sticker, bot tự lấy ID sticker và gửi vào channel.
    Lưu ý: bot chỉ gửi được sticker của chính server chứa channel đó hoặc sticker mặc định của Discord.

    Chỉ chủ sở hữu bot (owner, kiểm tra qua ``bot.is_owner``, tức config.OWNER_IDS trong bot.py)
    mới dùng được, ai khác nhắn DM cho bot đều bị bỏ qua.
    """

    @utils.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return

        if message.guild is not None:
            return  # chỉ xử lý DM, bỏ qua tin nhắn trong server

        if not await self.bot.is_owner(message.author):
            return

        match = SAY_PATTERN.match(message.content or '')
        if match is None:
            await message.channel.send(
                content=(
                    f"{config.RED_TICK} **Sai cú pháp!**"
                )
            )
            return

        channel_id, content = match.group(1), match.group(2).strip()

        channel: Optional[discord.abc.Messageable] = self.bot.get_channel(int(channel_id))
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(int(channel_id))
            except discord.HTTPException:
                channel = None

        if channel is None:
            await message.channel.send(
                content=f"{config.RED_TICK} **Không tìm thấy channel `{channel_id}`!** "
                        f"(bot không thấy được channel đó, hoặc ID sai)"
            )
            return

        if not content and not message.attachments and not message.stickers:
            await message.channel.send(
                content=f"{config.RED_TICK} **Nội dung trống!** Phải có chữ, file hoặc sticker."
            )
            return

        files = [await a.to_file() for a in message.attachments]

        # Sticker: tự lấy ID từ sticker trong DM rồi gửi lại vào channel đích
        stickers = []
        for item in message.stickers:
            try:
                stickers.append(await item.fetch())  # fetch để lấy đầy đủ thông tin sticker
            except discord.HTTPException:
                stickers.append(item)  # không fetch được thì dùng thẳng ID từ StickerItem

        try:
            await channel.send(
                content=content or None,
                files=files,
                stickers=stickers or None
            )
        except discord.HTTPException as e:
            logging.exception('Lỗi khi gửi tin nhắn qua lệnh say (DM).')
            await message.channel.send(content=f"{config.RED_TICK} **Không thể gửi tin nhắn:** `{e}`")
            return

        sticker_info = ''
        if stickers:
            sticker_info = '\nSticker: ' + ', '.join(f'`{st.name}` (`{st.id}`)' for st in stickers)

        await message.channel.send(content=f"{config.GREEN_TICK} **Đã gửi vào <#{channel_id}>!**{sticker_info}")