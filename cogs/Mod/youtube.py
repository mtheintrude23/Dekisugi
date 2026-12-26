# cogs/youtube.py
#
# Tự động tải video YouTube khi có link trong tin nhắn, dùng Koutube API:
#   GET https://koutube.com/api/watch?v=<id>&itag=18
# API trả JSON (không có tiêu đề) gồm playerStreamUrl (link mp4 có cả hình lẫn tiếng),
# authorName, description, số view/like... Tiêu đề lấy thêm từ YouTube oEmbed.

import asyncio
import html
import json
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands


KOUTUBE_API = "https://koutube.com/api/watch"
KOUTUBE_WATCH = "https://koutube.com/watch"  # link embed dự phòng khi không tải được
OEMBED_URL = "https://www.youtube.com/oembed"
# itag 18 = 360p (nhẹ, upload nhanh) | itag 22 = 720p (nặng hơn, không phải video nào cũng có)
YT_ITAG = "18"

_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
API_TIMEOUT = 20
VIDEO_TIMEOUT = 180
UPLOAD_LIMIT = 20 * 1024 * 1024  # giới hạn upload tối thiểu
VIDEO_DIR = Path("/home/container/video")  # cùng thư mục cache với tiktok.py
VIDEO_CACHE_MAX_AGE = 24 * 60 * 60
SETTINGS_FILE = Path(__file__).with_name("youtube_settings.json")

LOG_ERRORS = True  # in lỗi ra console (False = tắt)
# Khi video không tải/upload được (quá nặng...):
#   "embed" = vẫn gửi khung giao diện, nhúng thẳng link video vào (không upload)
#   "link"  = chỉ gửi link koutube.com/watch?v=... để Discord tự embed
OVERSIZE_MODE = "embed"

# watch?v=ID (v có thể không đứng đầu), youtu.be/ID, shorts/ID, live/ID, embed/ID
YT_PATTERN = re.compile(
    r"https?://(?:"
    r"(?:www\.|m\.|music\.)?youtube\.com/(?:watch\?(?:[^\s<>&]*&)*v=|shorts/|live/|embed/)"
    r"|youtu\.be/"
    r")([\w-]{11})",
    re.IGNORECASE,
)


