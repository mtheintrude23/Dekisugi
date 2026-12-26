"""Lệnh userinfo (hybrid) - vẽ Custom User Card / Custom Bot Card theo discord-arts.

Cần: discord.py >= 2.6, Pillow >= 10.1
Intents: members, presences, message_content (cho lệnh prefix)
"""
import asyncio
import io
import logging
import math
import os
import sqlite3
import time
import unicodedata
from functools import lru_cache
from urllib.parse import quote

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

log = logging.getLogger(__name__)

W, H = 885, 303

# ===== TÙY CHỈNH =====
USER_BORDER = ("#0000ff", "#00fe5a")  # viền gradient của user
BOT_BORDER = ("#ec8686", "#ec8686")   # viền của bot
BOT_BACKGROUND = "https://i.imgur.com/LWcWzlc.png"

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIRS = [os.path.join(HERE, "fonts"), os.path.join(HERE, "..", "fonts"),
             "fonts", "public/fonts"]
FONT_FILES = {
    False: ["Helvetica.ttf", "arial.ttf", "DejaVuSans.ttf"],
    True: ["HelveticaBold.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"],
}

# Gán thêm badge tay (tên lấy trong bảng WIKI_BADGES ở dưới), ví dụ:
# EXTRA_BADGES = {123456789012345678: ["Nitro Badge Opal.png", "Quest Badge.png"]}
EXTRA_BADGES: dict[int, list[str]] = {}
MAX_BADGES = 14

# API mà thư viện discord-arts dùng (bên thứ ba): trả về cả Nitro và các badge
PROFILE_API = "https://discord-arts.asure.dev/v1/user/{}"
PROFILE_HEADERS = {"x-darts-version": "0.7.1"}

BADGE_URL = "https://cdn.discordapp.com/badge-icons/{}.png"
CDN_BADGES = {  # dự phòng khi wiki lỗi
    "Discord-staff.png": "5e74e9b61934fc1f67c65515d1f7e60d",
    "DiscordPartnerBadge.svg": "3f9748e53446a137a052f3454e2de41e",
    "Moderator Programs Alumni.png": "fee1624003e2fee35cb398e125dc479b",
    "Hypesquad Events Badge.png": "bf01d1073931f921909045f3a39fd264",
    "Hypesquad bravery badge.png": "8a88d63823d8a71cd5e390baa45efa02",
    "Hypesquad brilliance badge.png": "011940fd013da3f7fb926e4a1cd2e618",
    "Hypesquad balance badge.png": "3aa41de486fa12454c3761e8e223442e",
    "Bug hunter badge.png": "2717692c7dca7289b35297368a940dd0",
    "Bug buster badge.png": "848f79194d4be5ff5f81505cbd0ce1e6",
    "ActiveDeveloperBadge.svg": "6bdc42827a38498929a4920da12695d9",
    "Verified developer badge.png": "6df5892e0f35b051f8b61eace34f4967",
    "Early supporter badge.png": "7060786766c9c840eb3019e725d2b358",
    "SupportsCommandsBadge.svg": "6f9e37f9029ff57aef81db857890005e",
    "Server Booster 1 Month.png": "51040c70d4f20a921ad6674ff86fc95c",
    "Server Booster 2 Months.png": "0e4080d1d333bc7ad29ef6528b6f2fb7",
    "Server Booster 3 Months.png": "72bed924410c304dbe3d00a6e593ff59",
    "Server Booster 6 Months.png": "df199d2050d3ed4ebf84d64ae83989f8",
    "Server Booster 9 Months.png": "996b3e870e8a22ce519b3a50e6bdd52f",
    "Server Booster 12 Months.png": "991c9f39ee33d7537d9f408c3e53141e",
    "Server Booster 18 Months.png": "7142225d31238f6387d9f09efaa02759",
    "Server Booster 24 Months.png": "ec92202290b48d0879b7413d2dde3bab",
    "Server Booster 15 Months.png": "cb3ae83c15e970e8f3d410bc62cb8b99",
}
FLAG_BADGES = {
    "staff": "Discord-staff.png",
    "partner": "DiscordPartnerBadge.svg",
    "discord_certified_moderator": "Moderator Programs Alumni.png",
    "hypesquad": "Hypesquad Events Badge.png",
    "hypesquad_bravery": "Hypesquad bravery badge.png",
    "hypesquad_brilliance": "Hypesquad brilliance badge.png",
    "hypesquad_balance": "Hypesquad balance badge.png",
    "bug_hunter": "Bug hunter badge.png",
    "bug_hunter_level_2": "Bug buster badge.png",
    "active_developer": "ActiveDeveloperBadge.svg",
    "verified_bot_developer": "Verified developer badge.png",
    "early_supporter": "Early supporter badge.png",
}
BOOST_MONTHS = [24, 18, 15, 12, 9, 6, 3, 2, 1]

