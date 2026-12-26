"""
Cog ping dạng hybrid: /ping và <prefix>ping, trả về 1 card ảnh lớn.

Cài đặt:  pip install -U "discord.py>=2.6" psutil "Pillow>=10.1"
"""
import asyncio
import io
import math
import os
import platform
import time
from collections import deque
from datetime import datetime, timedelta, timezone

import aiohttp
import discord
import psutil
from discord.ext import commands, tasks
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H = 885, 1050
SAMPLE_INTERVAL = 30  # giây giữa các lần lấy mẫu WebSocket
VN_TIME = timezone(timedelta(hours=7))
PROBE_TIMEOUT = 5  # giây
GREEN, YELLOW, RED = "#279b6a", "#c98200", "#d9415f"
PINK, INK, SOFT = "#ec8686", "#553853", "#8d6b89"

# Cùng nền và màu viền với card bot bên userinfo
BOT_BACKGROUND = "https://i.imgur.com/LWcWzlc.png"
FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/mali/{}"

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIRS = [os.path.join(HERE, "fonts"), os.path.join(HERE, "..", "fonts"),
             "fonts", "public/fonts"]
FONT_FILES = {
    False: ["Mali-Medium.ttf", "Helvetica.ttf", "arial.ttf", "DejaVuSans.ttf"],
    True: ["Mali-Bold.ttf", "HelveticaBold.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"],
}


def font(size: int, bold: bool = False):
    for name in FONT_FILES[bold]:
        for path in [os.path.join(d, name) for d in FONT_DIRS] + [name]:
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default(size)


def latency_color(value: float | None) -> str:
    if value is None:
        return RED
    return GREEN if value < 200 else YELLOW if value < 500 else RED


def ms(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.0f} ms"


def uptime(seconds: float) -> str:
    d, r = divmod(int(seconds), 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    if d:
        return f"{d}d {h}h {m}m"
    return f"{h}h {m}m" if h else f"{m}m {s}s"


def make_background(data: bytes | None) -> Image.Image:
    """Nền card bot: xếp ảnh theo chiều dọc, lật xen kẽ để liền mạch."""
    card = Image.new("RGBA", (W, H), "#f6c6d6")
    if data:
        try:
            tile = Image.open(io.BytesIO(data)).convert("RGBA")
        except OSError:
            return card
        tile = tile.resize((W, round(tile.height * W / tile.width)), Image.Resampling.LANCZOS)
        for i, y in enumerate(range(0, H, tile.height)):
            card.paste(ImageOps.flip(tile) if i % 2 else tile, (0, y))
        card = card.filter(ImageFilter.GaussianBlur(3))
        card.alpha_composite(Image.new("RGBA", (W, H), (42, 45, 51, 51)))
    return card


def heart(d: ImageDraw.ImageDraw, x: int, y: int, size: int, color: str):
    r = size / 2
    d.ellipse((x - size, y - r, x, y + r), fill=color)
    d.ellipse((x, y - r, x + size, y + r), fill=color)
    d.polygon([(x - size * 0.93, y + r * 0.4), (x + size * 0.93, y + r * 0.4),
               (x, y + size * 1.25)], fill=color)


def render_card(sections: list, note: str, color: str, background: bytes | None) -> io.BytesIO:
    """sections: [(tiêu đề, 9 mục)], mỗi mục là (nhãn, giá trị) hoặc (nhãn, giá trị, màu)."""
    card = make_background(background)
    glass = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = ImageDraw.Draw(glass)
    g.rounded_rectangle((34, 26, W - 34, 112), 43, fill=(255, 248, 251, 235))
    for i in range(len(sections)):
        top = 148 + i * 300
        g.rounded_rectangle((34, top, W - 34, top + 268), 36, fill=(255, 248, 251, 225))
    card.alpha_composite(glass)
    d = ImageDraw.Draw(card)

    heart(d, 80, 58, 18, PINK)
    d.text((112, 71), "pong~", font=font(44, True), fill=INK, anchor="lm")
    mood = {GREEN: "bot khỏe re!", YELLOW: "hơi chậm xíu...", RED: "bot đang mệt á"}[color]
    d.text((W - 66, 56), mood, font=font(27, True), fill=color, anchor="rm")
    d.text((W - 66, 89), note, font=font(19), fill=SOFT, anchor="rm")

    tabs = (PINK, "#a98be0", "#62bda5")
    for i, (title, items) in enumerate(sections):
        top = 148 + i * 300
        title = title.lower()
        width = font(25, True).getlength(title) + 76
        d.rounded_rectangle((58, top - 22, 58 + width, top + 24), 23,
                            fill=tabs[i % 3], outline="white", width=3)
        heart(d, 84, top - 4, 8, "white")
        d.text((104, top), title, font=font(25, True), fill="white", anchor="lm")

        for n, (label, value, *value_color) in enumerate(items):
            x, y = 62 + (n % 2) * 397, top + 54 + (n // 2) * 45
            label = label.lower().replace(" (ước tính)", "")
            d.text((x, y), label, font=font(20), fill=SOFT, anchor="lm")
            room = 364 - font(20).getlength(label) - 16
            size = 23
            while size > 14 and font(size, True).getlength(value) > room:
                size -= 1
            d.text((x + 364, y), value, font=font(size, True),
                   fill=value_color[0] if value_color else INK, anchor="rm")
            if n // 2 < (len(items) - 1) // 2:  # đường chấm ngăn dòng
                for dot_x in range(x, x + 364, 14):
                    d.ellipse((dot_x, y + 21, dot_x + 3, y + 24), fill="#efc3d2")

    # Viền hồng bo tròn
    d.rounded_rectangle((0, 0, W - 1, H - 1), 44, outline=PINK, width=11)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), 44, fill=255)
    card.putalpha(mask)

    buffer = io.BytesIO()
    card.save(buffer, "PNG")
    buffer.seek(0)
    return buffer


class PingCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.proc = psutil.Process()
        self.proc.cpu_percent(None)  # mồi bộ đếm CPU
        self.started = time.monotonic()
        self.started_at = datetime.now(VN_TIME)
        self.samples: deque[float] = deque(maxlen=120)  # WebSocket (ms)
        self.probe_ok = 0
        self.probe_fail = 0
        self.last_error = "Không có"
        self.background: bytes | None = None

    async def cog_load(self):
        self.sampler.start()
        await self.load_assets()

    async def load_assets(self):
        """Tải font Mali (lưu vào thư mục fonts) và ảnh nền; lỗi thì dùng bản dự phòng."""
        folder = FONT_DIRS[0]
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),
                                         headers={"User-Agent": "Mozilla/5.0"}) as session:
            async def get(url):
                try:
                    async with session.get(url) as resp:
                        return await resp.read() if resp.status == 200 else None
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    return None

            for name in ("Mali-Medium.ttf", "Mali-Bold.ttf"):
                path = os.path.join(folder, name)
                if os.path.exists(path):
                    continue
                data = await get(FONT_URL.format(name))
                if data:
                    os.makedirs(folder, exist_ok=True)
                    with open(path, "wb") as file:
                        file.write(data)
                else:
                    print(f"[ping] Không tải được font {name}, đang dùng font dự phòng")
            self.background = self.background or await get(BOT_BACKGROUND)
            if not self.background:
                print("[ping] Không tải được ảnh nền")

    async def cog_unload(self):
        self.sampler.cancel()

    @tasks.loop(seconds=SAMPLE_INTERVAL)
    async def sampler(self):
        if math.isfinite(self.bot.latency):
            self.samples.append(self.bot.latency * 1000)

    @sampler.before_loop
    async def before_sampler(self):
        await self.bot.wait_until_ready()

    async def api_probe(self) -> tuple[float | None, str]:
        """Đo round-trip REST thật. Trả về (ms, trạng thái)."""
        t0 = time.perf_counter()
        try:
            await asyncio.wait_for(self.bot.fetch_user(self.bot.user.id), PROBE_TIMEOUT)
        except asyncio.TimeoutError:
            error = "Timeout"
        except discord.HTTPException as e:
            error = f"HTTP {e.status}"
        else:
            self.probe_ok += 1
            return (time.perf_counter() - t0) * 1000, "Hoạt động"
        self.probe_fail += 1
        self.last_error = error
        return None, error

    def gateway(self, shard_id: int):
        """(latency giây, websocket mở?, bị rate limit?) của shard hiện tại."""
        shard = getattr(self.bot, "shards", {}).get(shard_id)  # chỉ có với AutoSharded
        if shard is not None:
            return shard.latency, not shard.is_closed(), shard.is_ws_ratelimited()
        socket = getattr(getattr(self.bot, "ws", None), "socket", None)
        closed = getattr(socket, "closed", None)
        return (self.bot.latency, None if closed is None else not closed,
                self.bot.is_ws_ratelimited())

    @commands.hybrid_command(name="ping", description="Kiểm tra độ trễ và trạng thái của bot")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def ping(self, ctx: commands.Context):
        t_start = time.perf_counter()
        created = (ctx.interaction or ctx.message).created_at
        # slash: defer, prefix: hiện "đang nhập" (không gửi tin nhắn nào)
        if ctx.interaction:
            await ctx.defer()
        else:
            await ctx.typing()
        send_ms = (time.perf_counter() - t_start) * 1000
        cmd_ms = max(0.0, (discord.utils.utcnow() - created).total_seconds() * 1000)

        loop = asyncio.get_running_loop()
        t0 = loop.time()
        await asyncio.sleep(0.01)
        lag_ms = max(0.0, (loop.time() - t0 - 0.01) * 1000)

        api, api_state = await self.api_probe()
        shard_id = ctx.guild.shard_id if ctx.guild else 0
        latency, ws_open, limited = self.gateway(shard_id)
        ws = latency * 1000 if math.isfinite(latency) else None

        if ws_open is False:
            gateway = "Ngắt kết nối"
        elif limited:
            gateway = "Bị giới hạn"
        else:
            gateway = "Đã kết nối"

        worst = max(math.inf if v is None else v for v in (ws, api))
        color = latency_color(None if math.isinf(worst) else worst)
        avg = sum(self.samples) / len(self.samples) if self.samples else None
        peak = max(self.samples, default=None)
        users = sum(g.member_count or 0 for g in self.bot.guilds)
        now = datetime.now(VN_TIME)

        sections = [
            ("ĐỘ TRỄ", [
                ("WEBSOCKET", ms(ws), latency_color(ws)),
                ("TRUNG BÌNH", ms(avg)),
                ("CAO NHẤT", ms(peak)),
                ("DISCORD API", ms(api), latency_color(api)),
                ("PHẢN HỒI LỆNH", ms(cmd_ms)),
                ("PHẢN HỒI ĐẦU", ms(send_ms)),
                ("EVENT LOOP LAG", f"{lag_ms:.1f} ms"),
                ("SỐ MẪU", str(len(self.samples))),
                ("THỜI GIAN ĐO", ms((time.perf_counter() - t_start) * 1000)),
            ]),
            ("KẾT NỐI", [
                ("WEBSOCKET", {True: "Mở", False: "Đóng", None: "Không rõ"}[ws_open]),
                ("GATEWAY", gateway),
                ("READY", "Có" if self.bot.is_ready() else "Chưa"),
                ("DISCORD API", api_state),
                ("LỖI REQUEST", f"{self.probe_fail} / {self.probe_ok + self.probe_fail}"),
                ("LỖI GẦN NHẤT", self.last_error),
                ("UPTIME", uptime(time.monotonic() - self.started)),
                ("KHỞI ĐỘNG", f"{self.started_at:%H:%M %d/%m/%Y}"),
                ("SHARD", f"{shard_id + 1}/{self.bot.shard_count or 1} (ID {shard_id})"),
            ]),
            ("HỆ THỐNG", [
                ("SERVER", f"{len(self.bot.guilds):,}"),
                ("NGƯỜI DÙNG (ƯỚC TÍNH)", f"{users:,}"),
                ("RAM", f"{self.proc.memory_info().rss / 1024 / 1024:.1f} MB"),
                ("CPU", f"{self.proc.cpu_percent(None):.1f}%"),
                ("PID", str(os.getpid())),
                ("EVENT LOOP", type(loop).__name__.strip("_").replace("EventLoop", "")),
                ("TASK", str(len(asyncio.all_tasks(loop)))),
                ("PYTHON", platform.python_version()),
                ("DISCORD.PY", discord.__version__),
            ]),
        ]

        if not self.background:
            await self.load_assets()
        image = await asyncio.to_thread(
            render_card, sections, f"đo lúc {now:%H:%M:%S}", color, self.background)
        await ctx.send(file=discord.File(image, filename="ping.png"))


async def setup(bot: commands.Bot):
    await bot.add_cog(PingCog(bot))
