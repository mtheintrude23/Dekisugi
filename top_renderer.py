"""
Vẽ card bảng xếp hạng ZenCash phong cách cute (tông xanh mát), xuất GIF động lặp vô hạn.
Nền ngẫu nhiên trong BACKGROUNDS, hiệu ứng ngẫu nhiên mỗi lần gọi lệnh.
Cần: pip install -U "Pillow>=10.1" aiohttp
"""
import asyncio
import io
import math
import os
import random
from datetime import datetime, timezone

import aiohttp
import discord
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

W = 885
# (ACCENT, INK, SOFT): viền/điểm nhấn, chữ chính, chữ phụ. Mỗi lần vẽ chọn 1 bộ.
THEMES = [
    ("#4aa8e0", "#1f3a5f", "#5b7a9d"),  # xanh dương
    ("#22b8b0", "#134e4a", "#4d7c78"),  # ngọc lam
    ("#3fbf7f", "#14532d", "#55806a"),  # xanh lá bạc hà
    ("#8b7cf6", "#2e2a6b", "#6d69a3"),  # tím oải hương
    ("#f28c38", "#5c2e0e", "#96684a"),  # cam nắng
    ("#d9a514", "#4a3805", "#85703a"),  # vàng mật ong
    ("#5b6ee1", "#1e2461", "#5f679c"),  # xanh chàm
]
FRAMES, FRAME_MS = 24, 80  # tăng FRAMES: mượt hơn nhưng file nặng hơn
EFFECTS = ("bubbles", "sparkles", "snow", "sunshine", "meteor", "fireflies",
           "confetti", "balloons", "fireworks")
PARTY = ["#ffd54a", "#4fd1c5", "#7ee081", "#ff9f43", "#6cc4ff", "#b39dff"]
GOLD, SILVER, BRONZE = "#f5b83d", "#aab4c3", "#d78f5c"
RANK_COLORS = [GOLD, SILVER, BRONZE]
BAR_COLORS = [GOLD, SILVER, BRONZE]

BACKGROUNDS = [
    "https://i.postimg.cc/6yBZ465t/3650449afd186f636a452e0bcdcfdd75.jpg",
    "https://i.postimg.cc/dLJCZQtQ/68e606d2a0ba951c2937e25f9c650324.jpg",
    "https://i.postimg.cc/tY96nRCX/e162caefdb72e1be3f9b74068c8f8791.jpg",
    "https://i.postimg.cc/Xpn5BN7j/edff71c62022b12473b00d08fc0e0c5b.jpg",
]
FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/mali/{}"

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIRS = [os.path.join(HERE, "fonts"), os.path.join(HERE, "..", "fonts"),
             "fonts", "public/fonts"]
FONT_FILES = {
    False: ["Mali-Medium.ttf", "Helvetica.ttf", "arial.ttf", "DejaVuSans.ttf"],
    True: ["Mali-Bold.ttf", "HelveticaBold.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"],
}

_backgrounds: dict[str, bytes] = {}


def font(size: int, bold: bool = False):
    for name in FONT_FILES[bold]:
        for path in [os.path.join(d, name) for d in FONT_DIRS] + [name]:
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default(size)


def _has_font(name: str) -> bool:
    return any(os.path.exists(os.path.join(d, name)) for d in FONT_DIRS)


async def ensure_assets() -> None:
    """Tải font Mali và ảnh nền nếu chưa có (lỗi thì dùng bản dự phòng)."""
    missing = [n for n in ("Mali-Medium.ttf", "Mali-Bold.ttf") if not _has_font(n)]
    if not missing and len(_backgrounds) == len(BACKGROUNDS):
        return
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),
                                     headers={"User-Agent": "Mozilla/5.0"}) as session:
        async def get(url):
            try:
                async with session.get(url) as resp:
                    return await resp.read() if resp.status == 200 else None
            except (aiohttp.ClientError, asyncio.TimeoutError):
                return None

        for name in missing:
            data = await get(FONT_URL.format(name))
            if data:
                os.makedirs(FONT_DIRS[0], exist_ok=True)
                with open(os.path.join(FONT_DIRS[0], name), "wb") as file:
                    file.write(data)
        todo = [u for u in BACKGROUNDS if u not in _backgrounds]
        for url, data in zip(todo, await asyncio.gather(*(get(u) for u in todo))):
            if data:
                _backgrounds[url] = data