# Từ discord_badges.json: "tên file": "thư mục:phiên bản"
WIKI_BADGES = {
    "Account Age Blossom Full.svg": "2/2d:20261029234115",
    "Account Age Blossom.svg": "4/4e:20261024212702",
    "Account Age Bristlecone Full.svg": "9/9e:20261029232636",
    "Account Age Bristlecone.svg": "3/3e:20261024212828",
    "Account Age Bud Full.svg": "1/13:20261029234640",
    "Account Age Bud.svg": "a/a0:20261024212629",
    "Account Age Primordial Full.svg": "a/a2:20261029231408",
    "Account Age Primordial.svg": "1/13:20261024213010",
    "Account Age Redwood Full.svg": "a/a1:20261030000130",
    "Account Age Redwood.svg": "2/27:20261024212721",
    "Account Age Sapling Full.svg": "e/e9:20261029233922",
    "Account Age Sapling.svg": "4/45:20261024212607",
    "Account Age Seed Full.svg": "0/0a:20261030010036",
    "Account Age Seed.svg": "0/09:20261024212441",
    "Account Age Sequoia Full.svg": "7/78:20261029235612",
    "Account Age Sequoia.svg": "a/ad:20261024212741",
    "Account Age Sprout Full.svg": "6/60:20261030003247",
    "Account Age Sprout.svg": "a/ab:20261024212455",
    "Account Age Stromatolite Full.svg": "1/1e:20261029235825",
    "Account Age Stromatolite.svg": "f/f1:20261024212918",
    "ActiveDeveloperBadge.svg": "e/ef:20221111201227",
    "Automod.svg": "e/e5:20230701122838",
    "Bronze Nitro Icon.svg": "1/1a:20261029222028",
    "Bug buster badge.png": "e/e6:20210611054804",
    "Bug hunter badge.png": "0/08:20210611054806",
    "Champion Gift Badge.png": "3/3d:20261029212818",
    "Clown Badge.svg": "a/a1:20240402145020",
    "Diamond Nitro Icon.svg": "c/c5:20261029222407",
    "Discord-staff.png": "8/8b:20221111200951",
    "DiscordPartnerBadge.svg": "9/95:20220807112925",
    "Early supporter badge.png": "7/70:20210611053519",
    "Emerald Nitro Icon.svg": "2/2d:20261029222448",
    "Game time Casual full.svg": "1/19:20261030003848",
    "Game Time Casual.svg": "3/30:20261024214714",
    "Game time Committed full.svg": "3/32:20261029233434",
    "Game Time Committed.svg": "1/14:20261024214739",
    "Game time Dedicated full.svg": "1/14:20261030003604",
    "Game Time Dedicated.svg": "a/a6:20261024214733",
    "Game time Devoted full.svg": "e/ed:20261029234434",
    "Game Time Devoted.svg": "b/b2:20261024214836",
    "Game time Eternal full.svg": "5/5c:20261030005245",
    "Game Time Eternal.svg": "4/42:20261024214812",
    "Game time Ironclad full.svg": "3/3d:20261029232341",
    "Game Time Ironclad.svg": "b/bc:20261024214823",
    "Game time Recreational full.svg": "f/f6:20261030000403",
    "Game Time Recreational.svg": "9/9d:20261024214719",
    "Game time Seasoned full.svg": "6/68:20261030001905",
    "Game Time Seasoned.svg": "3/3c:20261024214837",
    "Game time Serious full.svg": "1/17:20261029231954",
    "Game Time Serious.svg": "4/47:20261024214845",
    "Game time Unshakeable full.svg": "f/f9:20261030002746",
    "Game Time Unshakeable.svg": "d/d1:20261024214817",
    "Game Variety Adventurer Full.svg": "f/f5:20261029235327",
    "Game Variety Adventurer.svg": "5/59:20261024215419",
    "Game Variety Dabbler Full.svg": "b/bf:20261030000602",
    "Game Variety Dabbler.svg": "d/d1:20261024215326",
    "Game Variety Enthusiast Full.svg": "f/f1:20261029233628",
    "Game Variety Enthusiast.svg": "7/73:20261024215331",
    "Game Variety Explorer Full.svg": "d/d0:20261030001632",
    "Game Variety Explorer.svg": "5/54:20261024215414",
    "Game Variety Maverick Full.svg": "0/0d:20261030004919",
    "Game Variety Maverick.svg": "1/1d:20261024215619",
    "Game Variety Polymath Full.svg": "8/8e:20261030002100",
    "Game Variety Polymath.svg": "c/ce:20261024215633",
    "Game Variety Ranger Full.svg": "6/61:20261030005756",
    "Game Variety Ranger.svg": "9/96:20261024215336",
    "Game Variety Sampler Full.svg": "b/b3:20261030000831",
    "Game Variety Sampler.svg": "b/b9:20261024215320",
    "Game Variety Universalist Full.svg": "6/6e:20261029232938",
    "Game Variety Universalist.svg": "8/8b:20261024215714",
    "Game Variety Voyager Full.svg": "8/82:20261029230415",
    "Game Variety Voyager.svg": "0/07:20261024215546",
    "Gift Badge Champion Full.png": "6/6c:20261030010805",
    "Gift Badge Hero Full.png": "1/1a:20261030001059",
    "Gift Badge Icon Full.png": "e/ef:20261030002355",
    "Gift Badge Legend Full.png": "1/17:20261030001448",
    "Gift Badge Luminary Full.png": "d/d4:20261029234910",
    "Gift Badge Patron Full.png": "f/f0:20261029233114",
    "Gold Nitro Icon.svg": "4/4c:20261029222237",
    "Hero gift badge.png": "4/48:20261029215644",
    "Hypesquad balance badge.png": "c/ca:20210611054027",
    "Hypesquad bravery badge.png": "3/31:20210611054025",
    "Hypesquad brilliance badge.png": "2/27:20210611054026",
    "Hypesquad Events Badge.png": "0/04:20250928044807",
    "Icon gift badge.png": "9/91:20261029213658",
    "Legacy Username Badge.png": "b/b8:20230613200922",
    "Legend gift badge.png": "9/92:20261029215930",
    "Luminary gift badge.png": "b/b1:20261029213241",
    "Moderator Programs Alumni.png": "1/1f:20221205213920",
    "New Server Member Icon.svg": "d/d7:20250928044340",
    "Nitro Badge Bronze.png": "4/4b:20250125142910",
    "Nitro Badge Diamond.png": "6/63:20250125143404",
    "Nitro Badge Emerald.png": "0/0a:20261029223844",
    "Nitro Badge Gold.png": "0/09:20250125143017",
    "Nitro Badge Opal.png": "d/dd:20250125143043",
    "Nitro Badge Platinum.png": "1/16:20250125143201",
    "Nitro Badge Ruby.png": "3/3a:20250125143106",
    "Nitro Badge Silver.png": "7/7d:20250125142948",
    "Nitro badge Starter.svg": "e/ef:20261029223443",
    "Opal Nitro Icon.svg": "6/66:20261029222539",
    "Orbs Apprentice.webp": "d/da:20261113202316",
    "Patron Gift Badge.png": "a/ab:20261029212455",
    "Platnium Nitro Icon.svg": "0/00:20261029222318",
    "PremiumDiscordBot.png": "1/10:20230701123956",
    "Quest Badge.png": "f/ff:20240424182124",
    "Ruby Nitro Icon.svg": "6/6e:20261029222515",
    "Server Booster 1 Month.png": "0/0c:20240828072736",
    "Server Booster 12 Months.png": "1/14:20240828071301",
    "Server Booster 18 Months.png": "e/eb:20240828071904",
    "Server Booster 2 Months.png": "6/6d:20240828073107",
    "Server Booster 24 Months.png": "5/5a:20240828072304",
    "Server Booster 3 Months.png": "c/c8:20240828062205",
    "Server Booster 6 Months.png": "e/e4:20240828073525",
    "Server Booster 9 Months.png": "b/bb:20240828075144",
    "Server Crown Badge.png": "7/79:20240828045341",
    "Silver Nitro Icon.svg": "d/d0:20261029222134",
    "Starter Nitro Icon.svg": "d/dc:20261029221931",
    "Streaming Breakout full.svg": "9/96:20261127160409",
    "Streaming Breakout.svg": "e/ee:20261024214324",
    "Streaming Fledgling full.svg": "5/56:20261127160449",
    "Streaming Fledgling.svg": "6/65:20261024214319",
    "Streaming Headliner full.svg": "6/63:20261127160902",
    "Streaming Headliner.svg": "1/19:20261024214408",
    "Streaming Newcomer full.svg": "2/26:20261127160355",
    "Streaming Newcomer.svg": "6/6a:20261024214151",
    "Streaming Phenomenon full.svg": "4/4d:20261127160936",
    "Streaming Phenomenon.svg": "8/88:20261024214511",
    "Streaming Sensation full.svg": "3/3f:20261127160741",
    "Streaming Sensation.svg": "c/ce:20261024214516",
    "Streaming Standout full.svg": "5/56:20261127160630",
    "Streaming Standout.svg": "4/45:20261024214337",
    "Streaming Star full.svg": "7/72:20261127160914",
    "Streaming Star.svg": "6/6b:20261024214413",
    "Streaming Trendsetter full.svg": "7/70:20261127160730",
    "Streaming Trendsetter.svg": "d/d4:20261024214403",
    "Streaming Visionary full.svg": "8/8f:20261127161011",
    "Streaming Visionary.svg": "1/15:20261024214514",
    "SupportsCommandsBadge.svg": "c/ca:20220807112714",
    "Verified developer badge.png": "0/07:20210611053520",
}