def _log(msg: str) -> None:
    if LOG_ERRORS:
        print(f"[youtube {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _err(e: BaseException) -> str:
    text = str(e)
    return f"{type(e).__name__}: {text}" if text else type(e).__name__


def _short(u: str, n: int = 110) -> str:
    return u if len(u) <= n else u[:n] + "…"


@dataclass
class YouTubePost:
    video_id: str
    title: str
    author: str
    description: str
    url: str
    stream_url: str
    views: str = ""
    likes: str = ""
    subscribers: str = ""
    upload_date: str = ""
    api_ms: float = 0.0
    video_ms: float | None = None
    embedded: bool = False  # True = nhúng link trực tiếp, không upload file
    embed_url: str = ""     # link gốc (sau redirect) dùng để nhúng


def parse_koutube(video_id: str, data: dict) -> YouTubePost:
    """Đọc JSON của Koutube. Nhiều trường là chuỗi (đã định dạng sẵn) hoặc null;
    siteName/themeColor... không dùng."""
    if not isinstance(data, dict):
        raise ValueError("koutube: phản hồi không hợp lệ.")
    if data.get("error"):
        raise ValueError(f"koutube: {data['error']}")

    stream = data.get("playerStreamUrl")
    if not isinstance(stream, str) or not stream:
        raise ValueError("koutube: không có playerStreamUrl (không phải video?).")

    def _s(key: str) -> str:
        v = data.get(key)
        return "" if v is None else str(v)

    return YouTubePost(
        video_id=video_id,
        title="",  # điền sau từ oEmbed
        author=html.unescape(_s("authorName")),
        description=html.unescape(_s("description")),
        url=_s("originalUrl") or f"https://www.youtube.com/watch?v={video_id}",
        stream_url=stream,
        views=_s("viewCount"),
        likes=_s("likeCount"),
        subscribers=_s("subscriberCount"),
        upload_date=_s("uploadDate"),
    )


class YouTubeView(discord.ui.LayoutView):
    def __init__(self, post: YouTubePost, video_name: str | None = None):
        super().__init__(timeout=None)
        self._post = post

        title = discord.utils.escape_markdown(post.title or "YouTube")
        author = discord.utils.escape_markdown(post.author or "YouTube")
        sub = f" · {post.upload_date}" if post.upload_date else ""
        header = discord.ui.TextDisplay(f"### {title}\n**{author}**{sub}")

        desc = post.description[:800]
        body = discord.ui.TextDisplay(desc if desc else "*Không có mô tả*")

        gallery = discord.ui.MediaGallery(
            discord.MediaGalleryItem(
                # Có file upload -> attachment://, không thì nhúng thẳng link video
                f"attachment://{video_name}" if video_name else (post.embed_url or post.stream_url),
                description="YouTube Video Downloader",
                spoiler=False,
            )
        )

        parts = []
        if post.views:
            parts.append(f"👁️ **{post.views}**")
        if post.likes:
            parts.append(f"👍 **{post.likes}**")
        if post.subscribers:
            parts.append(f"👤 **{post.subscribers}**")
        stats = discord.ui.TextDisplay("\u2003\u2003".join(parts) or "—")

        buttons = discord.ui.ActionRow()
        buttons.add_item(
            discord.ui.Button(
                label="Video gốc",
                emoji="🔗",
                style=discord.ButtonStyle.link,
                url=post.url,
            )
        )
        info_btn = discord.ui.Button(
            label="Info", emoji="ℹ️", style=discord.ButtonStyle.secondary
        )
        info_btn.callback = self._on_info
        buttons.add_item(info_btn)

        footer = discord.ui.TextDisplay(
            "-# Copyright © 2026 nthanhtai01.06 (Terry T). All Rights Reserved."
        )

        self.add_item(
            discord.ui.Container(
                header,
                body,
                discord.ui.Separator(),
                gallery,
                discord.ui.Separator(),
                stats,
                discord.ui.Separator(),
                buttons,
                discord.ui.Separator(),
                footer,
            )
        )

    @staticmethod
    def _fmt_ms(ms: float | None) -> str:
        if ms is None:
            return "N/A"
        return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.2f} s"

    async def _on_info(self, interaction: discord.Interaction) -> None:
        p = self._post
        info = discord.ui.LayoutView(timeout=None)
        info.add_item(
            discord.ui.Container(
                discord.ui.TextDisplay(
                    "### ℹ️ nthanhtai machine api v2\n"
                    f"⏱️ **Thời gian phản hồi:** `{self._fmt_ms(p.api_ms)}`\n"
                    f"⏱️ **Thời gian tải video:** `{self._fmt_ms(p.video_ms)}`\n"
                    f"📎 **Cách gửi:** `{'nhúng link trực tiếp' if p.embedded else 'upload file'}`"
                ),
                accent_colour=0xFF0000,
            )
        )
        await interaction.response.send_message(view=info, ephemeral=True)


class YouTubeCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.session: aiohttp.ClientSession | None = None
        self.processing: set[int] = set()
        self.disabled_guilds: set[int] = set()

    # ---------- cài đặt bật/tắt theo server ----------
    def load_settings(self):
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            self.disabled_guilds = {int(g) for g in data.get("disabled", [])}
        except (FileNotFoundError, ValueError, OSError):
            self.disabled_guilds = set()

    def _write_settings(self):
        SETTINGS_FILE.write_text(
            json.dumps({"disabled": sorted(self.disabled_guilds)}),
            encoding="utf-8",
        )

    async def save_settings(self):
        try:
            await asyncio.to_thread(self._write_settings)
        except OSError:
            pass

    async def cog_load(self):
        self.load_settings()
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=API_TIMEOUT),
            headers={"User-Agent": _CHROME_UA},
        )

    async def cog_unload(self):
        if self.session and not self.session.closed:
            await self.session.close()

    # ---------- lấy thông tin ----------
    async def _koutube(self, video_id: str) -> tuple[YouTubePost, float]:
        t0 = time.monotonic()
        async with self.session.get(
            KOUTUBE_API,
            params={"v": video_id, "itag": YT_ITAG},
            headers={"Accept": "application/json"},
            timeout=aiohttp.ClientTimeout(total=API_TIMEOUT),
        ) as r:
            if r.status >= 400:
                body = (await r.text())[:200].replace("\n", " ")
                raise ValueError(f"koutube HTTP {r.status} {r.reason} body={body!r}")
            data = await r.json(content_type=None)
        ms = (time.monotonic() - t0) * 1000
        return parse_koutube(video_id, data), ms

    async def _oembed_title(self, video_id: str) -> str:
        async with self.session.get(
            OEMBED_URL,
            params={
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "format": "json",
            },
            timeout=aiohttp.ClientTimeout(total=8),
        ) as r:
            r.raise_for_status()
            data = await r.json(content_type=None)
        return str(data.get("title") or "")

    async def get_post(self, video_id: str) -> YouTubePost:
        if not self.session or self.session.closed:
            raise RuntimeError("HTTP session chưa sẵn sàng.")

        api, title = await asyncio.gather(
            self._koutube(video_id),
            self._oembed_title(video_id),
            return_exceptions=True,
        )
        if isinstance(api, BaseException):
            raise api
        post, ms = api
        post.api_ms = ms
        if isinstance(title, BaseException):
            _log(f"oEmbed lấy tiêu đề lỗi {video_id} -> {_err(title)}")  # không chặn gửi
        else:
            post.title = title
        return post

    # ---------- tải video ----------
    def _cleanup_cache(self):
        now = time.time()
        for f in VIDEO_DIR.glob("*"):
            try:
                if f.is_file() and now - f.stat().st_mtime > VIDEO_CACHE_MAX_AGE:
                    f.unlink()
            except OSError:
                pass

    async def _fetch_video(self, url: str, dest: Path, size_limit: int):
        tmp = dest.with_name(f"{dest.name}.{uuid.uuid4().hex}.part")
        try:
            async with self.session.get(
                url,
                timeout=aiohttp.ClientTimeout(total=VIDEO_TIMEOUT),
            ) as r:
                if r.status >= 400:
                    raise ValueError(f"HTTP {r.status} {r.reason}")
                if r.content_length is not None and r.content_length > size_limit:
                    raise ValueError("Video quá lớn.")

                total = 0
                with open(tmp, "wb") as fp:
                    async for chunk in r.content.iter_chunked(256 * 1024):
                        total += len(chunk)
                        if total > size_limit:
                            raise ValueError("Video quá lớn.")
                        await asyncio.to_thread(fp.write, chunk)

            if total == 0:
                raise ValueError("Video rỗng.")
            os.replace(tmp, dest)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    async def download_video(self, post: YouTubePost, size_limit: int) -> Path:
        await asyncio.to_thread(VIDEO_DIR.mkdir, parents=True, exist_ok=True)
        path = VIDEO_DIR / f"yt_{post.video_id}.mp4"

        try:  # cache
            st = path.stat()
            if 0 < st.st_size <= size_limit:
                os.utime(path, None)
                return path
        except OSError:
            pass

        try:
            await self._fetch_video(post.stream_url, path, size_limit)
        except (ValueError, aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            _log(f"tải video lỗi {post.video_id} {_short(post.stream_url)} -> {_err(e)}")
            raise ValueError("Không tải được video.") from e

        await asyncio.to_thread(self._cleanup_cache)
        return path

    async def resolve_direct_url(self, url: str) -> str:
        """playerStreamUrl là link rút gọn (redirect). Dùng HEAD theo redirect để lấy
        link gốc. Nếu HEAD bị từ chối thì thử GET (chỉ đọc header, không tải nội dung);
        thất bại hết thì dùng link ban đầu."""
        timeout = aiohttp.ClientTimeout(total=10)
        for method in ("head", "get"):
            try:
                async with getattr(self.session, method)(
                    url, allow_redirects=True, timeout=timeout
                ) as r:
                    final = str(r.url)
                    if r.status < 400 and final.startswith("http"):
                        return final
                    _log(f"{method.upper()} {_short(url)} -> HTTP {r.status}")
            except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                _log(f"{method.upper()} lấy link gốc lỗi {_short(url)} -> {_err(e)}")
        return url

    async def suppress_embed(self, message: discord.Message):
        try:
            await message.edit(suppress=True)
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            pass

    # ---------- sự kiện ----------
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        if message.guild.id in self.disabled_guilds:
            return

        match = YT_PATTERN.search(message.content)
        if not match:
            return

        video_id = match.group(1)

        if message.id in self.processing:
            return
        self.processing.add(message.id)

        try:
            post = await self.get_post(video_id)
            size_limit = max(message.guild.filesize_limit, UPLOAD_LIMIT)

            _t1 = time.monotonic()
            try:
                path = await self.download_video(post, size_limit)
            except ValueError:
                path = None
            post.video_ms = (time.monotonic() - _t1) * 1000

            if path is not None:
                filename = f"yt_{video_id}.mp4"
                view = YouTubeView(post, video_name=filename)
                await message.reply(
                    view=view,
                    file=discord.File(path, filename=filename),
                    mention_author=False,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            elif OVERSIZE_MODE == "embed":
                # Không tải được / quá nặng -> lấy link gốc (HEAD) rồi nhúng vào khung
                post.embed_url = await self.resolve_direct_url(post.stream_url)
                post.embedded = True
                await message.reply(
                    view=YouTubeView(post),
                    mention_author=False,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            else:
                # Gửi link embed của Koutube
                await message.reply(
                    f"{KOUTUBE_WATCH}?v={video_id}",
                    mention_author=False,
                )
            await self.suppress_embed(message)

        except ValueError as e:
            _log(f"xử lý {video_id} thất bại -> {_err(e)}")
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            _log(f"lỗi mạng khi xử lý {video_id} -> {_err(e)}")
        except discord.HTTPException as e:
            _log(f"Discord từ chối khi gửi {video_id} -> HTTP {e.status}, code {e.code}: {e.text}")
        finally:
            self.processing.discard(message.id)

    @commands.hybrid_command(
        name="youtube",
        description="Bật/tắt tự động gửi video khi có link YouTube",
    )
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    @app_commands.describe(state="Bật hoặc tắt (bỏ trống để đổi trạng thái)")
    @app_commands.choices(
        state=[
            app_commands.Choice(name="Bật", value="on"),
            app_commands.Choice(name="Tắt", value="off"),
        ]
    )
    async def youtube_toggle(self, ctx: commands.Context, state: str | None = None):
        guild_id = ctx.guild.id
        currently_on = guild_id not in self.disabled_guilds

        if state is None:
            enable = not currently_on
        else:
            enable = state.lower() in ("on", "bat", "bật", "true", "1")

        if enable:
            self.disabled_guilds.discard(guild_id)
        else:
            self.disabled_guilds.add(guild_id)
        await self.save_settings()

        await ctx.reply(
            "✅ Đã **bật** tự động gửi YouTube trong server này."
            if enable
            else "⛔ Đã **tắt** tự động gửi YouTube trong server này.",
            mention_author=False,
            ephemeral=True,
        )

    @youtube_toggle.error
    async def youtube_toggle_error(self, ctx: commands.Context, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.reply(
                "❌ Bạn cần quyền **Manage Server** để dùng lệnh này.",
                ephemeral=True,
            )
        elif isinstance(error, commands.NoPrivateMessage):
            await ctx.reply("❌ Lệnh này chỉ dùng trong server.", ephemeral=True)
        else:
            raise error


async def setup(bot: commands.Bot):
    await bot.add_cog(YouTubeCog(bot))