def make_background(data: bytes | None, h: int) -> Image.Image:
    card = Image.new("RGBA", (W, h), "#a9d8f5")
    if data:
        try:
            img = Image.open(io.BytesIO(data)).convert("RGBA")
        except OSError:
            return card
        card = ImageOps.fit(img, (W, h), Image.Resampling.LANCZOS)  # cắt giữa, không méo
        card = card.filter(ImageFilter.GaussianBlur(2))
        card.alpha_composite(Image.new("RGBA", (W, h), (30, 80, 140, 60)))  # phủ xanh
    return card


def make_particles(h: int, count: int) -> list:
    return [(random.uniform(0, W), random.uniform(0, h), random.uniform(5, 12),
             random.random(), random.choice((1, 1, 2))) for _ in range(count)]


def draw_sunshine(d: ImageDraw.ImageDraw, size, particles: list, t: float):
    """Tia nắng vàng tỏa từ góc trên trái kèm bụi nắng bay lên."""
    reach = math.hypot(*size)
    for i in range(7):
        angle = i * 0.25 + 0.04 * math.sin(math.tau * t + i)
        alpha = round(38 + 18 * math.sin(math.tau * t + i * 2))
        d.polygon([(0, 0)] + [(reach * math.cos(a), reach * math.sin(a))
                              for a in (angle - 0.05, angle + 0.05)], fill=(255, 214, 90, alpha))
    for radius, alpha in ((170, 35), (115, 60), (65, 120)):
        r = radius + 8 * math.sin(math.tau * t)
        d.ellipse((-r, -r, r, r), fill=(255, 210, 80, alpha))
    for x, y, r, phase, _ in particles[::2]:
        u = (t + phase) % 1
        py = y - (u - 0.5) * 80
        d.ellipse((x - r / 3, py - r / 3, x + r / 3, py + r / 3),
                  fill=(255, 220, 110, round(240 * math.sin(math.pi * u))))


def draw_meteor(d: ImageDraw.ImageDraw, particles: list, t: float):
    """Sao băng vệt dài bay chéo xuống, kèm sao nhỏ lấp lánh."""
    for x, y, r, phase, _ in particles[1::3]:
        a = round(200 * abs(math.sin(math.pi * (t + phase))))
        d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(255, 255, 255, a))
    for x, y, r, phase, _ in particles[::7]:
        u = (t + phase) % 1
        fade = math.sin(math.pi * u)
        hx, hy = x + (0.5 - u) * 360, y + (u - 0.5) * 220
        for k in range(12, 0, -1):  # đuôi: càng xa đầu càng mờ, càng mảnh
            d.line((hx + k * 9, hy - k * 5.5, hx + (k - 1) * 9, hy - (k - 1) * 5.5),
                   fill=(190, 225, 255, round(230 * fade * (1 - k / 13))),
                   width=max(1, round(r / 2 * (1 - k / 13))))
        d.ellipse((hx - r / 3, hy - r / 3, hx + r / 3, hy + r / 3),
                  fill=(255, 250, 220, round(255 * fade)))


def draw_fireworks(d: ImageDraw.ImageDraw, particles: list, t: float):
    """Pháo hoa nổ tỏa tròn rồi mờ dần, mỗi chùm nổ lệch nhịp nhau."""
    for i, (x, y, r, phase, _) in enumerate(particles[::12]):
        u = (t + phase) % 1
        reach = r * 8 * (1 - (1 - u) ** 3)  # bung nhanh rồi chậm lại
        color = PARTY[i % len(PARTY)]
        alpha = round(255 * min(1, u * 8) * (1 - u))
        fill = color + f"{alpha:02x}"
        for k in range(14):
            a = math.tau * k / 14
            px, py = x + reach * math.cos(a), y + reach * math.sin(a) + 30 * u * u
            d.line((px - reach * .25 * math.cos(a), py - reach * .25 * math.sin(a), px, py),
                   fill=fill, width=2)
            d.ellipse((px - 2.5, py - 2.5, px + 2.5, py + 2.5), fill=fill)