def wiki_url(name: str) -> str | None:
    if name not in WIKI_BADGES:
        return None
    folder, version = WIKI_BADGES[name].split(":")
    # scale-to-width-down: wiki trả ảnh raster, kể cả file .svg (Pillow không đọc SVG)
    return (f"https://static.wikia.nocookie.net/discord/images/{folder}/"
            f"{quote(name.replace(' ', '_'))}/revision/latest/"
            f"scale-to-width-down/96?cb={version}")


def badge_key(name: str) -> str:
    """Chuẩn hóa tên để lọc badge trùng giữa hai nguồn."""
    return "".join(c for c in name.lower() if c.isalnum()).replace("badge", "")


# ===== LEVEL =====
MAX_LEVEL = 9999
XP_STEP = 300             # mỗi level cần nhiều hơn level trước 300 XP
XP_PER_MESSAGE = 3
XP_PER_USERINFO = 5       # người gõ lệnh userinfo được cộng
XP_COOLDOWN = 0           # giây giữa 2 tin được cộng XP (0 = đếm mọi tin, tăng lên để chống spam)
LEVEL_CHANNEL_ID = None   # None = báo ngay kênh vừa chat
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "levels.db")


def xp_needed(level: int) -> int:
    """XP cần từ level này lên level kế: 300, 600, 900..."""
    return XP_STEP * (level + 1)


def total_xp(level: int) -> int:
    """Tổng XP để đạt tới level."""
    return XP_STEP * level * (level + 1) // 2


