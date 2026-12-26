
import asyncio
import io
import json
import math
import os
import random
import re
import unicodedata
from typing import Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H = 900, 460
BANNER_URL = "https://i.postimg.cc/yxrzQ8Rv/Screenshot-20261214-173648-Tik-Tok.png"
BANNER_FOCUS = (0.5, 0.35)  # phần ảnh được giữ lại khi cắt: (ngang, dọc), 0 → 1
DEFAULTS = {  # None trong config = dùng mẫu này, chuỗi rỗng = ẩn
    "title": "💕 Welcome to {server.name}",
    "message": "Hey {user}, welcome to **{server}**! 💕\nMake yourself at home~",
    "footer": "You are member #{server.count}",
    "card_title": "welcome, cutie~",
    "card_subtitle": "member #{server.count} of {server.name}",
}
DEFAULT_INFO = [["Account created", "{user.created}"], ["Joined server", "{user.joined}"]]
VARIABLE_GROUPS = {  # trang -> [(biến, mô tả)] cho lệnh welcome variables
    "User": (
        ("{user}", "Mentions the member (plain name on the card)"),
        ("{user.mention}", "Same as {user}"),
        ("{user.name}", "Account username"),
        ("{user.display_name}", "Display name"),
        ("{user.nick}", "Server nickname, or None"),
        ("{user.id}", "User ID"),
        ("{user.created}", "When the account was created"),
        ("{user.joined}", "When they joined this server"),
        ("{user.age}", "How old the account is"),
        ("{user.join_position}", "Join order, 1 = first member"),
        ("{user.top_role}", "Highest role, or None"),
        ("{user.roles}", "Number of roles they have"),
        ("{user.bot}", "Yes if they are a bot, otherwise No"),
        ("{user.avatar}", "Link to their avatar"),
        ("{name}", "Old name for {user.display_name}"),
    ),
    "Server": (
        ("{server}", "Server name (same as {server.name})"),
        ("{server.name}", "Server name"),
        ("{server.id}", "Server ID"),
        ("{server.description}", "Server description, or None"),
        ("{server.count}", "Member count, bots included"),
        ("{server.humans}", "Member count without bots"),
        ("{server.bots}", "Number of bots"),
        ("{server.owner}", "Owner (mention, plain name on the card)"),
        ("{server.owner.name}", "Owner's display name"),
        ("{server.owner.id}", "Owner's user ID"),
        ("{server.created}", "When the server was created"),
        ("{server.boosts}", "Number of boosts"),
        ("{server.boost_level}", "Boost level (0 to 3)"),
        ("{server.text_channels}", "Number of text channels"),
        ("{server.voice_channels}", "Number of voice channels"),
        ("{server.roles}", "Number of roles"),
        ("{server.emojis}", "Number of custom emojis"),
        ("{server.verification}", "Verification level"),
        ("{server.icon}", "Link to the server icon, or None"),
        ("{count}", "Old name for {server.count}"),
    ),
}
MAX_INFO = 5  # số dòng tối đa trong khung thông tin trên card
VARIABLES_HELP = ("-# Common: `{user}` `{user.name}` `{user.created}` `{server.name}` "
                  "`{server.count}` `{server.humans}` `{server.bots}`\n"
                  "-# Press **Variables** to see every variable. On the card image, mentions "
                  "and dates become plain text.")

# màu chủ đạo, nền trên, nền dưới, màu chữ
THEMES = {
    "hong": ("#f48fb1", "#ffe3ee", "#ffc1d8", "#6b3551"),
    "xanh": ("#6fb7e8", "#e4f5ff", "#bfe2fb", "#2f4a6b"),
    "tim": ("#b39ddb", "#f1e9ff", "#d9c8f7", "#4a3570"),
    "mint": ("#66cdaa", "#e3fbf2", "#bdf0dc", "#205c48"),
    "vang": ("#ffcc4d", "#fff6d9", "#ffe59e", "#6b4f10"),
    "do": ("#ff7b7b", "#ffe5e5", "#ffc4c4", "#6b2626"),
}
RING_NAMES = {"theme": "Theme color", "white": "White", "rainbow": "Rainbow"}
THEME_NAMES = {"hong": ("Pink", "🌸"), "xanh": ("Blue", "🫧"), "tim": ("Purple", "🍇"),
               "mint": ("Mint", "🍃"), "vang": ("Yellow", "🌼"), "do": ("Red", "🍓")}

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(HERE, "welcome.json")
FONT_DIR = os.path.join(HERE, "fonts")
FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/mali/{}"