def draw_effect(size, particles: list, effect: str, t: float) -> Image.Image:
    """Một khung hiệu ứng, t chạy từ 0 đến 1. Chuyển động khép vòng nên GIF không bị giật."""
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    if effect == "sunshine":
        draw_sunshine(d, size, particles, t)
        return layer
    if effect == "fireworks":
        draw_fireworks(d, particles, t)
        return layer
    if effect == "meteor":
        draw_meteor(d, particles, t)
        return layer
    for x, y, r, phase, speed in particles:
        if effect == "fireflies":
            a = math.tau * (t + phase)
            px, py = x + math.cos(a) * 18, y + math.sin(a * speed) * 14
            glow = abs(math.sin(math.pi * (t * speed + phase)))
            for k, alpha in ((1.3, 40), (0.8, 90), (0.35, 255)):
                d.ellipse((px - r * k, py - r * k, px + r * k, py + r * k),
                          fill=(230, 255, 130, round(alpha * glow)))
            continue
        if effect == "confetti":
            u = (t + phase) % 1
            px = x + math.sin(math.tau * u) * 18
            py = y + (u - 0.5) * 170
            a = math.tau * (u * speed + phase)
            flip = 0.25 + 0.75 * abs(math.cos(a * 2))  # mảnh giấy lật qua lật lại
            ux, uy = math.cos(a) * r, math.sin(a) * r
            vx, vy = -uy * 0.5 * flip, ux * 0.5 * flip
            color = PARTY[int(phase * 997) % len(PARTY)]
            d.polygon([(px + ux + vx, py + uy + vy), (px - ux + vx, py - uy + vy),
                       (px - ux - vx, py - uy - vy), (px + ux - vx, py + uy - vy)],
                      fill=color + f"{round(255 * math.sin(math.pi * u)):02x}")
            continue
        if effect == "balloons":
            if phase > 0.3:  # bóng to nên chỉ dùng một phần số hạt
                continue
            u = (t + phase / 0.3) % 1
            px = x + math.sin(math.tau * u) * 8
            py = y - (u - 0.5) * 180
            alpha = f"{round(240 * math.sin(math.pi * u)):02x}"
            color = PARTY[int(phase * 997) % len(PARTY)] + alpha
            w, hh = r * 1.3, r * 1.7
            d.line((px, py + hh, px + 4, py + hh + 12, px - 2, py + hh + 24),
                   fill="#ffffff" + alpha, width=1)
            d.ellipse((px - w, py - hh, px + w, py + hh), fill=color)
            d.polygon([(px, py + hh - 1), (px - 4, py + hh + 6), (px + 4, py + hh + 6)], fill=color)
            d.ellipse((px - w * .55, py - hh * .6, px - w * .2, py - hh * .15),
                      fill="#ffffff" + alpha)
            continue
        if effect == "sparkles":
            k = abs(math.sin(math.pi * (t * speed + phase)))
            s, q = r * 1.5 * k, r * 0.3 * k
            d.polygon([(x, y - s), (x + q, y - q), (x + s, y), (x + q, y + q),
                       (x, y + s), (x - q, y + q), (x - s, y), (x - q, y - q)],
                      fill=(235, 250, 255, round(255 * k)))
            continue
        # bong bóng bay lên, tuyết rơi xuống: trôi 150px rồi mờ dần, khép vòng mượt
        u = (t + phase) % 1
        fade = math.sin(math.pi * u)
        py = y + (u - 0.5) * 150 * (-1 if effect == "bubbles" else 1)
        px = x + math.sin(math.tau * u) * 10
        if effect == "bubbles":
            d.ellipse((px - r, py - r, px + r, py + r), fill=(190, 232, 255, round(70 * fade)),
                      outline=(235, 250, 255, round(230 * fade)), width=2)
            d.ellipse((px - r * .5, py - r * .5, px - r * .15, py - r * .15),
                      fill=(255, 255, 255, round(255 * fade)))
        else:
            d.ellipse((px - r / 2, py - r / 2, px + r / 2, py + r / 2),
                      fill=(255, 255, 255, round(230 * fade)))
    return layer


