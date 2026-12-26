import os
import time

import discord
from discord.ext import commands

# ================= CẤU HÌNH =================
TRIGGER = "achieutuong"                 # chữ cần nhập (không phân biệt hoa thường)
IMAGE = "images/achieutuong.png"        # đường dẫn file ảnh HOẶC link ảnh (https://...) -> đổi thành ảnh của bạn
CHANNEL_COOLDOWN = 5                    # giây, chống spam trong cùng 1 kênh (0 = tắt)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))  # đường dẫn tương đối tính từ thư mục chứa file này


def _is_url(s: str) -> bool:
    return s.startswith(("http://", "https://"))


def _resolve(path: str) -> str | None:
    """Tìm file ảnh: thử theo thư mục cog, rồi theo thư mục chạy bot."""
    for p in (path, os.path.join(BASE_DIR, path)):
        if os.path.isfile(p):
            return p
    return None


class AChieuTuong(commands.Cog):
    """Không phải lệnh: ai nhắn đúng chữ 'Achieutuong' thì bot gửi ảnh."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._last: dict[int, float] = {}

    async def cog_load(self) -> None:
        print("[achieutuong] Đã nạp cog.")
        if not self.bot.intents.message_content:
            print("[achieutuong] CẢNH BÁO: bot chưa bật intents.message_content -> không đọc được nội dung tin nhắn!")
        if not _is_url(IMAGE) and _resolve(IMAGE) is None:
            print(f"[achieutuong] CẢNH BÁO: không tìm thấy ảnh '{IMAGE}'")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.content:
            return
        if message.content.strip().lower() != TRIGGER:
            return

        now = time.monotonic()
        if now - self._last.get(message.channel.id, 0) < CHANNEL_COOLDOWN:
            return
        self._last[message.channel.id] = now

        try:
            if _is_url(IMAGE):
                await message.channel.send(IMAGE)  # Discord tự hiện ảnh từ link
                return
            path = _resolve(IMAGE)
            if path is None:
                await message.channel.send(f"⚠ Không tìm thấy file ảnh `{IMAGE}`, hãy sửa `IMAGE` trong cog.")
                return
            await message.channel.send(file=discord.File(path))
        except discord.Forbidden:
            print(f"[achieutuong] Thiếu quyền gửi tin/đính kèm file ở kênh {message.channel.id}")
        except discord.HTTPException as e:
            print(f"[achieutuong] Lỗi gửi ảnh: {e}")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AChieuTuong(bot))