def split_xp(total: int) -> tuple[int, int, int]:
    """Tổng XP -> (level, XP trong level, XP cần)."""
    level = min(MAX_LEVEL, (math.isqrt(1 + 8 * (total // XP_STEP)) - 1) // 2)
    if level >= MAX_LEVEL:
        need = xp_needed(MAX_LEVEL - 1)
        return MAX_LEVEL, need, need  # thanh đầy
    return level, total - total_xp(level), xp_needed(level)


def short_number(n: int) -> str:
    """1500 -> 1.5K, 2999700 -> 2.9M (để chữ không đè nhau trên card)."""
    for size, unit in ((1_000_000, "M"), (1_000, "K")):
        if n >= size:
            return f"{n * 10 // size / 10:g}{unit}"
    return str(n)


class LevelDB:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS levels (guild_id INTEGER, user_id INTEGER, "
            "xp INTEGER DEFAULT 0, messages INTEGER DEFAULT 0, "
            "PRIMARY KEY (guild_id, user_id))")
        self.db.commit()

    def get(self, guild_id: int, user_id: int) -> dict:
        row = self.db.execute(
            "SELECT xp, messages FROM levels WHERE guild_id=? AND user_id=?",
            (guild_id, user_id)).fetchone()
        xp, messages = row or (0, 0)
        level, current, required = split_xp(xp)
        rank = self.db.execute(
            "SELECT COUNT(*) + 1 FROM levels WHERE guild_id=? AND xp>?",
            (guild_id, xp)).fetchone()[0]
        return {"level": level, "current": current, "required": required,
                "rank": rank, "messages": messages, "xp": xp}

    def add(self, guild_id: int, user_id: int, xp: int, messages: int = 0) -> bool:
        """Cộng XP, trả True nếu vừa lên level."""
        before = self.get(guild_id, user_id)["level"]
        with self.db:
            self.db.execute(
                "INSERT INTO levels VALUES (?, ?, ?, ?) "
                "ON CONFLICT(guild_id, user_id) DO UPDATE SET "
                "xp = xp + excluded.xp, messages = messages + excluded.messages",
                (guild_id, user_id, xp, messages))
        return self.get(guild_id, user_id)["level"] > before

    def close(self):
        self.db.close()


# ===== HÀM VẼ =====
@lru_cache(maxsize=64)
def font(size: int, bold: bool = False):
    for name in FONT_FILES[bold]:
        for path in [os.path.join(d, name) for d in FONT_DIRS] + [name]:
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default(size)


def layer():
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))


def rounded_mask(box, radius, size=(W, H)):
    """Mask bo góc, vẽ x4 rồi thu nhỏ cho mịn. box = (x, y, rộng, cao)."""
    x, y, w, h = box
    big = Image.new("L", (size[0] * 4, size[1] * 4), 0)
    ImageDraw.Draw(big).rounded_rectangle(
        (x * 4, y * 4, (x + w) * 4 - 1, (y + h) * 4 - 1), radius * 4, fill=255)
    return big.resize(size, Image.Resampling.LANCZOS)


def panel(card, box, radius, alpha=102):
    """Ô nền đen mờ."""
    over = Image.new("RGBA", (W, H), (0, 0, 0, alpha))
    over.putalpha(rounded_mask(box, radius).point(lambda p: p * alpha // 255))
    card.alpha_composite(over)


def with_shadow(card, top):
    alpha = top.getchannel("A").point(lambda p: int(p * 0.4))
    shadow = layer()
    shadow.paste((0, 0, 0, 255), (0, 4), alpha)
    card.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(2)))
    card.alpha_composite(top)


def open_rgba(data):
    if not data:
        return None
    try:
        return Image.open(io.BytesIO(data)).convert("RGBA")
    except OSError:
        return None


def status_icon(status: str):
    s = 4
    size = (41, 62) if status == "phone" else (62, 62)
    img = Image.new("RGBA", (size[0] * s, size[1] * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    clear = (0, 0, 0, 0)

    def box(x1, y1, x2, y2):
        return (x1 * s, y1 * s, x2 * s, y2 * s)

    circle = box(9, 9, 54, 54)
    if status == "online":
        d.ellipse(circle, fill="#00a55a")
    elif status == "idle":
        d.ellipse(circle, fill="#ffaa00")
        d.ellipse(box(3, 3, 36, 36), fill=clear)
    elif status == "dnd":
        d.ellipse(circle, fill="#ff3c41")
        d.rounded_rectangle(box(15, 26, 48, 37), 5 * s, fill=clear)
    elif status == "streaming":
        d.ellipse(circle, fill="#643399")
        d.polygon([(25 * s, 20 * s), (44 * s, 31.5 * s), (25 * s, 43 * s)], fill=clear)
    elif status == "phone":
        d.rounded_rectangle(box(0, 0, 41, 62), 6 * s, fill="#00a55a")
        d.rectangle(box(5, 10, 36, 42), fill=clear)
        d.ellipse(box(15, 47, 26, 58), fill=clear)
    else:  # offline / invisible
        d.ellipse(circle, fill="#6e7d8c")
        d.ellipse(box(20, 20, 43, 43), fill=clear)
    return img.resize(size, Image.Resampling.LANCZOS)


def bot_badge(card, x, verified):
    width = 88 if verified else 61
    s = 4
    img = Image.new("RGBA", (width * s, 36 * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, width * s - 1, 36 * s - 1), 8 * s, fill="#5865f2")
    if verified:
        d.line([(10 * s, 19 * s), (16 * s, 24 * s), (27 * s, 11 * s)],
               fill="white", width=4 * s, joint="curve")
    d.text(((57 if verified else 30.5) * s, 18 * s), "APP",
           font=font(23 * s, True), fill="white", anchor="mm")
    top = layer()
    top.paste(img.resize((width, 36), Image.Resampling.LANCZOS), (int(x), 110))
    with_shadow(card, top)


def fit_text(text, size, min_size, max_width, bold):
    while size > min_size and font(size, bold).getlength(text) > max_width:
        size -= 1
    while len(text) > 1 and font(size, bold).getlength(text) > max_width:
        text = text[:-1]
    return text, font(size, bold)


def render_level_card(info: dict) -> io.BytesIO:
    """Card level riêng. levelup=True thì vẽ kiểu thông báo lên cấp."""
    data, levelup = info["rank"], info["levelup"]
    accent = "#ffd24a" if levelup else USER_BORDER[1]
    avatar = open_rgba(info["avatar"]) or Image.new("RGBA", (512, 512), "#5865f2")
    background = open_rgba(info["background"]) or avatar

    card = ImageOps.fit(background, (W, H), Image.Resampling.LANCZOS)
    card = card.filter(ImageFilter.GaussianBlur(12))
    card.alpha_composite(Image.new("RGBA", (W, H), (14, 16, 24, 165)))
    panel(card, (24, 24, 837, 255), 24, 90)

    # Avatar có vòng màu
    ImageDraw.Draw(card).ellipse((42, 46, 253, 257), fill=accent)
    face = layer()
    face.paste(avatar.resize((195, 195), Image.Resampling.LANCZOS), (50, 54))
    face.putalpha(ImageChops.multiply(
        face.getchannel("A"), rounded_mask((50, 54, 195, 195), 98)))
    card.alpha_composite(face)

    d = ImageDraw.Draw(card)

    def write(x, y, text, size, color="white", bold=True, anchor="ls"):
        d.text((x, y), text, font=font(size, bold), fill=color, anchor=anchor)

    name = unicodedata.normalize("NFKC", info["name"])  # đổi chữ kiểu về chữ thường
    maxed = data["level"] >= MAX_LEVEL
    percent = 100 if maxed else data["current"] * 100 // data["required"]
    remain = 0 if maxed else data["required"] - data["current"]

    if levelup:
        write(282, 82, "LEVEL UP!", 48, accent)
        shown, shown_font = fit_text(name, 34, 24, 550, True)
        d.text((282, 125), shown, font=shown_font, fill="white", anchor="ls")
        old, new = str(data["level"] - 1), str(data["level"])
        write(282, 180, old, 40, "#8d93a5")
        x = 282 + font(40, True).getlength(old) + 18
        d.line([(x, 166), (x + 38, 166)], fill=accent, width=5)
        d.polygon([(x + 36, 155), (x + 54, 166), (x + 36, 177)], fill=accent)
        write(x + 70, 182, new, 56, accent)
        write(836, 180, f'RANK #{data["rank"]}', 30, anchor="rs")
    else:
        shown, shown_font = fit_text(name, 44, 28, 360, True)
        d.text((282, 88), shown, font=shown_font, fill="white", anchor="ls")
        tag, tag_font = fit_text(info["tag"], 24, 18, 360, False)
        d.text((282, 120), tag, font=tag_font, fill="#b9bfcf", anchor="ls")
        for right, label, value, color in (
                (728, "RANK", f'#{data["rank"]}', "white"),
                (836, "LEVEL", str(data["level"]), accent)):
            write(right, 62, label, 18, "#b9bfcf", anchor="rs")
            write(right, 106, value, 40, color, anchor="rs")
        for x, label, value in ((282, "TỔNG XP", short_number(data["xp"])),
                                (470, "TIN NHẮN", short_number(data["messages"])),
                                (658, "CÒN LẠI", "MAX" if maxed else short_number(remain))):
            panel(card, (x, 138, 178, 66), 12, 110)
            d = ImageDraw.Draw(card)
            write(x + 14, 162, label, 16, "#b9bfcf")
            write(x + 14, 193, value, 28)

    # Thanh XP
    write(282, 229, "MAX LEVEL" if maxed else
          f'{short_number(data["current"])} / {short_number(data["required"])} XP', 21)
    write(836, 229, f"{percent}%", 21, accent, anchor="rs")
    d.rounded_rectangle((282, 239, 836, 263), 12, fill="#2b2f3c")
    if percent:
        d.rounded_rectangle((282, 239, 282 + max(24, 554 * percent // 100), 263), 12, fill=accent)

    # Viền
    ramp = Image.linear_gradient("L").rotate(90).resize((W, H))
    left, right = ("#ff8a00", "#ffe066") if levelup else USER_BORDER
    border = Image.composite(Image.new("RGBA", (W, H), right),
                             Image.new("RGBA", (W, H), left), ramp)
    border.putalpha(ImageChops.invert(rounded_mask((8, 8, 869, 287), 28)))
    card.alpha_composite(border)

    card.putalpha(rounded_mask((0, 0, W, H), 34))
    buffer = io.BytesIO()
    card.save(buffer, "PNG")
    buffer.seek(0)
    return buffer


def render_card(info: dict) -> io.BytesIO:
    is_bot = info["bot"]
    avatar = open_rgba(info["avatar"]) or Image.new("RGBA", (512, 512), "#5865f2")
    background = open_rgba(info["background"])

    # Nền
    card = Image.new("RGBA", (W, H), "#18191c")
    if background:
        bg = ImageOps.fit(background, (W, H), Image.Resampling.LANCZOS)
    else:
        bg = avatar.resize((900, 900), Image.Resampling.LANCZOS).crop((0, 345, W, 345 + H))
    card.alpha_composite(bg.filter(ImageFilter.GaussianBlur(3)))
    card.alpha_composite(Image.new("RGBA", (W, H), (42, 45, 51, 51)))

    # Ô ngày tạo tài khoản
    panel(card, (696, 248, 165, 33), 12)

    # Khung huy hiệu (chỉ card bot)
    badges = [img for img in map(open_rgba, info["badges"]) if img]
    step = min(59, 555 // max(len(badges), 1))  # nhiều badge thì thu nhỏ
    if is_bot and badges:
        panel(card, (857 - len(badges) * step, 15, step * len(badges) + 8, 61), 17)

    # Tên, tag, ngày
    text = layer()
    d = ImageDraw.Draw(text)
    name, name_font = fit_text(info["name"], 80, 60, 470 if is_bot else 555, True)
    d.text((300, 155), name, font=name_font, fill="white", anchor="ls")
    tag, tag_font = fit_text(info["tag"], 60, 40, 560, False)
    d.text((300, 215), tag, font=tag_font, fill="#dadada", anchor="ls")
    d.text((778, 273), info["date"], font=font(23), fill="#dadada", anchor="ms")

    # Avatar tròn
    avatar_layer = layer()
    avatar_layer.paste(avatar.resize((225, 225), Image.Resampling.LANCZOS), (47, 39))
    avatar_layer.putalpha(ImageChops.multiply(
        avatar_layer.getchannel("A"), rounded_mask((47, 39, 225, 225), 113)))
    text.alpha_composite(avatar_layer)

    # Khoét lỗ cho icon trạng thái
    status = info["status"]
    phone = status == "phone"
    hole = (216, 194, 57, 78) if phone else (212, 204, 62, 62)
    keep = ImageChops.invert(rounded_mask(hole, 10 if phone else 31))
    text.putalpha(ImageChops.multiply(text.getchannel("A"), keep))
    with_shadow(card, text)

    # Khung trang trí avatar
    decoration = open_rgba(info["decoration"])
    if decoration:
        deco = layer()
        deco.paste(decoration.resize((269, 269), Image.Resampling.LANCZOS), (25, 18))
        deco.putalpha(ImageChops.multiply(deco.getchannel("A"), keep))
        card.alpha_composite(deco)

    card.alpha_composite(status_icon(status), (224, 202) if phone else (212, 204))

    # Viền gradient
    left, right = BOT_BORDER if is_bot else USER_BORDER
    ramp = Image.linear_gradient("L").rotate(90).resize((W, H))
    border = Image.composite(Image.new("RGBA", (W, H), right),
                             Image.new("RGBA", (W, H), left), ramp)
    border.putalpha(ImageChops.invert(rounded_mask((9, 9, 867, 285), 25)))
    card.alpha_composite(border)

    # Tag APP cạnh tên bot
    if is_bot:
        bot_badge(card, name_font.getlength(name) + 310, info["verified"])

    # Huy hiệu (xếp từ phải sang trái)
    if badges:
        top = layer()
        for i, badge in enumerate(reversed(badges)):
            size = step - 9
            icon = ImageOps.contain(badge, (size, size), Image.Resampling.LANCZOS)
            center = 860 - step // 2 - step * i
            top.alpha_composite(icon, (center - icon.width // 2, 45 - icon.height // 2))
        with_shadow(card, top)

    # Bo góc ngoài
    card.putalpha(rounded_mask((0, 0, W, H), 34))
    buffer = io.BytesIO()
    card.save(buffer, "PNG")
    buffer.seek(0)
    return buffer


# ===== COMPONENTS V2 =====
STATUS_TEXT = {
    "online": "🟢 Trực tuyến", "idle": "🌙 Đang chờ", "dnd": "⛔ Đừng làm phiền",
    "offline": "⚫ Ngoại tuyến", "invisible": "⚫ Ngoại tuyến",
    "phone": "📱 Trực tuyến (điện thoại)", "streaming": "🟣 Đang phát trực tiếp",
}


def time_text(moment) -> str:
    if moment is None:
        return "Không rõ"
    return f"{discord.utils.format_dt(moment, 'D')} ({discord.utils.format_dt(moment, 'R')})"


class UserInfoView(discord.ui.LayoutView):
    def __init__(self, user: discord.User, member: discord.Member | None,
                 status: str, badges: list[str], has_level: bool = False):
        super().__init__(timeout=None)  # chỉ có nút link nên không cần callback

        general = [
            f"## {discord.utils.escape_markdown((member or user).display_name)}",
            f"**Tên:** {discord.utils.escape_markdown(str(user))} • {user.mention}",
            f"**ID:** `{user.id}`",
            f"**Loại:** {'Bot' if user.bot else 'Người dùng'}",
            f"**Trạng thái:** {STATUS_TEXT.get(status, status) if member else 'Không rõ'}",
            f"**Tạo tài khoản:** {time_text(user.created_at)}",
        ]
        custom = next((a for a in member.activities
                       if isinstance(a, discord.CustomActivity)), None) if member else None
        if badges:
            labels = [discord.utils.escape_markdown(n) for n in badges]
            general.append(f"**Huy hiệu ({len(labels)}):** {', '.join(labels)}")
        if custom and custom.name:
            general.append(f"**Ghi chú:** {discord.utils.escape_markdown(custom.name)}")

        if member:
            roles = [r.mention for r in reversed(member.roles) if not r.is_default()]
            role_text = " ".join(roles[:20]) or "Không có"
            if len(roles) > 20:
                role_text += f" +{len(roles) - 20} vai trò"
            server = [
                "### Trong server",
                f"**Biệt danh:** {discord.utils.escape_markdown(member.nick or 'Không có')}",
                f"**Tham gia:** {time_text(member.joined_at)}",
                f"**Boost:** {time_text(member.premium_since) if member.premium_since else 'Không'}",
                f"**Vai trò cao nhất:** {'Không có' if member.top_role.is_default() else member.top_role.mention}",
                f"**Vai trò ({len(roles)}):** {role_text}",
            ]
        else:
            server = ["### Trong server", "Người này không ở trong server."]

        buttons = discord.ui.ActionRow(discord.ui.Button(
            label="Avatar", url=user.display_avatar.url))
        if user.banner:
            buttons.add_item(discord.ui.Button(label="Banner", url=user.banner.url))

        items = [
            discord.ui.TextDisplay("\n".join(general)),
            discord.ui.Separator(),
            discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://userinfo.png")),
            discord.ui.Separator(),
        ]
        if has_level:  # bot không có level nên không hiện mục này
            items += [
                discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://level.png")),
                discord.ui.Separator(),
            ]
        items += [
            discord.ui.TextDisplay("\n".join(server)),
            discord.ui.Separator(),
            buttons,
        ]
        self.add_item(discord.ui.Container(
            *items,
            accent_colour=discord.Colour.from_str(
                BOT_BORDER[0] if user.bot else USER_BORDER[1]),
        ))


class LevelUpView(discord.ui.LayoutView):
    def __init__(self, member: discord.Member, rank: dict):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay(
                f"## 🎉 Level Up!\nCongratulations {member.mention}, "
                f"you've reached **Level {rank['level']}**!"),
            discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://levelup.png")),
            accent_colour=discord.Colour.from_str(USER_BORDER[1]),
        ))


# ===== COG =====
class UserInfo(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.session: aiohttp.ClientSession | None = None
        self.cache: dict[str, bytes] = {}
        self.failed: set[str] = set()  # khỏi thử lại link wiki lỗi
        self.levels = LevelDB(DB_PATH)
        self.last_xp: dict[tuple[int, int], float] = {}

    async def cog_load(self):
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=10),
            headers={"User-Agent": "Mozilla/5.0"},
        )

    async def cog_unload(self):
        self.levels.close()
        if self.session:
            await self.session.close()

    async def fetch(self, url: str) -> bytes | None:
        if url in self.cache:
            return self.cache[url]
        try:
            async with self.session.get(url) as resp:
                if resp.status != 200:
                    return None
                data = await resp.read()
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return None
        self.cache[url] = data  # chỉ cache icon và nền cố định
        return data

    async def fetch_profile_badges(self, user_id: int) -> list[tuple[str, str]] | None:
        """[(tên, link icon)] từ API, trả None nếu API lỗi."""
        try:
            async with self.session.get(PROFILE_API.format(user_id),
                                        headers=PROFILE_HEADERS) as resp:
                if resp.status != 200:
                    log.warning("API badge trả mã %s", resp.status)
                    return None
                payload = await resp.json()
            badges = payload["data"]["assets"]["badges"] or []
            return [(b["name"], b["icon"]) for b in badges]
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError,
                KeyError, TypeError) as error:
            log.warning("Không gọi được API badge: %r", error)
            return None

    async def fetch_badge(self, name: str) -> bytes | None:
        if name.startswith("http"):  # icon do API trả về
            return await self.fetch(name)
        url = wiki_url(name)
        if url and url not in self.failed:
            data = await self.fetch(url)
            if open_rgba(data):  # chắc chắn là ảnh đọc được
                return data
            self.failed.add(url)
        code = CDN_BADGES.get(name)
        return await self.fetch(BADGE_URL.format(code)) if code else None

    @staticmethod
    async def read_asset(asset: discord.Asset | None) -> bytes | None:
        if asset is None:
            return None
        try:
            return await asset.read()
        except discord.DiscordException:
            return None

    @staticmethod
    def get_status(member: discord.Member | None) -> str:
        if member is None:
            return "offline"
        if any(a.type is discord.ActivityType.streaming for a in member.activities):
            return "streaming"
        if member.is_on_mobile() and member.status is discord.Status.online:
            return "phone"
        return str(member.status)

    async def get_badges(self, user: discord.User,
                         member: discord.Member | None) -> list[tuple[str, str]]:
        """[(tên hiển thị, link hoặc tên file)]"""
        def local(name):
            return name.rsplit(".", 1)[0], name

        # Gọi cả hai: API discord-arts + public_flags của Discord (user từ fetch_user)
        badges = await self.fetch_profile_badges(user.id) or []
        have_names = {badge_key(label) for label, _ in badges}
        have_icons = " ".join(source for _, source in badges)
        flags = user.public_flags
        for flag, name in FLAG_BADGES.items():
            if not getattr(flags, flag, False):
                continue
            label, source = local(name)
            code = CDN_BADGES.get(name)
            if badge_key(label) in have_names or (code and code in have_icons):
                continue  # API đã có badge này
            badges.append((label, source))

        # API không biết boost của riêng server này
        if member and member.premium_since and not any(
                "boost" in label.lower() or "guild" in label.lower()
                for label, _ in badges):
            months = (discord.utils.utcnow() - member.premium_since).days // 30
            tier = next((m for m in BOOST_MONTHS if months >= m), 1)
            badges.append(local(f"Server Booster {tier} Month{'s' if tier > 1 else ''}.png"))
        badges += [local(n) for n in EXTRA_BADGES.get(user.id, [])]
        return badges[:MAX_BADGES]

    @commands.hybrid_command(name="userinfo", aliases=["ui", "whois"],
                             description="Xem card thông tin của user hoặc bot")
    @app_commands.describe(user="Người muốn xem (bỏ trống = bạn)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def userinfo(self, ctx: commands.Context, user: discord.User = None):
        await ctx.defer()
        target = user or ctx.author
        member = ctx.guild.get_member(target.id) if ctx.guild else None

        leveled = False
        if ctx.guild:
            leveled = self.levels.add(ctx.guild.id, ctx.author.id, XP_PER_USERINFO)
        rank = None
        if member and not member.bot:
            rank = self.levels.get(ctx.guild.id, member.id)

        # card userinfo giữ nguyên mẫu; level được vẽ thành card riêng
        image, full, status, labels = await self.make_card(target, member)
        files = [discord.File(image, filename="userinfo.png")]
        if rank:
            level_image = await self.make_level_card(member, rank)
            files.append(discord.File(level_image, filename="level.png"))
        await ctx.send(
            view=UserInfoView(full, member, status, labels, bool(rank)),
            files=files,
            allowed_mentions=discord.AllowedMentions.none(),  # không ping ai
        )
        if leveled:
            await self.announce_level(ctx.author, ctx.channel)

    async def make_level_card(self, member: discord.Member, rank: dict,
                              levelup: bool = False) -> io.BytesIO:
        try:
            full = await self.bot.fetch_user(member.id)  # cần fetch để có banner
        except discord.HTTPException:
            full = member
        banner = getattr(full, "banner", None)
        info = {
            "name": member.display_name,
            "tag": f"@{member.name}",
            "avatar": await self.read_asset(
                member.display_avatar.replace(size=256, static_format="png")),
            "background": await self.read_asset(banner.with_size(1024)) if banner else None,
            "rank": rank,
            "levelup": levelup,
        }
        return await asyncio.to_thread(render_level_card, info)

    async def make_card(self, user: discord.abc.User, member: discord.Member | None):
        try:
            full = await self.bot.fetch_user(user.id)  # cần fetch để có banner
        except discord.HTTPException:
            full = user

        background = None
        if full.bot:
            background = await self.fetch(BOT_BACKGROUND)
        if background is None and full.banner:
            background = await self.read_asset(full.banner.with_size(1024))

        found = await self.get_badges(full, member)
        badges = await asyncio.gather(*(self.fetch_badge(source) for _, source in found))
        info = {
            "bot": full.bot,
            "verified": full.public_flags.verified_bot,
            "name": (member or full).display_name,
            "tag": f"@{full.name}" if full.discriminator == "0" else f"#{full.discriminator}",
            "date": f"{full.created_at:%b} {full.created_at.day}, {full.created_at.year}",
            "status": self.get_status(member),
            "avatar": await self.read_asset(
                full.display_avatar.replace(size=512, static_format="png")),
            "background": background,
            "decoration": await self.read_asset(full.avatar_decoration),
            "badges": badges,
        }
        image = await asyncio.to_thread(render_card, info)
        return image, full, info["status"], [label for label, _ in found]

    async def announce_level(self, member: discord.Member, channel: discord.abc.Messageable):
        if LEVEL_CHANNEL_ID:
            channel = self.bot.get_channel(LEVEL_CHANNEL_ID) or channel
        rank = self.levels.get(member.guild.id, member.id)
        try:
            image = await self.make_level_card(member, rank, levelup=True)
            await channel.send(
                view=LevelUpView(member, rank),
                file=discord.File(image, filename="levelup.png"),
                allowed_mentions=discord.AllowedMentions(users=[member]),
            )
        except discord.HTTPException as error:
            log.warning("Không gửi được thông báo level: %r", error)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if (message.guild is None or message.author.bot or message.webhook_id
                or message.type not in (discord.MessageType.default,
                                        discord.MessageType.reply)):
            return
        key = (message.guild.id, message.author.id)
        now = time.monotonic()
        if XP_COOLDOWN and now - self.last_xp.get(key, -XP_COOLDOWN) < XP_COOLDOWN:
            return
        self.last_xp[key] = now
        if self.levels.add(*key, XP_PER_MESSAGE, messages=1):
            await self.announce_level(message.author, message.channel)


async def setup(bot: commands.Bot):
    await bot.add_cog(UserInfo(bot))