def save_gif(frames: list, mask: Image.Image) -> io.BytesIO:
    # 1 bảng màu chung cho mọi khung để không nhấp nháy; màu số 255 dành cho góc trong suốt
    sample = Image.new("RGB", (W, mask.height * 3))
    for i in range(3):
        sample.paste(frames[i * len(frames) // 3], (0, i * mask.height))
    palette = sample.quantize(255, method=Image.Quantize.MEDIANCUT)
    outside = mask.point(lambda a: 255 if a < 128 else 0)
    out = []
    for frame in frames:
        p = frame.quantize(palette=palette, dither=Image.Dither.NONE)
        p.paste(255, (0, 0), outside)
        out.append(p)
    buffer = io.BytesIO()
    out[0].save(buffer, "GIF", save_all=True, append_images=out[1:], duration=FRAME_MS,
                loop=0, transparency=255, disposal=1, optimize=False)
    buffer.seek(0)
    return buffer


def heart(d: ImageDraw.ImageDraw, x: int, y: int, size: int, color: str):
    r = size / 2
    d.ellipse((x - size, y - r, x, y + r), fill=color)
    d.ellipse((x, y - r, x + size, y + r), fill=color)
    d.polygon([(x - size * 0.93, y + r * 0.4), (x + size * 0.93, y + r * 0.4),
               (x, y + size * 1.25)], fill=color)


def circle_avatar(data: bytes | None, size: int, fallback: str, color: str = "#9cc9ea") -> Image.Image:
    img = None
    if data:
        try:
            img = Image.open(io.BytesIO(data)).convert("RGBA").resize(
                (size, size), Image.Resampling.LANCZOS)
        except OSError:
            img = None
    if img is None:
        img = Image.new("RGBA", (size, size), color)
        ImageDraw.Draw(img).text((size / 2, size / 2), (fallback or "?")[0].upper(),
                                 font=font(size // 2, True), fill="white", anchor="mm")
    mask = Image.new("L", (size * 4, size * 4), 0)  # vẽ lớn rồi thu nhỏ cho mịn viền
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    img.putalpha(mask.resize((size, size), Image.Resampling.LANCZOS))
    return img


def fit(text: str, size: int, room: float, bold: bool = True) -> str:
    f = font(size, bold)
    if f.getlength(text) <= room:
        return text
    while text and f.getlength(text + "…") > room:
        text = text[:-1]
    return text + "…"


def crown(d: ImageDraw.ImageDraw, cx: int, y: int):
    pts = [(cx - 24, y + 28), (cx - 26, y + 8), (cx - 12, y + 19), (cx, y),
           (cx + 12, y + 19), (cx + 26, y + 8), (cx + 24, y + 28)]
    d.polygon(pts, fill=GOLD, outline="white", width=3)
    for px, py in ((cx - 26, y + 8), (cx, y), (cx + 26, y + 8)):
        d.ellipse((px - 5, py - 5, px + 5, py + 5), fill="white")


def short_number(n: int) -> str:
    for suffix, div in (("T", 10**12), ("B", 10**9), ("M", 10**6), ("K", 10**3)):
        if n >= div:
            return f"{n / div:,.2f}".rstrip("0").rstrip(".") + suffix
    return f"{n:,}"


def fit_number(n: int, size: int, room: float, min_size: int):
    """Số đầy đủ -> thu nhỏ chữ -> nếu vẫn tràn thì rút gọn (K/M/B/T). Trả về (chữ, cỡ)."""
    for text in (f"{n:,}", short_number(n)):
        s = size
        while s > min_size and font(s, True).getlength(text) > room:
            s -= 1
        if font(s, True).getlength(text) <= room:
            return text, s
    return text, min_size


def tint(color: str, amount: float) -> str:
    """Pha màu với trắng: amount càng lớn càng nhạt."""
    return "#" + "".join(f"{round(int(color[i:i + 2], 16) * (1 - amount) + 255 * amount):02x}"
                         for i in (1, 3, 5))


def render_card(entries: list, note: str, background: bytes | None) -> io.BytesIO:
    """entries: [{rank, name, cash, avatar(bytes|None)}] đã sắp theo hạng.
    Hạng 1 ở giữa (to nhất), hạng 2 bên trái, hạng 3 bên phải, còn lại xếp hàng bên dưới."""
    ACCENT, INK, SOFT = random.choice(THEMES)
    top0, cw_h = 136, 330
    podium = entries[:3]
    rest = entries[3:]
    row_h, gap = 78, 10
    list_top = top0 + cw_h + 24
    h = (list_top + len(rest) * (row_h + gap) + 14) if rest else (top0 + cw_h + 36)

    # hình học từng ô: (x trái, x phải, y trên, y dưới, cỡ avatar)
    geo = {
        1: (292, 592, top0, top0 + cw_h, 130),
        2: (34, 274, top0 + 60, top0 + cw_h, 100),
        3: (610, 851, top0 + 60, top0 + cw_h, 100),
    }

    card = Image.new("RGBA", (W, h), (0, 0, 0, 0))  # lớp chữ và khung, vẽ 1 lần
    glass = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    g = ImageDraw.Draw(glass)
    g.rounded_rectangle((34, 26, W - 34, 112), 43, fill=(240, 249, 255, 232))
    for e in podium:
        x0, x1, y0, y1, _ = geo[e["rank"]]
        g.rounded_rectangle((x0, y0, x1, y1), 40, fill=(240, 249, 255, 232))
    for i in range(len(rest)):
        y = list_top + i * (row_h + gap)
        g.rounded_rectangle((34, y, W - 34, y + row_h), 36, fill=(240, 249, 255, 222))
    card.alpha_composite(glass)
    d = ImageDraw.Draw(card)

    heart(d, 80, 58, 18, ACCENT)
    d.text((112, 71), "top zencash~", font=font(44, True), fill=INK, anchor="lm")
    d.text((W - 66, 56), "các đại gia nè!", font=font(27, True), fill=ACCENT, anchor="rm")
    d.text((W - 66, 89), note, font=font(19), fill=SOFT, anchor="rm")

    # ---- bục podium ----
    for e in podium:
        rank = e["rank"]
        x0, x1, y0, y1, av = geo[rank]
        cx = (x0 + x1) // 2
        medal = RANK_COLORS[rank - 1]
        big = rank == 1
        d.rounded_rectangle((x0, y0, x1, y1), 40, outline=medal, width=6 if big else 4)

        if big:
            crown(d, cx, y0 + 14)
        av_top = y0 + (54 if big else 22)
        ring = 6 if big else 5
        d.ellipse((cx - av // 2 - ring, av_top - ring, cx + av // 2 + ring, av_top + av + ring),
                  fill=medal)
        d.ellipse((cx - av // 2 - 2, av_top - 2, cx + av // 2 + 2, av_top + av + 2),
                  fill="white")
        pic = circle_avatar(e["avatar"], av, e["name"], tint(ACCENT, 0.4))
        card.paste(pic, (cx - av // 2, av_top), pic)

        # huy hiệu hạng đè lên mép dưới avatar
        br = 23 if big else 20
        by = av_top + av + ring
        d.ellipse((cx - br, by - br, cx + br, by + br), fill=medal, outline="white", width=3)
        d.text((cx, by), str(rank), font=font(26 if big else 22, True), fill="white", anchor="mm")

        name_y = by + (46 if big else 40)
        d.text((cx, name_y), fit(e["name"].lower(), 28 if big else 23, x1 - x0 - 36),
               font=font(28 if big else 23, True), fill=INK, anchor="mm")
        cash_text, cash_size = fit_number(e["cash"], 36 if big else 28, x1 - x0 - 36,
                                          22 if big else 17)
        d.text((cx, name_y + (40 if big else 36)), cash_text,
               font=font(cash_size, True), fill=INK, anchor="mm")
        d.text((cx, name_y + (68 if big else 60)), "zencash",
               font=font(18 if big else 16), fill=SOFT, anchor="mm")

    # ---- hạng 4 trở đi ----
    best = max((e["cash"] for e in entries), default=1) or 1
    for i, e in enumerate(rest):
        y = list_top + i * (row_h + gap)
        mid = y + row_h // 2
        d.ellipse((60, mid - 25, 110, mid + 25), fill=tint(ACCENT, 0.75), outline="white", width=3)
        d.text((85, mid), str(e["rank"]), font=font(25, True), fill=ACCENT, anchor="mm")

        d.ellipse((124, mid - 33, 190, mid + 33), fill="white")
        pic = circle_avatar(e["avatar"], 58, e["name"], tint(ACCENT, 0.4))
        card.paste(pic, (128, mid - 29), pic)

        cash, cash_size = fit_number(e["cash"], 29, 300, 18)
        cash_font = font(cash_size, True)
        d.text((W - 66, mid - 9), cash, font=cash_font, fill=INK, anchor="rm")
        d.text((W - 66, mid + 18), "zencash", font=font(17), fill=SOFT, anchor="rm")

        room = W - 66 - cash_font.getlength(cash) - 24 - 212
        d.text((212, mid - 14), fit(e["name"].lower(), 26, room), font=font(26, True),
               fill=INK, anchor="lm")

        bar_w = 270
        d.rounded_rectangle((212, mid + 14, 212 + bar_w, mid + 23), 5, fill=tint(ACCENT, 0.72))
        d.rounded_rectangle((212, mid + 14, 212 + max(10, round(bar_w * e["cash"] / best)),
                             mid + 23), 5, fill=ACCENT)

    d.rounded_rectangle((0, 0, W - 1, h - 1), 44, outline=ACCENT, width=11)
    mask = Image.new("L", (W, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, h - 1), 44, fill=255)

    base = make_background(background, h)
    effect = random.choice(EFFECTS)
    behind = make_particles(h, h // 9)   # nhiều hạt phía sau khung
    front = make_particles(h, h // 100)  # vài hạt bay phía trước
    frames = []
    for i in range(FRAMES):
        t = i / FRAMES
        frame = base.copy()
        frame.alpha_composite(draw_effect((W, h), behind, effect, t))
        frame.alpha_composite(card)
        if effect != "sunshine":
            frame.alpha_composite(draw_effect((W, h), front, effect, t))
        frames.append(frame.convert("RGB"))
    return save_gif(frames, mask)


async def _resolve(bot, guild, uid: int):
    member = guild.get_member(uid) if guild else None
    user = member or bot.get_user(uid)
    if user is None:
        try:
            user = await bot.fetch_user(uid)
        except discord.HTTPException:
            return f"người dùng {uid}", None
    try:
        data = await user.display_avatar.replace(size=128, format="png").read()
    except discord.HTTPException:
        data = None
    return user.display_name, data


async def render_top_image(bot, rows, guild=None, tz=timezone.utc,
                           filename: str = "top.gif") -> discord.File:
    """rows: [(user_id, cash), ...] đã sắp giảm dần."""
    await ensure_assets()
    resolved = await asyncio.gather(*(_resolve(bot, guild, uid) for uid, _ in rows))
    entries = []
    for i, ((uid, cash), (name, avatar)) in enumerate(zip(rows, resolved), 1):
        entries.append({"rank": i, "name": name, "cash": cash, "uid": uid,
                        "avatar": avatar})
    note = f"cập nhật lúc {datetime.now(tz):%H:%M:%S}"
    background = random.choice(list(_backgrounds.values())) if _backgrounds else None
    image = await asyncio.to_thread(render_card, entries, note, background)
    filename = os.path.splitext(filename)[0] + ".gif"
    return discord.File(image, filename=filename)