def font(size: int, bold: bool = False):
    mali = "Mali-Bold.ttf" if bold else "Mali-Medium.ttf"
    backup = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for path in (os.path.join(FONT_DIR, mali), os.path.join(FONT_DIR, "Helvetica.ttf"), backup):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def clean(text: str) -> str:
    """Bỏ emoji / ký tự lạ mà font trên card không vẽ được."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(c for c in text if ord(c) < 0x1F000 and
                   unicodedata.category(c) not in ("So", "Cs", "Co", "Cn", "Cf")).strip()


def fit_text(text: str, size: int, width: int, bold: bool = True, minimum: int = 24):
    """Thu nhỏ chữ cho vừa, vẫn dài quá thì cắt bớt."""
    while size > minimum and font(size, bold).getlength(text) > width:
        size -= 2
    f = font(size, bold)
    if f.getlength(text) > width:
        while text and f.getlength(text + "…") > width:
            text = text[:-1]
        text += "…"
    return text, f


def heart(d: ImageDraw.ImageDraw, x: float, y: float, s: float, color: str):
    d.ellipse((x - s, y - s / 2, x, y + s / 2), fill=color)
    d.ellipse((x, y - s / 2, x + s, y + s / 2), fill=color)
    d.polygon([(x - s * 0.93, y + s * 0.2), (x + s * 0.93, y + s * 0.2),
               (x, y + s * 1.25)], fill=color)


def sparkle(d: ImageDraw.ImageDraw, x: int, y: int, s: int, color: str):
    d.polygon([(x, y - s), (x + s / 4, y - s / 4), (x + s, y), (x + s / 4, y + s / 4),
               (x, y + s), (x - s / 4, y + s / 4), (x - s, y), (x - s / 4, y - s / 4)],
              fill=color)


def rounded(box, radius: int) -> Image.Image:
    """Mask bo góc, vẽ x3 rồi thu nhỏ cho mịn."""
    big = Image.new("L", (W * 3, H * 3), 0)
    ImageDraw.Draw(big).rounded_rectangle([v * 3 for v in box], radius * 3, fill=255)
    return big.resize((W, H), Image.Resampling.LANCZOS)


def make_background(banner: bytes | None, top: str, bottom: str) -> Image.Image:
    try:
        picture = Image.open(io.BytesIO(banner)).convert("RGB")
    except (OSError, TypeError):  # không tải được banner thì dùng nền màu
        ramp = Image.linear_gradient("L").resize((W, H))
        return Image.composite(Image.new("RGBA", (W, H), bottom),
                               Image.new("RGBA", (W, H), top), ramp)
    return ImageOps.fit(picture, (W, H), Image.Resampling.LANCZOS,
                        centering=BANNER_FOCUS).convert("RGBA")


# ===== ẢNH ĐỘNG (GIF) =====
MAX_FRAMES = 36        # số khung hình tối đa của gif
MIN_LOOP_MS = 2400     # gif chạy ít nhất bằng này rồi lặp lại
MAX_LOOP_MS = 4000     # dài nhất (avatar / khung động dài hơn sẽ bị cắt)
MAX_GIF_BYTES = 7 * 1024 * 1024  # Discord giới hạn file, quá thì tự giảm bớt khung hình
AVATAR_SIZE = 196
FRAME_SIZE = round(AVATAR_SIZE * 1.2)  # Discord vẽ khung rộng bằng 1,2 lần avatar
CX, CY = 724, 282                      # tâm avatar
PANEL = (32, 262, 548, H - 30)         # khung kính chứa tên


def load_frames(data: bytes | None, size: int, circle: bool = False):
    """Đọc png / gif / apng -> [(ảnh RGBA đã resize, thời lượng ms)], None nếu hỏng."""
    if not data:
        return None
    try:
        source = Image.open(io.BytesIO(data))
        frames = []
        for i in range(min(getattr(source, "n_frames", 1), 60)):
            source.seek(i)
            duration = max(int(source.info.get("duration", 0) or 0), 20)
            frame = ImageOps.fit(source.convert("RGBA"), (size, size),
                                 Image.Resampling.LANCZOS)
            if circle:
                mask = Image.new("L", (size * 4, size * 4), 0)
                ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
                mask = mask.resize((size, size), Image.Resampling.LANCZOS)
                frame.putalpha(ImageChops.multiply(mask, frame.getchannel("A")))
            frames.append((frame, duration))
        return frames or None
    except (OSError, ValueError, EOFError):
        return None


def frame_at(frames, t: int):
    """Khung hình của ảnh động tại thời điểm t (ms), tự lặp lại."""
    if len(frames) == 1:
        return frames[0][0]
    t %= sum(d for _, d in frames)
    for image, duration in frames:
        if t < duration:
            return image
        t -= duration
    return frames[-1][0]


def loop_ms(frames) -> int:
    return sum(d for _, d in frames) if frames and len(frames) > 1 else 0


def glass(card: Image.Image, frosted: Image.Image, box, radius: int = 40):
    """Khung kính: nhòe banner phía sau + viền trắng mờ."""
    card.paste(frosted, (0, 0), rounded(box, radius))
    edge = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(edge).rounded_rectangle(box, radius, outline=(255, 255, 255, 170), width=3)
    card.alpha_composite(edge)


def build_base(style: dict, banner: bytes | None, name: str):
    """Phần đứng yên của card: nền, khung kính, chữ, khung thông tin, viền, bo góc."""
    accent, top, bottom, ink = style["palette"]
    card = make_background(banner, top, bottom)

    frosted = card.filter(ImageFilter.GaussianBlur(9))
    frosted.alpha_composite(Image.new("RGBA", (W, H), (150, 165, 220, 55)))
    glass(card, frosted, PANEL)

    # Khung thông tin: nằm ngay trên khung tên, cao theo số dòng
    info = style["info"]
    if info:
        box = (32, 244 - (26 + 38 * len(info)), 548, 244)
        glass(card, frosted, box, 30)
    d = ImageDraw.Draw(card)
    for n, (label, value) in enumerate(info):
        y = box[1] + 13 + 38 * n + 19
        label, label_font = fit_text(label, 22, 190, True, 16)
        d.text((58, y), label, font=label_font, fill=accent, anchor="lm")
        room = 464 - label_font.getlength(label) - 24
        value, value_font = fit_text(value, 22, room, False, 16)
        d.text((522, y), value, font=value_font, fill="white", anchor="rm")

    if style["ring"] != "rainbow":  # viền avatar: màu theme hoặc trắng
        d.ellipse((CX - 104, CY - 104, CX + 104, CY + 104),
                  fill=accent if style["ring"] == "theme" else "white")

    if style["heading"]:
        d.text((62, 295), style["heading"], font=font(25, True), fill=accent, anchor="lm")
    text, f = fit_text(clean(name) or name, 48, 456)
    d.text((62, 345), text, font=f, fill="white", anchor="lm")
    if style["subtitle"]:
        text, f = fit_text(style["subtitle"], 25, 456, False)
        d.text((62, 396), text, font=f, fill="#dfe4ff", anchor="lm")

    d.rounded_rectangle((0, 0, W - 1, H - 1), 48, outline=accent, width=12)
    d.rounded_rectangle((12, 12, W - 13, H - 13), 37, outline="white", width=3)
    card.putalpha(rounded((0, 0, W, H), 48))
    return card, accent


# Màu vòng quanh avatar (xoay liên tục) và màu trang trí; đổi tùy thích
RING_COLORS = ("#ff8fb8", "#ffc46b", "#fff08a", "#8de8b0", "#7cd4ff", "#b59cff")
RING_OUT, RING_IN = 107, 96


def ring_art(accent: str) -> tuple[Image.Image, Image.Image]:
    """(ảnh dải màu hình nón, mask vòng tròn). Xoay ảnh dải màu = vòng đổi màu chạy quanh."""
    size = RING_OUT * 2
    palette = [ImageColor.getrgb(c) for c in (accent,) + RING_COLORS]
    cone = Image.new("RGBA", (size, size))
    pixels = cone.load()
    for y in range(size):
        for x in range(size):
            turn = (math.atan2(y - RING_OUT, x - RING_OUT) / (2 * math.pi)) % 1 * len(palette)
            i = int(turn)
            a, b, k = palette[i], palette[(i + 1) % len(palette)], turn - i
            pixels[x, y] = (*[round(a[n] + (b[n] - a[n]) * k) for n in range(3)], 255)
    mask = Image.new("L", (size * 4, size * 4), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    inner = (RING_OUT - RING_IN) * 4
    d.ellipse((inner, inner, size * 4 - 1 - inner, size * 4 - 1 - inner), fill=0)
    return cone, mask.resize((size, size), Image.Resampling.LANCZOS)


# (x, y, cỡ, pha) - lấp lánh nhấp nháy lệch pha nhau
SPARKLES = ((578, 262, 11, 0.0), (862, 396, 13, 0.33), (520, 262, 10, 0.66),
            (640, 120, 9, 0.15), (808, 112, 8, 0.5), (96, 150, 10, 0.8),
            (430, 110, 7, 0.4), (870, 262, 7, 0.9))
# (x, y, cỡ, pha) - tim nhấp nhô
HEARTS = ((588, 404, 11, 0.0), (852, 190, 14, 0.5))


def wave(phase: float, cycles: int = 1) -> float:
    """Dao động 0 -> 1 -> 0, lặp liền mạch sau mỗi vòng gif."""
    return 0.5 - 0.5 * math.cos(2 * math.pi * (phase * cycles))


def draw_motion(card: Image.Image, accent: str, phase: float, colorful: bool):
    d = ImageDraw.Draw(card)
    colors = ("white",) + (RING_COLORS if colorful else ())
    for n, (x, y, size, offset) in enumerate(SPARKLES):
        scale = 0.3 + 0.7 * wave((phase + offset) % 1, 2)
        sparkle(d, x, y, max(2, round(size * scale)), colors[n % len(colors)])
    for n, (x, y, size, offset) in enumerate(HEARTS):
        beat = wave((phase + offset) % 1, 2)
        color = accent
        heart(d, x, y - round(5 * beat), size * (0.9 + 0.2 * beat), color)


def shine(card: Image.Image, phase: float):
    """Vệt sáng lướt qua khung kính ở nửa đầu mỗi vòng."""
    if phase > 0.55:
        return
    x0, y0, x1, y1 = PANEL
    w, h = x1 - x0, y1 - y0
    pos = -80 + (w + 160) * phase / 0.55
    band = Image.new("L", (w, h), 0)
    ImageDraw.Draw(band).polygon(
        [(pos, 0), (pos + 46, 0), (pos + 6, h), (pos - 40, h)], fill=95)
    band = band.filter(ImageFilter.GaussianBlur(5))
    band = ImageChops.multiply(band, SHINE_MASKS.setdefault(
        PANEL, rounded(PANEL, 40).crop(PANEL)))
    card.paste(Image.new("RGBA", (w, h), (255, 255, 255, 255)), (x0, y0), band)


SHINE_MASKS: dict = {}


def encode_gif(frames: list, duration: int) -> bytes:
    """Gộp khung hình thành GIF, dùng chung 1 bảng màu cho nhỏ và đỡ nhấp nháy."""
    sample = frames[0].convert("RGB")
    palette = sample.quantize(255, method=Image.Quantize.FASTOCTREE)
    out = []
    for frame in frames:
        q = frame.convert("RGB").quantize(palette=palette, dither=Image.Dither.NONE)
        q.paste(255, mask=frame.getchannel("A").point(lambda a: 255 if a < 128 else 0))
        out.append(q)
    buffer = io.BytesIO()
    out[0].save(buffer, "GIF", save_all=True, append_images=out[1:], duration=duration,
                loop=0, disposal=2, transparency=255, optimize=False)
    return buffer.getvalue()


def render_card(style: dict, avatar: bytes | None, name: str, banner: bytes | None,
                decoration: bytes | None = None) -> io.BytesIO:
    """Vẽ card welcome dạng GIF theo style (màu, viền, chữ, khung thông tin, có động hay không)."""
    base, accent = build_base(style, banner, name)
    colorful = style["ring"] == "rainbow"

    face = load_frames(avatar, AVATAR_SIZE, circle=True)
    if face is None:
        placeholder = Image.new("RGBA", (256, 256), accent)
        face = load_frames(_png(placeholder), AVATAR_SIZE, circle=True)
    frame_art = load_frames(decoration, FRAME_SIZE)

    animated = style["animated"]
    cone, ring_mask = ring_art(accent) if colorful else (None, None)
    total = max(MIN_LOOP_MS, min(MAX_LOOP_MS, max(loop_ms(face), loop_ms(frame_art))))
    count_frames = min(MAX_FRAMES, total // 70) if animated else 1
    while True:
        step = total / count_frames
        frames = []
        for i in range(count_frames):
            t = round(i * step)
            card = base.copy()
            if colorful:
                ring = cone.rotate(-360 * i / count_frames, Image.Resampling.BICUBIC)
                ring.putalpha(ring_mask)  # vòng màu xoay quanh avatar
                card.alpha_composite(ring, (CX - RING_OUT, CY - RING_OUT))
            card.alpha_composite(frame_at(face, t), (CX - AVATAR_SIZE // 2, CY - AVATAR_SIZE // 2))
            if frame_art:
                card.alpha_composite(frame_at(frame_art, t),
                                     (CX - FRAME_SIZE // 2, CY - FRAME_SIZE // 2))
            phase = i / count_frames if animated else 0.25  # ảnh tĩnh: lấp lánh đang sáng
            if animated:
                shine(card, phase)
            draw_motion(card, accent, phase, colorful)
            frames.append(card)
        data = encode_gif(frames, round(step))
        if len(data) <= MAX_GIF_BYTES or count_frames <= 12:
            return io.BytesIO(data)
        count_frames = max(12, count_frames * 2 // 3)  # file quá nặng: bớt khung hình


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def default_config() -> dict:
    return {"channel": None, "theme": "hong", "color": None, "title": None, "message": None,
            "footer": None, "time": True, "card_title": None, "card_subtitle": None,
            "info": [list(line) for line in DEFAULT_INFO], "ring": "theme", "animated": True}


def full_config(conf: dict | None) -> dict:
    """Config đã lưu từ bản cũ thiếu khóa mới thì bù bằng mặc định."""
    return {**default_config(), **(conf or {})}


def text_of(conf: dict, key: str) -> str:
    """None = dùng mặc định, chuỗi rỗng = ẩn."""
    value = conf.get(key)
    return DEFAULTS[key] if value is None else value


def palette_of(conf: dict) -> tuple[str, str, str, str]:
    """(màu chính, nền trên, nền dưới, màu chữ) - màu hex tự chọn ưu tiên hơn theme."""
    custom = conf.get("color")
    if custom:
        rgb = ImageColor.getrgb(custom)

        def mix(target: int, k: float) -> str:
            return "#%02x%02x%02x" % tuple(round(c + (target - c) * k) for c in rgb)
        return custom, mix(255, 0.85), mix(255, 0.6), mix(0, 0.6)
    return THEMES.get(conf.get("theme"), THEMES["hong"])


def accent_of(conf: dict) -> discord.Colour:
    return discord.Colour.from_str(palette_of(conf)[0])


def color_label(conf: dict) -> str:
    if conf.get("color"):
        return f"🎨 Custom {conf['color']}"
    name, emoji = THEME_NAMES.get(conf.get("theme"), THEME_NAMES["hong"])
    return f"{emoji} {name}"


def welcome_view(conf: dict, items: list, note: str | None = None) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView(timeout=None)
    if note:
        view.add_item(discord.ui.TextDisplay(note))
    view.add_item(discord.ui.Container(*items, accent_colour=accent_of(conf)))
    return view


def notice(text: str) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView()
    view.add_item(discord.ui.Container(discord.ui.TextDisplay(text)))
    return view


def fill_variables(text: str, variables: dict, limit: int) -> str:
    """Thay một lượt; biến gõ sai thì giữ nguyên."""
    return re.sub(r"\{([a-z_.]+)\}", lambda m: variables.get(m[1], m[0]), text)[:limit]


def age_text(moment) -> str:
    days = (discord.utils.utcnow() - moment).days
    years, months = days // 365, days % 365 // 30
    parts = [f"{n} {unit}{'s' if n != 1 else ''}"
             for n, unit in ((years, "year"), (months, "month")) if n]
    return ", ".join(parts) or f"{days} day{'s' if days != 1 else ''}"


def short_date(moment) -> str:
    return f"{moment:%b} {moment.day}, {moment.year}" if moment else "Unknown"


class TextModal(discord.ui.Modal):
    """Edit the title / description / footer."""

    def __init__(self, dash: "Dashboard", key: str, label: str, limit: int, long: bool = False):
        super().__init__(title=f"Edit {label.lower()}")
        self.dash, self.key = dash, key
        self.field = discord.ui.TextInput(
            style=discord.TextStyle.paragraph if long else discord.TextStyle.short,
            default=text_of(dash.conf, key)[:limit], max_length=limit, required=False)
        self.add_item(discord.ui.Label(
            text=label, description="Leave empty to hide. You can use {user}, {server.name}...",
            component=self.field))

    async def on_submit(self, interaction: discord.Interaction):
        value = self.field.value.strip()
        if self.key == "message" and not value:
            value = None  # description left empty goes back to the default
        self.dash.conf[self.key] = value
        await self.dash.refresh(interaction)


class CardTextModal(discord.ui.Modal, title="Edit card text"):
    """The two lines of text on the card image."""

    def __init__(self, dash: "Dashboard"):
        super().__init__()
        self.dash = dash
        self.heading = discord.ui.TextInput(
            default=text_of(dash.conf, "card_title")[:40], max_length=40, required=False)
        self.subtitle = discord.ui.TextInput(
            default=text_of(dash.conf, "card_subtitle")[:80], max_length=80, required=False)
        self.add_item(discord.ui.Label(
            text="Heading (above the name)", description="Leave empty to hide.",
            component=self.heading))
        self.add_item(discord.ui.Label(
            text="Subtitle (below the name)", description="Variables work here too.",
            component=self.subtitle))

    async def on_submit(self, interaction: discord.Interaction):
        self.dash.conf["card_title"] = self.heading.value.strip()
        self.dash.conf["card_subtitle"] = self.subtitle.value.strip()
        await self.dash.refresh(interaction)


class ColorModal(discord.ui.Modal, title="Choose color"):
    def __init__(self, dash: "Dashboard"):
        super().__init__()
        self.dash = dash
        self.select = discord.ui.Select(options=[
            discord.SelectOption(label=name, value=key, emoji=emoji,
                                 default=key == dash.conf["theme"])
            for key, (name, emoji) in THEME_NAMES.items()])
        self.hex = discord.ui.TextInput(
            placeholder="#ff66aa", max_length=7, required=False,
            default=dash.conf.get("color") or "")
        self.add_item(discord.ui.Label(text="Card color, border and avatar ring",
                                       component=self.select))
        self.add_item(discord.ui.Label(
            text="Custom color (hex)", description="Optional. Overrides the color above.",
            component=self.hex))

    async def on_submit(self, interaction: discord.Interaction):
        self.dash.conf["theme"] = self.select.values[0]
        value = self.hex.value.strip()
        if not value:
            self.dash.conf["color"] = None
        elif re.fullmatch(r"#?[0-9a-fA-F]{6}", value):
            self.dash.conf["color"] = "#" + value.lstrip("#").lower()
        else:
            return await self.dash.refresh(
                interaction, "⚠️ That hex color is not valid, use something like `#ff66aa`.")
        await self.dash.refresh(interaction)


class StyleModal(discord.ui.Modal, title="Card style"):
    def __init__(self, dash: "Dashboard"):
        super().__init__()
        self.dash = dash
        self.ring = discord.ui.Select(options=[
            discord.SelectOption(label=name, value=key, default=key == dash.conf["ring"])
            for key, name in RING_NAMES.items()])
        self.motion = discord.ui.Select(options=[
            discord.SelectOption(label="On (GIF)", value="on", default=dash.conf["animated"]),
            discord.SelectOption(label="Off (still image)", value="off",
                                 default=not dash.conf["animated"])])
        self.add_item(discord.ui.Label(text="Avatar ring", component=self.ring))
        self.add_item(discord.ui.Label(text="Animation", component=self.motion))

    async def on_submit(self, interaction: discord.Interaction):
        self.dash.conf["ring"] = self.ring.values[0]
        self.dash.conf["animated"] = self.motion.values[0] == "on"
        await self.dash.refresh(interaction)


class AddInfoModal(discord.ui.Modal, title="Add info line"):
    def __init__(self, dash: "Dashboard"):
        super().__init__()
        self.dash = dash
        self.label = discord.ui.TextInput(placeholder="Rules", max_length=24)
        self.value = discord.ui.TextInput(placeholder="Read #rules first", max_length=60)
        self.add_item(discord.ui.Label(text="Label", component=self.label))
        self.add_item(discord.ui.Label(
            text="Value", description="You can use {user.created}, {server.count}...",
            component=self.value))

    async def on_submit(self, interaction: discord.Interaction):
        info = self.dash.conf["info"]
        label, value = self.label.value.strip(), self.value.value.strip()
        if len(info) >= MAX_INFO:
            return await self.dash.refresh(
                interaction, f"⚠️ The info box holds up to {MAX_INFO} lines. Remove one first.")
        if label and value:
            info.append([label, value])
        await self.dash.refresh(interaction)


class RemoveInfoModal(discord.ui.Modal, title="Remove info lines"):
    def __init__(self, dash: "Dashboard"):
        super().__init__()
        self.dash = dash
        self.select = discord.ui.Select(
            min_values=1, max_values=len(dash.conf["info"]),
            options=[discord.SelectOption(label=f"{label}: {value}"[:100], value=str(i))
                     for i, (label, value) in enumerate(dash.conf["info"])])
        self.add_item(discord.ui.Label(text="Lines to remove", component=self.select))

    async def on_submit(self, interaction: discord.Interaction):
        gone = {int(v) for v in self.select.values}
        self.dash.conf["info"] = [line for i, line in enumerate(self.dash.conf["info"])
                                  if i not in gone]
        await self.dash.refresh(interaction)


class Dashboard(discord.ui.LayoutView):
    def __init__(self, cog: "WelcomeCog", author: discord.Member, conf: dict):
        super().__init__(timeout=600)
        self.cog, self.author, self.conf = cog, author, conf
        self.status = "Remember to press **Save** when you are done."
        self.message: Optional[discord.Message] = None
        self.disabled = False

    def button(self, label: str, emoji: str, action,
               style: discord.ButtonStyle = discord.ButtonStyle.secondary) -> discord.ui.Button:
        item = discord.ui.Button(label=label, emoji=emoji, style=style, disabled=self.disabled)
        item.callback = action
        return item

    def opener(self, factory):
        async def action(interaction: discord.Interaction):
            await interaction.response.send_modal(factory())
        return action

    async def remove_info(self, interaction: discord.Interaction):
        if not self.conf["info"]:
            return await interaction.response.send_message(
                "The info box has no lines yet.", ephemeral=True)
        await interaction.response.send_modal(RemoveInfoModal(self))

    async def show_variables(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            view=self.cog.variables_view(self.author), ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none())

    async def build(self) -> discord.File:
        """Rebuild both containers and return the card image for the preview."""
        items, file = await self.cog.compose(self.author, self.conf)
        guild = self.author.guild
        channel = guild.get_channel(self.conf["channel"]) if self.conf["channel"] else None

        select = discord.ui.ChannelSelect(
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
            placeholder="Choose the welcome channel...", disabled=self.disabled,
            default_values=[channel] if channel else [])

        async def pick_channel(interaction: discord.Interaction):
            self.conf["channel"] = select.values[0].id
            await self.refresh(interaction)

        select.callback = pick_channel

        control = discord.ui.Container(
            discord.ui.TextDisplay(
                f"## 💕 Welcome Dashboard\n"
                f"Channel: {channel.mention if channel else '*not set*'} · "
                f"Color: {color_label(self.conf)} · "
                f"Time: {'on' if self.conf['time'] else 'off'}\n"
                f"Info lines: {len(self.conf['info'])}/{MAX_INFO} · "
                f"Ring: {RING_NAMES[self.conf['ring']]} · "
                f"Animation: {'on' if self.conf['animated'] else 'off'}"),
            discord.ui.ActionRow(
                self.button("Title", "✏️", self.opener(
                    lambda: TextModal(self, "title", "Title", 200))),
                self.button("Description", "📝", self.opener(
                    lambda: TextModal(self, "message", "Description", 1500, long=True))),
                self.button("Footer", "🔖", self.opener(
                    lambda: TextModal(self, "footer", "Footer", 200))),
                self.button("Color", "🎨", self.opener(lambda: ColorModal(self))),
                self.button("Time", "🕒", self.toggle_time),
            ),
            discord.ui.ActionRow(
                self.button("Card text", "🖼️", self.opener(lambda: CardTextModal(self))),
                self.button("Add info", "➕", self.opener(lambda: AddInfoModal(self))),
                self.button("Remove info", "➖", self.remove_info),
                self.button("Style", "✨", self.opener(lambda: StyleModal(self))),
                self.button("Variables", "🔤", self.show_variables),
            ),
            discord.ui.ActionRow(select),
            discord.ui.ActionRow(
                self.button("Save", "💾", self.save, discord.ButtonStyle.success),
                self.button("Test", "📨", self.send_test, discord.ButtonStyle.primary),
                self.button("Reset", "♻️", self.reset, discord.ButtonStyle.danger),
            ),
            discord.ui.TextDisplay(f"{self.status}\n{VARIABLES_HELP}"),
            accent_colour=accent_of(self.conf))

        self.clear_items()
        self.add_item(control)
        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay("-# 👀 PREVIEW"), *items,
            accent_colour=accent_of(self.conf)))
        return file

    async def refresh(self, interaction: discord.Interaction,
                      status: str = "⚠️ You have **unsaved** changes."):
        self.status = status
        await interaction.response.defer()  # drawing the image can take over 3 seconds
        file = await self.build()
        await interaction.edit_original_response(
            view=self, attachments=[file], allowed_mentions=discord.AllowedMentions.none())

    async def toggle_time(self, interaction: discord.Interaction):
        self.conf["time"] = not self.conf["time"]
        await self.refresh(interaction)

    async def reset(self, interaction: discord.Interaction):
        self.conf.update(default_config(), channel=self.conf["channel"])
        await self.refresh(interaction, "♻️ Back to the default look, press **Save** to apply.")

    async def save(self, interaction: discord.Interaction):
        guild = self.author.guild
        channel = guild.get_channel(self.conf["channel"]) if self.conf["channel"] else None
        if channel is None:
            return await interaction.response.send_message(
                "Please choose a channel first.", ephemeral=True)
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.send_messages and perms.attach_files):
            return await interaction.response.send_message(
                f"I am missing permission to view, send messages or attach files in "
                f"{channel.mention}.", ephemeral=True)
        self.cog.config[str(guild.id)] = dict(self.conf)
        self.cog.save()
        await self.refresh(interaction, f"✅ Saved, welcome messages will be sent in {channel.mention}.")

    async def send_test(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        items, file = await self.cog.compose(self.author, self.conf)
        await interaction.followup.send(
            view=welcome_view(self.conf, items), file=file, ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author.id:
            await interaction.response.send_message(
                "This panel belongs to someone else.", ephemeral=True)
            return False
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                "You need the Manage Server permission.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        if not self.message:
            return
        self.disabled = True
        self.status = "⌛ Timed out, run the setup command again."
        try:
            file = await self.build()
            await self.message.edit(view=self, attachments=[file])
        except discord.HTTPException:
            pass


class VariablesView(discord.ui.LayoutView):
    """Variable list with a button per page, filled with the asker's own details."""

    def __init__(self, author: discord.Member, values: dict, page: str = "User"):
        super().__init__(timeout=300)
        self.author, self.values, self.page = author, values, page
        self.render()

    def render(self):
        lines = [f"`{name}` → {self.values[name.strip('{}')]}\n-# {text}"
                 for name, text in VARIABLE_GROUPS[self.page]]

        def switch(page: str):
            async def action(interaction: discord.Interaction):
                self.page = page
                self.render()
                await interaction.response.edit_message(
                    view=self, allowed_mentions=discord.AllowedMentions.none())
            return action

        buttons = []
        for name in VARIABLE_GROUPS:
            button = discord.ui.Button(
                label=name, style=discord.ButtonStyle.primary if name == self.page
                else discord.ButtonStyle.secondary, disabled=name == self.page)
            button.callback = switch(name)
            buttons.append(button)
        self.clear_items()
        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay(
                f"## 🔤 Welcome variables · {self.page}\n"
                "Use them in the title, description, footer, card text and info lines. "
                "Examples are filled in with your own details.\n\n" + "\n".join(lines)),
            discord.ui.Separator(),
            discord.ui.TextDisplay(
                "-# On the card image, mentions become plain names and dates become plain "
                "text like `Dec 16, 2026`. A mistyped variable stays as it is."),
            discord.ui.ActionRow(*buttons)))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author.id:
            await interaction.response.send_message(
                "This list belongs to someone else, run the command yourself.", ephemeral=True)
            return False
        return True


class WelcomeCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        try:
            with open(DATA_FILE, encoding="utf-8") as file:
                self.config: dict = json.load(file)
        except FileNotFoundError:
            self.config = {}
        self.banner: bytes | None = None
        self.session: aiohttp.ClientSession | None = None

    async def cog_unload(self):
        if self.session:
            await self.session.close()

    async def fetch_bytes(self, url: str) -> bytes | None:
        try:
            async with self.session.get(url) as resp:
                return await resp.read() if resp.status == 200 else None
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return None

    async def load_banner(self):
        """Prefer welcome_banner.png next to the cog, otherwise download it from the link."""
        local = os.path.join(HERE, "welcome_banner.png")
        if os.path.exists(local):
            with open(local, "rb") as file:
                self.banner = file.read()
            return
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),
                                             headers={"User-Agent": "Mozilla/5.0"}) as session:
                async with session.get(BANNER_URL) as resp:
                    resp.raise_for_status()
                    self.banner = await resp.read()
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            print(f"[welcome] Could not download the banner: {e}")

    async def cog_load(self):
        """Load the banner, and download the Mali font into fonts/ if it is missing."""
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),
                                             headers={"User-Agent": "Mozilla/5.0"})
        await self.load_banner()
        missing = [n for n in ("Mali-Medium.ttf", "Mali-Bold.ttf")
                   if not os.path.exists(os.path.join(FONT_DIR, n))]
        if not missing:
            return
        os.makedirs(FONT_DIR, exist_ok=True)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            for name in missing:
                try:
                    async with session.get(FONT_URL.format(name)) as resp:
                        resp.raise_for_status()
                        data = await resp.read()
                    with open(os.path.join(FONT_DIR, name), "wb") as file:
                        file.write(data)
                except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                    print(f"[welcome] Could not download {name}: {e}")

    def save(self):
        with open(DATA_FILE + ".tmp", "w", encoding="utf-8") as file:
            json.dump(self.config, file, ensure_ascii=False, indent=2)
        os.replace(DATA_FILE + ".tmp", DATA_FILE)

    @staticmethod
    def variables(member: discord.Member, count: int, plain: bool) -> dict:
        """Biến dùng trong chữ. plain=True cho card ảnh: không mention, ngày dạng chữ thường."""
        guild = member.guild
        esc = (lambda text: text) if plain else discord.utils.escape_markdown

        def stamp(moment) -> str:
            if moment is None:
                return "Unknown" if plain else "just now"
            return short_date(moment) if plain else discord.utils.format_dt(moment, "R")

        owner_member = guild.get_member(guild.owner_id)
        owner_name = owner_member.display_name if owner_member else "the owner"
        owner = esc(owner_name) if plain else f"<@{guild.owner_id}>"
        bots = sum(m.bot for m in guild.members)
        top = member.top_role
        top_role = "None" if top.is_default() else (top.name if plain else top.mention)
        ordered = sorted((m for m in guild.members if m.joined_at), key=lambda m: m.joined_at)
        position = next((i for i, m in enumerate(ordered, 1) if m.id == member.id), count)
        user = member.display_name if plain else member.mention
        return {
            "user": user,
            "user.mention": user,
            "user.name": esc(member.name),
            "user.display_name": esc(member.display_name),
            "user.nick": esc(member.nick) if member.nick else "None",
            "user.id": str(member.id),
            "user.created": stamp(member.created_at),
            "user.joined": stamp(member.joined_at),
            "user.age": age_text(member.created_at),
            "user.join_position": f"{position:,}",
            "user.top_role": top_role,
            "user.roles": str(max(len(member.roles) - 1, 0)),
            "user.bot": "Yes" if member.bot else "No",
            "user.avatar": member.display_avatar.url,
            "server": esc(guild.name),
            "server.name": esc(guild.name),
            "server.id": str(guild.id),
            "server.description": esc(guild.description) if guild.description else "None",
            "server.count": f"{count:,}",
            "server.humans": f"{max(count - bots, 0):,}",
            "server.bots": f"{bots:,}",
            "server.owner": owner,
            "server.owner.name": esc(owner_name),
            "server.owner.id": str(guild.owner_id),
            "server.created": stamp(guild.created_at),
            "server.boosts": str(guild.premium_subscription_count or 0),
            "server.boost_level": str(guild.premium_tier),
            "server.text_channels": str(len(guild.text_channels)),
            "server.voice_channels": str(len(guild.voice_channels)),
            "server.roles": str(max(len(guild.roles) - 1, 0)),
            "server.emojis": str(len(guild.emojis)),
            "server.verification": str(guild.verification_level).replace("_", " ").title(),
            "server.icon": guild.icon.url if guild.icon else "None",
            "name": esc(member.display_name),  # old variable name
            "count": f"{count:,}",
        }

    def variables_view(self, member: discord.Member) -> "VariablesView":
        count = member.guild.member_count or len(member.guild.members)
        return VariablesView(member, self.variables(member, count, plain=False))

    async def compose(self, member: discord.Member, conf: dict):
        """Return (the welcome message components, the card image file)."""
        conf = full_config(conf)
        # Animated avatar: take the gif so the card moves with it
        try:
            shown = member.display_avatar
            avatar = await (shown.replace(size=256, format="gif") if shown.is_animated()
                            else shown.replace(size=256, static_format="png")).read()
        except discord.HTTPException:
            avatar = None
        asset = (getattr(member, "display_avatar_decoration", None)
                 or member.avatar_decoration)
        decoration = None
        if asset:
            # passthrough=true makes Discord return the animated (apng) frame
            base_url = asset.url.split("?")[0]
            for size in (256, 96):
                decoration = await self.fetch_bytes(f"{base_url}?size={size}&passthrough=true")
                if decoration:
                    break
            if decoration is None:
                try:
                    decoration = await asset.read()
                except discord.HTTPException:
                    pass
        count = member.guild.member_count or len(member.guild.members)
        if not self.banner:
            await self.load_banner()

        plain = self.variables(member, count, plain=True)
        info = []
        for label, value in conf["info"][:MAX_INFO]:
            label = clean(fill_variables(label, plain, 24))
            value = clean(fill_variables(value, plain, 60))
            if label and value:
                info.append((label, value))
        style = {
            "palette": palette_of(conf),
            "ring": conf["ring"] if conf["ring"] in RING_NAMES else "theme",
            "animated": bool(conf["animated"]),
            "heading": clean(fill_variables(text_of(conf, "card_title"), plain, 40)),
            "subtitle": clean(fill_variables(text_of(conf, "card_subtitle"), plain, 80)),
            "info": info,
        }
        image = await asyncio.to_thread(
            render_card, style, avatar, member.display_name, self.banner, decoration)

        rich = self.variables(member, count, plain=False)
        title = fill_variables(text_of(conf, "title"), rich, 250)
        message = fill_variables(text_of(conf, "message"), rich, 2200)
        footer = fill_variables(text_of(conf, "footer"), rich, 250)
        items = []
        if title:
            items.append(discord.ui.TextDisplay(f"## {title}"))
        if message:
            items.append(discord.ui.TextDisplay(message))
        items.append(discord.ui.MediaGallery(
            discord.MediaGalleryItem("attachment://welcome.gif")))
        if conf.get("time", True):
            now = discord.utils.format_dt(discord.utils.utcnow(), "f")
            footer = f"{footer} • {now}" if footer else now
        if footer:  # every line needs -# to become small text
            items += [discord.ui.Separator(), discord.ui.TextDisplay(
                "\n".join(f"-# {line}" for line in footer.splitlines() if line.strip()) or footer)]
        return items, discord.File(image, filename="welcome.gif")

    @commands.hybrid_group(name="welcome", description="Set up the welcome message for new members",
                           invoke_without_command=True)
    @app_commands.default_permissions(manage_guild=True)
    @commands.guild_only()
    async def welcome(self, ctx: commands.Context):
        p = ctx.clean_prefix
        await ctx.send(view=notice(
            f"## 💕 Welcome\n`{p}welcome setup [#channel]` open the dashboard\n"
            f"`{p}welcome test [@member]`\n`{p}welcome variables`\n`{p}welcome remove`"))

    @welcome.command(name="variables", aliases=["vars", "var"],
                     description="Show every variable you can use in welcome text")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def variables_welcome(self, ctx: commands.Context):
        await ctx.send(view=self.variables_view(ctx.author),
                       allowed_mentions=discord.AllowedMentions.none())

    @welcome.command(name="setup", description="Open the welcome dashboard")
    @app_commands.describe(channel="Channel for the welcome message (you can also pick it in the dashboard)")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def setup_welcome(self, ctx: commands.Context,
                            channel: Optional[discord.TextChannel] = None):
        await ctx.defer()
        conf = full_config(self.config.get(str(ctx.guild.id)))
        if channel:
            conf["channel"] = channel.id
        dash = Dashboard(self, ctx.author, conf)
        file = await dash.build()
        dash.message = await ctx.send(
            view=dash, file=file, allowed_mentions=discord.AllowedMentions.none())

    @welcome.command(name="test", description="Preview the welcome message in this channel")
    @app_commands.describe(member="Who to preview with (leave empty for yourself)")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def test_welcome(self, ctx: commands.Context,
                           member: Optional[discord.Member] = None):
        conf = self.config.get(str(ctx.guild.id))
        note = "-# Preview~"
        if not conf:  # not set up yet: preview the default look
            conf = default_config()
            note = "-# Preview of the default look (this server is not set up yet)"
        await ctx.defer()
        items, file = await self.compose(member or ctx.author, conf)
        await ctx.send(view=welcome_view(full_config(conf), items, note), file=file,
                       allowed_mentions=discord.AllowedMentions.none())

    @welcome.command(name="remove", description="Turn the welcome message off")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def remove_welcome(self, ctx: commands.Context):
        if self.config.pop(str(ctx.guild.id), None) is None:
            return await ctx.send(view=notice("The welcome message is not enabled in this server."))
        self.save()
        await ctx.send(view=notice("🗑️ Welcome message turned off."))

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        conf = self.config.get(str(member.guild.id))
        if not conf or member.bot:
            return
        channel = member.guild.get_channel(conf["channel"])
        if channel is None:
            return
        items, file = await self.compose(member, conf)
        try:
            # only ping the new member, block @everyone, roles and the owner
            await channel.send(
                view=welcome_view(full_config(conf), items), file=file,
                allowed_mentions=discord.AllowedMentions(
                    everyone=False, roles=False, users=[member]))
        except discord.HTTPException as e:
            print(f"[welcome] Failed to send in server {member.guild.id}: {e}")

    async def cog_command_error(self, ctx: commands.Context, error: commands.CommandError):
        if isinstance(error, commands.MissingPermissions):
            text = "You need the Manage Server permission to use this command."
        elif isinstance(error, (commands.MissingRequiredArgument, commands.BadArgument)):
            text = f"Usage: `{ctx.clean_prefix}welcome setup [#channel]`"
        elif isinstance(error, commands.NoPrivateMessage):
            text = "This command only works in a server."
        else:
            print(f"[welcome] {error!r}")
            text = "Something went wrong, please try again later."
        await ctx.send(view=notice(text), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(WelcomeCog(bot))
