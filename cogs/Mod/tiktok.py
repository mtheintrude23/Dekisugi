# cogs/tiktok.py

import asyncio
import io
import json
import os
import re
import hashlib
import secrets
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands


API_URL = "https://www.tikwm.com/api/"  # API dự phòng (tikwm)
VERVOX_BASE = "https://vervox.app"
VERVOX_API_URL = f"{VERVOX_BASE}/api/tools/tiktok-downloader"
VERVOX_HEADERS = {
    "Origin": VERVOX_BASE,
    "Referer": f"{VERVOX_BASE}/tools/",
}
TOKVID_BASE = "https://tokvid.io"
TOKVID_API_URL = f"{TOKVID_BASE}/api/download/info"
TOKVID_HEADERS = {
    "Origin": TOKVID_BASE,
    "Referer": f"{TOKVID_BASE}/vi/",
}
# Các instance cobalt (API công khai): chỉ trả link video, không có mô tả/số liệu
COBALT_INSTANCES = [
    {
        "name": "rue-cobalt",
        "url": "https://rue-cobalt.xenon.zone/",
        "headers": {
            "Accept": "application/json",
            "Origin": "https://cobalt.xenon.zone",
            "Referer": "https://cobalt.xenon.zone/",
        },
    },
    {
        "name": "cjs-cobalt",
        "url": "https://cobaltapi.cjs.nz/",
        "headers": {"Accept": "application/json"},
    },
]
COBALT_FILENAME_RE = re.compile(r"^tiktok_(.+)_(\d+)\.mp4$", re.IGNORECASE)
SSSTIK_BASE = "https://ssstiktok.me"
SSSTIK_API_URL = f"{SSSTIK_BASE}/api/download"
SSSTIK_HEADERS = {
    "Accept": "*/*",
    "Origin": SSSTIK_BASE,
    "Referer": f"{SSSTIK_BASE}/vi/",
}
SSSTIK_URL_RE = re.compile(r"tiktok\.com/@([^/]+)/video/(\d+)")
TIKTOK_CDN_HEADERS = {"Referer": "https://www.tiktok.com/"}
# ---- Bật/tắt in log ra console (True = in, False = tắt) ----
LOG_ERRORS = True       # lỗi tải video/ảnh, lỗi mạng, Discord từ chối gửi...
LOG_API_ERRORS = True   # dòng "API xxx lỗi sau ... ms" (hay lặp khi có API chết)
TIKWM_IMAGE_WAIT = 2.5  # giây chờ tikwm xác nhận có "images" (bài ảnh) trước khi gửi video
# ---- Ảnh động (live photo): tải mp4 rồi đổi sang GIF bằng ffmpeg ----
LIVE_MAX_SIZE = 20 * 1024 * 1024   # tối đa mỗi mp4 tải về
GIF_MAX_SIZE = 20 * 1024 * 1024    # GIF lớn hơn mức này thì gửi mp4 thay thế
GIF_FPS = 12
GIF_WIDTH = 480                    # rộng tối đa (px)
GIF_TIMEOUT = 60                   # giây cho mỗi lần ffmpeg
API_TIMEOUT = 15  # mỗi API chờ tối đa 15s rồi bỏ để API kia lên thay
_CHROME_UA   = (
    "Mozilla/5.0 (Linux; Android 16) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/157.0.0.0 Mobile Safari/537.36"
)
REQUEST_TIMEOUT = 30
SETTINGS_FILE = Path(__file__).with_name("tiktok_settings.json")
MAX_IMAGES = 10  # MediaGallery và 1 tin nhắn tối đa 10 mục/file
MAX_IMAGE_SIZE = 10 * 1024 * 1024

VIDEO_DIR = Path("/home/container/video")  # thư mục cache video
UPLOAD_LIMIT = 20 * 1024 * 1024  # giới hạn upload tối thiểu (Discord đã nâng lên 20MB)
VIDEO_TIMEOUT = 120  # tải video có thể lâu hơn request API
VIDEO_CACHE_MAX_AGE = 24 * 60 * 60  # xóa video/ảnh cache cũ hơn 24h
# Cache thông tin bài đăng + ảnh: gặp lại link thì không gọi API nữa (tránh bị limit)
META_DIR = VIDEO_DIR / "meta"        # <sha1>.json: thông tin bài đăng
IMG_CACHE_DIR = VIDEO_DIR / "images"  # <post_id>/: ảnh, GIF + manifest.json
POST_CACHE_TTL = 12 * 60 * 60        # số liệu (tim, bình luận...) cũ tối đa 12 giờ
POST_CACHE_FIELDS = (
    "post_id", "nickname", "author_name", "author_url", "avatar_url", "caption",
    "video_url", "video_candidates", "music_url", "images", "live_images",
    "like_count", "comment_count", "share_count", "repost_count",
)

IMAGE_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}

TIKTOK_PATTERN = re.compile(
    r"https?://(?:www\.|m\.|vm\.|vt\.)?tiktok\.com/[^\s<>]+",
    re.IGNORECASE,
)

HASHTAG_PATTERN = re.compile(r"#(\w+)")


def _find_ffmpeg() -> str | None:
    """ffmpeg cài sẵn trên máy; nếu không có thì thử bản đi kèm gói pip imageio-ffmpeg."""
    path = shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _log(msg: str, api: bool = False) -> None:
    """In ra console (kèm giờ) để biết lỗi nằm ở đâu mà sửa.
    api=True: dòng lỗi của từng API lấy thông tin (bật/tắt bằng LOG_API_ERRORS)."""
    if not (LOG_API_ERRORS if api else LOG_ERRORS):
        return
    print(f"[tiktok {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _err(e: BaseException) -> str:
    text = str(e)
    return f"{type(e).__name__}: {text}" if text else type(e).__name__


def _short(u: str, n: int = 110) -> str:
    return u if len(u) <= n else u[:n] + "…"


def _fmt_times(d: dict) -> str:
    return "\n".join(f"`{k}`: {v}" for k, v in d.items()) or "N/A"


def _swallow(t: "asyncio.Task") -> None:
    """Đọc lỗi của task nền để asyncio không báo 'exception never retrieved'."""
    if not t.cancelled():
        t.exception()


def _format_caption(text: str) -> str:
    """In đậm mỗi hashtag và lồng URL TikTok tag để hiện màu xanh.

    #funny  →  **[#funny](https://www.tiktok.com/tag/funny)**
    """
    return HASHTAG_PATTERN.sub(
        lambda m: f"**[#{m.group(1)}](https://www.tiktok.com/tag/{m.group(1)})**",
        text,
    )


def _fmt_count(n: int) -> str:
    """Dưới 10k giữ nguyên, từ 10k trở lên mới làm tròn.
    10000 → 10k, 128488 → 128.5k, 1200000 → 1.2M
    """
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 10_000:
        v = n / 1_000
        s = f"{v:.1f}"
        return (s.rstrip("0").rstrip(".") + "k") if s.endswith("0") else s + "k"
    return str(n)


def _find_key(obj, keys):
    """Dò đệ quy, trả về giá trị không rỗng đầu tiên của một trong các key."""
    if isinstance(obj, dict):
        for k in keys:
            v = obj.get(k)
            if v not in (None, "", [], {}):
                return v
        for v in obj.values():
            r = _find_key(v, keys)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_key(v, keys)
            if r is not None:
                return r
    return None


@dataclass
class TikTokPost:
    post_id: str
    nickname: str
    author_name: str
    author_url: str
    avatar_url: str | None
    caption: str
    video_url: str | None = None
    video_candidates: list[str] = field(default_factory=list)
    music_url: str | None = None
    images: list[str] = field(default_factory=list)
    # Ảnh động (live photo): link video mp4 ngắn của từng ảnh -> nhúng thẳng, không tải
    live_images: list[str] = field(default_factory=list)
    response_time_ms: float = 0.0  # thời gian phản hồi API (ms)
    like_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    repost_count: int = 0
    source: str = ""        # API trả lời NHANH NHẤT (khớp với response_time_ms)
    meta_source: str = ""   # API cung cấp mô tả/số liệu khi bài từ cobalt được bổ sung
    video_source: str = ""  # nguồn thực sự đã tải video (hoặc "cache")
    # Thời gian từng API / từng nguồn tải (để xem ai nhanh thật)
    api_times: dict = field(default_factory=dict, repr=False)
    dl_times: dict = field(default_factory=dict, repr=False)
    # True = chỉ có link video (cobalt), thiếu mô tả/số liệu -> bổ sung sau
    minimal: bool = False
    # Các API còn lại (đang chạy hoặc đã xong) -> dùng để đua tải video
    extra_tasks: list[asyncio.Task] = field(default_factory=list, repr=False)
    # Task của tikwm (nếu tikwm không phải API thắng) -> để kiểm tra có "images" không
    tikwm_task: "asyncio.Task | None" = field(default=None, repr=False)

    @property
    def is_images(self) -> bool:
        return bool(self.images)


class TikTokView(discord.ui.LayoutView):
    def __init__(
        self,
        post: TikTokPost,
        original_url: str,
        image_names: list[str] | None = None,
        live_names: list[str] | None = None,
        video_name: str | None = None,
    ):
        super().__init__(timeout=None)
        self._response_ms = post.response_time_ms
        self._post = post
        self._video_ms: float | None = None  # đo lúc gửi tin nhắn, xem TikTokCog

        # Dạng: Nickname ([@unique_id](link)), chỉ @unique_id là link
        nickname = discord.utils.escape_markdown(post.nickname)
        username = post.author_name
        header = discord.ui.TextDisplay(
            f"### {nickname} ([@{username}]({post.author_url}))"
        )
        raw_caption = post.caption[:1500] if post.caption else ""
        body = discord.ui.TextDisplay(
            _format_caption(raw_caption) if raw_caption else "*Không có mô tả*"
        )

        # Avatar người đăng làm thumbnail (Section bên phải)
        if post.avatar_url:
            top_items = [
                discord.ui.Section(
                    header,
                    body,
                    accessory=discord.ui.Thumbnail(post.avatar_url),
                )
            ]
        else:
            top_items = [header, body]

        # Bài ảnh: ảnh thường + ảnh động (GIF/mp4 tải về) tách thành 2 khối có mô tả
        is_photo = bool(image_names or live_names)

        media_components: list = []
        if is_photo:
            if image_names:
                if live_names:
                    media_components.append(discord.ui.TextDisplay("**`Image`**"))
                media_components.append(
                    discord.ui.MediaGallery(
                        *(
                            discord.MediaGalleryItem(
                                f"attachment://{name}",
                                description=f"Ảnh {i}/{len(image_names)}",
                                spoiler=False,
                            )
                            for i, name in enumerate(image_names, start=1)
                        )
                    )
                )
            if live_names:
                if image_names:
                    media_components.append(discord.ui.Separator())
                media_components.append(discord.ui.TextDisplay("**`Live Photo`**"))
                media_components.append(
                    discord.ui.MediaGallery(
                        *(
                            discord.MediaGalleryItem(
                                f"attachment://{name}",
                                description=f"Ảnh động {i}/{len(live_names)}",
                                spoiler=False,
                            )
                            for i, name in enumerate(live_names, start=1)
                        )
                    )
                )
        else:
            # Video đã tải về -> attachment://, nếu không thì dùng URL gốc
            media_components.append(
                discord.ui.MediaGallery(
                    discord.MediaGalleryItem(
                        f"attachment://{video_name}" if video_name else post.video_url,
                        description="Tiktok Video Downloader",
                        spoiler=False,
                    )
                )
            )

        buttons = discord.ui.ActionRow()

        if is_photo:
            if post.music_url:
                buttons.add_item(
                    discord.ui.Button(
                        label="Nhạc",
                        emoji="🎵",
                        style=discord.ButtonStyle.link,
                        url=post.music_url,
                    )
                )

        buttons.add_item(
            discord.ui.Button(
                label="Bài gốc" if is_photo else "Video gốc",
                emoji="🔗",
                style=discord.ButtonStyle.link,
                url=original_url,
            )
        )

        info_btn = discord.ui.Button(
            label="Info",
            emoji="ℹ️",
            style=discord.ButtonStyle.secondary,
        )
        info_btn.callback = self._on_info
        buttons.add_item(info_btn)

        footers=discord.ui.TextDisplay("-# Copyright © 2026 nthanhtai01.06 (Terry T). All Rights Reserved.")

        _gap = "\u2003" * 3  # em-space × 3
        stats = discord.ui.TextDisplay(
            f"<:heart:1573318747572146216> **{_fmt_count(post.like_count)}**{_gap}"
            f"<:comment:1573318741964357702> **{_fmt_count(post.comment_count)}**{_gap}"
            f"<:repost:1573318744766419055> **{_fmt_count(post.repost_count)}**{_gap}"
            f"<:share:1573318750860615722> **{_fmt_count(post.share_count)}**"
        )

        container = discord.ui.Container(
            *top_items,
            discord.ui.Separator(),
            *media_components,
            discord.ui.Separator(),
            stats,
            discord.ui.Separator(),
            buttons,
            discord.ui.Separator(),
            footers,
        )

        self.add_item(container)

    async def _on_info(self, interaction: discord.Interaction) -> None:
        ms = self._response_ms
        ping_text = f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.2f} s"
        p = self._post

        info_view = discord.ui.LayoutView(timeout=None)
        info_view.add_item(discord.ui.Container(
            discord.ui.TextDisplay(
                "### ℹ️ nthanhtai machine api v2\n"
                f"⏱️ **Thời gian phản hồi:** `{ping_text}`\n"
                f"⚡ **API trả lời nhanh nhất:** `{p.source or 'N/A'}`\n"
                f"📡 **Nguồn mô tả/số liệu:** `{p.meta_source or ('N/A' if p.minimal else p.source) or 'N/A'}`\n\n"
                f"**Tốc độ từng API:**\n{_fmt_times(p.api_times)}"
            ),
            discord.ui.Separator(),
            discord.ui.TextDisplay(
                "### 📊 nthanhtai info video machine\n"
                + (
                    f"🎬 **Nguồn video:** `{p.video_source or 'N/A'}`\n"
                    f"**Tốc độ tải từng nguồn:**\n{_fmt_times(p.dl_times)}\n"
                    f"⏱️ **Thời gian xử lý video:** `"
                    + (f"{self._video_ms:.0f} ms`" if self._video_ms is not None and self._video_ms < 1000
                       else f"{self._video_ms / 1000:.2f} s`" if self._video_ms is not None
                       else "N/A`")
                )
            ),
            accent_colour=0x5865F2,
        ))
        await interaction.response.send_message(view=info_view, ephemeral=True)


class TikTokCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.session: aiohttp.ClientSession | None = None
        self.processing: set[int] = set()
        self.disabled_guilds: set[int] = set()
        self._ffmpeg_sem = asyncio.Semaphore(2)  # tối đa 2 ffmpeg chạy cùng lúc
        self._warned_ffmpeg = False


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
        # Báo ngay lúc khởi động có ffmpeg hay không (dùng để đổi ảnh động sang GIF)
        _log(f"ffmpeg: {_find_ffmpeg() or 'KHÔNG CÓ -> ảnh động sẽ gửi dạng mp4'}")
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            headers={"User-Agent": _CHROME_UA},
        )

    async def cog_unload(self):
        if self.session and not self.session.closed:
            await self.session.close()

    async def get_post(self, url: str) -> TikTokPost:
        """Gọi song song 6 API: vervox, tokvid, tikwm, ssstiktok, cobalt x2. API nào trả
        kết quả hợp lệ trước thì dùng ngay. Các API còn lại gắn vào post.extra_tasks để
        lúc tải video đua luôn tất cả các nguồn.
        Chỉ tikwm có "images" (bài ảnh): nếu tikwm không phải API thắng thì task của nó
        được giữ ở post.tikwm_task để on_message kiểm tra (xem _tikwm_images).
        Nếu cobalt thắng (chỉ có link video) thì post.minimal=True và phần mô tả/số
        liệu được bổ sung sau từ API lấy thông tin (xem _enrich_post)."""
        if not self.session or self.session.closed:
            raise RuntimeError("HTTP session chưa sẵn sàng.")

        timings: dict[str, str] = {}
        tasks = [
            asyncio.create_task(self._timed("vervox", self._get_post_vervox(url), timings)),
            asyncio.create_task(self._timed("tokvid", self._get_post_tokvid(url), timings)),
            asyncio.create_task(self._timed("tikwm", self._get_post_tikwm(url), timings)),
            asyncio.create_task(self._timed("ssstiktok", self._get_post_ssstiktok(url), timings)),
            *(
                asyncio.create_task(
                    self._timed(
                        inst["name"], self._get_post_cobalt(url, inst), timings
                    )
                )
                for inst in COBALT_INSTANCES
            ),
        ]
        tikwm_task = tasks[2]
        pending = set(tasks)
        last_exc: BaseException | None = None
        try:
            while pending:
                done, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for t in done:
                    if t.cancelled():
                        continue
                    try:
                        post = t.result()
                    except Exception as e:  # API này lỗi -> chờ các API còn lại
                        last_exc = e
                        continue

                    others = [x for x in tasks if x is not t]
                    for o in others:
                        o.add_done_callback(_swallow)
                        if post.is_images and not o.done():
                            o.cancel()
                    post.api_times = timings  # dict dùng chung, các API sau sẽ ghi thêm
                    if not post.is_images:
                        post.extra_tasks = others
                        if t is not tikwm_task:
                            post.tikwm_task = tikwm_task
                    return post
        except BaseException:
            for t in tasks:
                if not t.done():
                    t.cancel()
            raise

        if isinstance(last_exc, (ValueError, aiohttp.ClientError, asyncio.TimeoutError)):
            raise last_exc
        raise ValueError("Không thể lấy thông tin bài đăng.")

    async def _tikwm_images(
        self, post: TikTokPost, timeout: float = TIKWM_IMAGE_WAIT
    ) -> TikTokPost | None:
        """Chờ tối đa `timeout` giây kết quả tikwm. Nếu tikwm có "images" thì đó là bài
        ảnh -> trả về post của tikwm. Ngược lại (video / lỗi / quá hạn) trả None."""
        t = post.tikwm_task
        if t is None or t.cancelled():
            return None
        try:
            result = await asyncio.wait_for(asyncio.shield(t), timeout=timeout)
        except asyncio.CancelledError:
            if t.cancelled():
                return None
            raise
        except Exception:
            return None  # lỗi hoặc quá hạn -> coi là video
        return result if result.is_images else None

    @staticmethod
    async def _check(response: "aiohttp.ClientResponse") -> None:
        """Như raise_for_status nhưng kèm đoạn đầu nội dung phản hồi để biết vì sao
        bị chặn (vd: trang Cloudflare, JSON báo lỗi...)."""
        if response.status >= 400:
            try:
                body = (await response.text())[:200].replace("\n", " ")
            except Exception:
                body = ""
            server = response.headers.get("Server", "")
            raise ValueError(
                f"HTTP {response.status} {response.reason} "
                f"[server={server or '?'}] body={body!r}"
            )

    @staticmethod
    async def _timed(name: str, coro, timings: dict) -> TikTokPost:
        """Chạy 1 API và ghi lại thời gian (hoặc lỗi/hủy) vào timings."""
        t0 = time.monotonic()
        try:
            result = await coro
            timings[name] = f"{(time.monotonic() - t0) * 1000:.0f} ms"
            return result
        except asyncio.CancelledError:
            timings.setdefault(name, "hủy")
            raise
        except Exception as e:
            ms = (time.monotonic() - t0) * 1000
            timings[name] = f"lỗi ({ms:.0f} ms)"
            _log(f"API {name} lỗi sau {ms:.0f} ms -> {_err(e)}", api=True)
            raise

    async def _enrich_post(self, post: TikTokPost, timeout: float = 3.0) -> None:
        """Bài từ cobalt chỉ có video: chờ tối đa `timeout` giây để lấy mô tả, tên,
        avatar, số liệu từ API lấy thông tin (vervox/tokvid/tikwm)."""
        if not post.minimal:
            return

        remaining = set(post.extra_tasks)
        end = time.monotonic() + timeout
        try:
            while remaining:
                done = {t for t in remaining if t.done()}
                if not done:
                    left = end - time.monotonic()
                    if left <= 0:
                        break
                    done, _ = await asyncio.wait(
                        remaining, timeout=left, return_when=asyncio.FIRST_COMPLETED
                    )
                    if not done:
                        break
                remaining -= done

                for t in done:
                    if t.cancelled():
                        continue
                    try:
                        other = t.result()
                    except Exception:
                        continue
                    if other.minimal or other.is_images:
                        continue

                    post.meta_source = other.source
                    post.nickname = other.nickname
                    post.author_name = other.author_name
                    post.author_url = other.author_url
                    post.avatar_url = other.avatar_url
                    post.caption = other.caption
                    post.music_url = other.music_url
                    post.like_count = other.like_count
                    post.comment_count = other.comment_count
                    post.share_count = other.share_count
                    post.repost_count = other.repost_count
                    post.minimal = False
                    return
        finally:
            for t in post.extra_tasks:
                if t is not post.tikwm_task and not t.done():
                    t.cancel()

    async def _get_post_cobalt(self, url: str, inst: dict) -> TikTokPost:
        _t0 = time.monotonic()
        async with self.session.post(
            inst["url"],
            json={"url": url},
            headers=inst["headers"],
            timeout=aiohttp.ClientTimeout(total=API_TIMEOUT),
        ) as response:
            await self._check(response)
            result = await response.json(content_type=None)
        _response_ms = (time.monotonic() - _t0) * 1000

        status = result.get("status")
        video_url = result.get("url")
        if status not in ("tunnel", "redirect") or not isinstance(video_url, str) or not video_url:
            # "picker" (bài ảnh) hoặc "error" -> bỏ qua nguồn này
            raise ValueError(f"{inst['name']}: status {status}")

        # Tên file dạng tiktok_<username>_<id>.mp4
        author_name, post_id = "tiktok", uuid.uuid4().hex
        m = COBALT_FILENAME_RE.match(str(result.get("filename") or ""))
        if m:
            author_name, post_id = m.group(1), m.group(2)

        return TikTokPost(
            post_id=post_id,
            nickname=author_name,
            author_name=author_name,
            author_url=f"https://www.tiktok.com/@{author_name}",
            avatar_url=None,
            caption="",
            video_url=video_url,
            video_candidates=[video_url],
            music_url=None,
            images=[],
            response_time_ms=_response_ms,
            source=inst["name"],
            minimal=True,
        )

    async def _get_post_ssstiktok(self, url: str) -> TikTokPost:
        _t0 = time.monotonic()
        # `pt` là tham số trang gửi kèm (dạng <timestamp>.<8 hex>.<24 hex>).
        # Chưa biết trang tạo/kiểm tra nó thế nào nên tạo theo đúng dạng đó;
        # nếu API từ chối thì nguồn này chỉ báo lỗi và bị bỏ qua.
        pt = f"{int(time.time())}.{secrets.token_hex(4)}.{secrets.token_hex(12)}"
        async with self.session.post(
            SSSTIK_API_URL,
            data={"url": url, "pt": pt},
            headers=SSSTIK_HEADERS,
            timeout=aiohttp.ClientTimeout(total=API_TIMEOUT),
        ) as response:
            await self._check(response)
            result = await response.json(content_type=None)
        _response_ms = (time.monotonic() - _t0) * 1000

        data = result.get("data") or {}
        if not result.get("success") or data.get("type") != "video":
            raise ValueError("ssstiktok: không có video.")

        # cdn_mp4 (ssscdn) tải được từ server; video_url là link TikTok trực tiếp, hay bị
        # 403 khi tải từ IP khác trình duyệt -> chỉ dùng khi không có cdn_mp4.
        candidates: list[str] = []
        cdn = result.get("cdn_mp4")
        if isinstance(cdn, str) and cdn:
            candidates.append(cdn)
        else:
            direct = data.get("video_url")
            if isinstance(direct, str) and direct:
                candidates.append(direct)
        if not candidates:
            raise ValueError("ssstiktok: không có đường dẫn video.")

        author_name = str(data.get("uploader") or "tiktok")
        post_id = ""
        m = SSSTIK_URL_RE.search(str(data.get("url") or ""))
        if m:
            author_name, post_id = m.group(1), m.group(2)
        post_id = post_id or uuid.uuid4().hex

        def _int(key: str) -> int:
            try:
                return int(data.get(key) or 0)
            except (TypeError, ValueError):
                return 0

        return TikTokPost(
            post_id=post_id,
            nickname=str(data.get("uploader") or author_name),
            author_name=author_name,
            author_url=f"https://www.tiktok.com/@{author_name}",
            avatar_url=None,
            caption=str(data.get("title") or ""),
            video_url=candidates[0],
            video_candidates=candidates,
            music_url=data.get("music_url") or None,
            images=[],
            response_time_ms=_response_ms,
            source="ssstiktok",
            like_count=_int("likes"),
            comment_count=_int("comments"),
            share_count=0,
            repost_count=0,
        )

    async def _get_post_tokvid(self, url: str) -> TikTokPost:
        _t0 = time.monotonic()
        async with self.session.post(
            TOKVID_API_URL,
            json={"url": url},
            headers=TOKVID_HEADERS,
            timeout=aiohttp.ClientTimeout(total=API_TIMEOUT),
        ) as response:
            await self._check(response)
            result = await response.json(content_type=None)
        _response_ms = (time.monotonic() - _t0) * 1000

        data = result.get("data") or {}
        if data.get("type") not in (None, "video"):
            raise ValueError("tokvid: không phải video.")

        video = data.get("video") or {}
        candidates: list[str] = []
        # Ưu tiên bản không logo, rồi tới bản thường
        for key in ("downloadUrlNoWatermark", "downloadUrl"):
            u = video.get(key)
            if isinstance(u, str) and u and u not in candidates:
                candidates.append(u)
        if not candidates:
            raise ValueError("tokvid: không có đường dẫn video.")

        author = data.get("author") or {}
        author_name = str(author.get("username") or "tiktok")
        nickname = str(author.get("nickname") or author_name)
        post_id = re.sub(r"\W", "", str(data.get("id") or "")) or uuid.uuid4().hex

        stats = data.get("stats") or {}

        def _int(key: str) -> int:
            try:
                return int(stats.get(key) or 0)
            except (TypeError, ValueError):
                return 0

        return TikTokPost(
            post_id=post_id,
            nickname=nickname,
            author_name=author_name,
            author_url=f"https://www.tiktok.com/@{author_name}",
            avatar_url=author.get("avatar") or None,
            caption=str(data.get("title") or data.get("description") or ""),
            video_url=candidates[0],
            video_candidates=candidates,
            music_url=None,
            images=[],
            response_time_ms=_response_ms,
            source="tokvid",
            like_count=_int("likes"),
            comment_count=_int("comments"),
            share_count=_int("shares"),
            repost_count=0,
        )

    async def _get_post_vervox(self, url: str) -> TikTokPost:
        _t0 = time.monotonic()
        async with self.session.post(
            VERVOX_API_URL,
            json={"url": url, "turnstileToken": ""},
            headers=VERVOX_HEADERS,
            timeout=aiohttp.ClientTimeout(total=API_TIMEOUT),
        ) as response:
            await self._check(response)
            result = await response.json(content_type=None)
        _response_ms = (time.monotonic() - _t0) * 1000

        meta = result.get("metadata") or {}
        download = result.get("downloadUrl")
        if not meta or not isinstance(download, str) or not download:
            raise ValueError("vervox: không có dữ liệu video.")

        # downloadUrl là đường dẫn tương đối -> ghép domain
        video_url = download if download.startswith("http") else f"{VERVOX_BASE}{download}"

        author_name = str(meta.get("authorUsername") or "tiktok")
        nickname = str(meta.get("authorNickname") or author_name)
        post_id = re.sub(r"\W", "", str(meta.get("videoId") or "")) or uuid.uuid4().hex

        def _int(key: str) -> int:
            try:
                return int(meta.get(key) or 0)
            except (TypeError, ValueError):
                return 0

        return TikTokPost(
            post_id=post_id,
            nickname=nickname,
            author_name=author_name,
            author_url=f"https://www.tiktok.com/@{author_name}",
            avatar_url=meta.get("authorAvatarUrl") or None,
            caption=str(meta.get("title") or ""),
            video_url=video_url,
            video_candidates=[video_url],
            music_url=None,
            images=[],
            response_time_ms=_response_ms,
            source="vervox",
            like_count=_int("likeCount"),
            comment_count=_int("commentCount"),
            share_count=_int("shareCount"),
            repost_count=0,
        )

    async def _get_post_tikwm(self, url: str) -> TikTokPost:
        _t0 = time.monotonic()
        async with self.session.post(
            API_URL,
            data={"url": url, "hd": "1"},
            timeout=aiohttp.ClientTimeout(total=API_TIMEOUT),
        ) as response:
            await self._check(response)
            result = await response.json(content_type=None)
        _response_ms = (time.monotonic() - _t0) * 1000

        if result.get("code") != 0:
            raise ValueError("Không thể lấy thông tin bài đăng.")

        data = result.get("data") or {}

        author = data.get("author") or {}
        author_name = str(author.get("unique_id") or "tiktok")
        nickname = str(author.get("nickname") or author_name)

        avatar_url = author.get("avatar") or None
        if avatar_url and avatar_url.startswith("/"):
            avatar_url = f"https://www.tikwm.com{avatar_url}"

        images = [u for u in (data.get("images") or []) if isinstance(u, str) and u]
        live_images = [
            u for u in (data.get("live_images") or []) if isinstance(u, str) and u
        ]

        video_url = None
        candidates: list[str] = []
        if not images:
            for key in ("play",):
                u = data.get(key)
                if isinstance(u, str) and u and u not in candidates:
                    candidates.append(u)
            if not candidates:
                raise ValueError("Không tìm thấy đường dẫn video.")
            video_url = candidates[0]

        post_id = re.sub(r"\W", "", str(data.get("id") or "")) or uuid.uuid4().hex

        def _int(key: str) -> int:
            try:
                return int(data.get(key) or 0)
            except (TypeError, ValueError):
                return 0

        return TikTokPost(
            post_id=post_id,
            nickname=nickname,
            author_name=author_name,
            author_url=f"https://www.tiktok.com/@{author_name}",
            avatar_url=avatar_url,
            caption=str(data.get("title") or data.get("desc") or ""),
            video_url=video_url,
            video_candidates=candidates,
            music_url=data.get("music") or None,
            images=images[:MAX_IMAGES],
            live_images=live_images[:MAX_IMAGES],
            response_time_ms=_response_ms,
            source="tikwm",
            like_count=_int("digg_count"),
            comment_count=_int("comment_count"),
            share_count=_int("share_count"),
            repost_count=_int("repost_count") or _int("collect_count"),
        )

    async def _download_image(self, index: int, url: str) -> discord.File:
        async with self.session.get(url) as response:
            response.raise_for_status()

            content_type = response.content_type.lower()
            ext = IMAGE_EXTENSIONS.get(content_type, "jpg")

            if (
                response.content_length is not None
                and response.content_length > MAX_IMAGE_SIZE
            ):
                raise ValueError("Ảnh quá lớn.")

            buffer = bytearray()
            async for chunk in response.content.iter_chunked(64 * 1024):
                buffer.extend(chunk)
                if len(buffer) > MAX_IMAGE_SIZE:
                    raise ValueError("Ảnh quá lớn.")

        if not buffer:
            raise ValueError("Ảnh rỗng.")

        return discord.File(io.BytesIO(bytes(buffer)), filename=f"image_{index}.{ext}")

    async def download_images(
        self, urls: list[str], size_limit: int
    ) -> list[discord.File]:
        results = await asyncio.gather(
            *(self._download_image(i, u) for i, u in enumerate(urls, start=1)),
            return_exceptions=True,
        )

        files: list[discord.File] = []
        total = 0

        for i, item in enumerate(results, start=1):
            if isinstance(item, BaseException):
                _log(f"tải ảnh {i} lỗi {_short(urls[i - 1])} -> {_err(item)}")
                continue

            size = item.fp.getbuffer().nbytes

            # Không vượt giới hạn upload của server
            if total + size > size_limit:
                _log(f"bỏ ảnh {i}: vượt giới hạn upload ({total + size} > {size_limit})")
                continue

            total += size
            files.append(item)

        if not files:
            raise ValueError("Không tải được ảnh nào.")

        return files

    async def _mp4_to_gif(self, mp4: bytes) -> bytes | None:
        """Đổi mp4 -> GIF bằng ffmpeg. Trả None nếu không có ffmpeg hoặc lỗi."""
        ffmpeg = _find_ffmpeg()
        if not ffmpeg:
            if not self._warned_ffmpeg:
                self._warned_ffmpeg = True
                _log(
                    "không tìm thấy ffmpeg -> gửi ảnh động dạng mp4 "
                    "(cài ffmpeg hoặc thêm gói pip 'imageio-ffmpeg' để đổi sang GIF)"
                )
            return None

        tmpdir = await asyncio.to_thread(tempfile.mkdtemp, prefix="live_")
        try:
            src, dst = Path(tmpdir) / "in.mp4", Path(tmpdir) / "out.gif"
            await asyncio.to_thread(src.write_bytes, mp4)
            vf = (
                f"fps={GIF_FPS},scale='min({GIF_WIDTH},iw)':-2:flags=lanczos,"
                "split[s0][s1];[s0]palettegen=max_colors=128[p];"
                "[s1][p]paletteuse=dither=bayer:bayer_scale=3"
            )
            async with self._ffmpeg_sem:
                proc = await asyncio.create_subprocess_exec(
                    ffmpeg, "-y", "-loglevel", "error", "-i", str(src),
                    "-vf", vf, "-loop", "0", str(dst),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                try:
                    _, stderr = await asyncio.wait_for(proc.communicate(), timeout=GIF_TIMEOUT)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
                    raise ValueError("ffmpeg quá thời gian")
            if proc.returncode != 0:
                raise ValueError(f"ffmpeg lỗi: {stderr.decode(errors='ignore')[:200]}")
            return await asyncio.to_thread(dst.read_bytes)
        except (ValueError, OSError) as e:
            _log(f"đổi mp4 -> gif lỗi -> {_err(e)}")
            return None
        finally:
            await asyncio.to_thread(shutil.rmtree, tmpdir, True)

    async def _download_live(self, index: int, url: str) -> discord.File:
        async with self.session.get(
            url,
            headers=self._video_headers(url),
            timeout=aiohttp.ClientTimeout(total=VIDEO_TIMEOUT),
        ) as r:
            if r.status >= 400:
                raise ValueError(f"HTTP {r.status} {r.reason}")
            if r.content_length is not None and r.content_length > LIVE_MAX_SIZE:
                raise ValueError("Ảnh động quá lớn.")
            buf = bytearray()
            async for chunk in r.content.iter_chunked(64 * 1024):
                buf.extend(chunk)
                if len(buf) > LIVE_MAX_SIZE:
                    raise ValueError("Ảnh động quá lớn.")
        if not buf:
            raise ValueError("Ảnh động rỗng.")

        mp4 = bytes(buf)
        gif = await self._mp4_to_gif(mp4)
        if gif and len(gif) <= GIF_MAX_SIZE:
            return discord.File(io.BytesIO(gif), filename=f"live_{index}.gif")
        if gif:
            _log(f"GIF ảnh động {index} quá nặng ({len(gif)} B) -> gửi mp4")
        return discord.File(io.BytesIO(mp4), filename=f"live_{index}.mp4")

    async def download_live(self, urls: list[str], size_limit: int) -> list[discord.File]:
        results = await asyncio.gather(
            *(self._download_live(i, u) for i, u in enumerate(urls, start=1)),
            return_exceptions=True,
        )
        files: list[discord.File] = []
        total = 0
        for i, item in enumerate(results, start=1):
            if isinstance(item, BaseException):
                _log(f"tải ảnh động {i} lỗi {_short(urls[i - 1])} -> {_err(item)}")
                continue
            size = item.fp.getbuffer().nbytes
            if total + size > size_limit:
                _log(f"bỏ ảnh động {i}: vượt giới hạn upload ({total + size} > {size_limit})")
                continue
            total += size
            files.append(item)
        return files

    def _cleanup_cache(self):
        now = time.time()
        for f in VIDEO_DIR.glob("*"):
            try:
                if f.is_file() and now - f.stat().st_mtime > VIDEO_CACHE_MAX_AGE:
                    f.unlink()
            except OSError:
                pass
        for f in META_DIR.glob("*.json"):
            try:
                if now - f.stat().st_mtime > POST_CACHE_TTL:
                    f.unlink()
            except OSError:
                pass
        for d in IMG_CACHE_DIR.glob("*"):
            try:
                if d.is_dir() and now - d.stat().st_mtime > VIDEO_CACHE_MAX_AGE:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass

    # ---------- cache thông tin bài đăng ----------
    @staticmethod
    def _cache_key(url: str) -> str:
        """Link đầy đủ -> theo id bài; link rút gọn -> chính link (bỏ query/fragment)."""
        m = re.search(r"tiktok\.com/@[^/\s]+/(?:video|photo)/(\d+)", url)
        if m:
            return f"id:{m.group(1)}"
        return "url:" + url.split("#")[0].split("?")[0].rstrip("/")

    @staticmethod
    def _meta_path(key: str) -> Path:
        return META_DIR / f"{hashlib.sha1(key.encode()).hexdigest()}.json"

    @staticmethod
    def _image_cache_ready(post_id: str) -> bool:
        """Đã có đủ file ảnh/GIF trong cache và còn hạn?"""
        d = IMG_CACHE_DIR / post_id
        try:
            m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
            if time.time() - float(m["saved_at"]) > VIDEO_CACHE_MAX_AGE:
                return False
            names = [*m["images"], *m["live"]]
            return bool(names) and all((d / n).is_file() for n in names)
        except (OSError, ValueError, KeyError, TypeError):
            return False

    async def _load_post_cache(self, url: str, size_limit: int) -> TikTokPost | None:
        """Lấy thông tin bài đăng từ cache. Chỉ dùng khi đã có sẵn video/ảnh trong cache
        để gửi ngay (không cần gọi API, cũng không lo link tải đã hết hạn)."""

        def _read() -> TikTokPost | None:
            try:
                data = json.loads(self._meta_path(self._cache_key(url)).read_text(encoding="utf-8"))
                if time.time() - float(data["saved_at"]) > POST_CACHE_TTL:
                    return None
                post = TikTokPost(**{k: data[k] for k in POST_CACHE_FIELDS if k in data})
            except (OSError, ValueError, KeyError, TypeError):
                return None

            if post.is_images:
                ready = self._image_cache_ready(post.post_id)
            else:
                try:
                    st = (VIDEO_DIR / f"{post.post_id}.mp4").stat()
                    ready = 0 < st.st_size <= size_limit
                except OSError:
                    ready = False
            if not ready:
                return None
            post.source = "cache"
            return post

        return await asyncio.to_thread(_read)

    async def _save_post_cache(self, url: str, post: TikTokPost) -> None:
        if post.minimal or post.source == "cache":
            return  # bài thiếu thông tin (cobalt) hoặc vốn lấy từ cache -> không lưu

        def _write() -> None:
            META_DIR.mkdir(parents=True, exist_ok=True)
            data = {k: getattr(post, k) for k in POST_CACHE_FIELDS}
            data["saved_at"] = time.time()
            text = json.dumps(data, ensure_ascii=False)
            # lưu theo link người dùng gửi và theo id bài (link đầy đủ lần sau cũng trúng)
            for key in {self._cache_key(url), f"id:{post.post_id}"}:
                self._meta_path(key).write_text(text, encoding="utf-8")

        try:
            await asyncio.to_thread(_write)
        except OSError as e:
            _log(f"lưu cache bài đăng lỗi -> {_err(e)}")

    async def _load_image_cache(
        self, post_id: str, size_limit: int
    ) -> tuple[list[discord.File], list[discord.File]] | None:
        def _read():
            if not self._image_cache_ready(post_id):
                return None
            d = IMG_CACHE_DIR / post_id
            m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
            blobs = {n: (d / n).read_bytes() for n in [*m["images"], *m["live"]]}
            if sum(len(b) for b in blobs.values()) > size_limit:
                return None  # server này cho upload ít hơn lúc lưu -> tải lại
            return m, blobs

        try:
            res = await asyncio.to_thread(_read)
        except (OSError, ValueError, KeyError):
            return None
        if res is None:
            return None
        m, blobs = res
        files = [discord.File(io.BytesIO(blobs[n]), filename=n) for n in m["images"]]
        live = [discord.File(io.BytesIO(blobs[n]), filename=n) for n in m["live"]]
        return files, live

    async def _save_image_cache(
        self, post_id: str, files: list[discord.File], live_files: list[discord.File]
    ) -> None:
        def _write() -> None:
            d = IMG_CACHE_DIR / post_id
            d.mkdir(parents=True, exist_ok=True)
            for f in [*files, *live_files]:
                (d / f.filename).write_bytes(f.fp.getbuffer())
            (d / "manifest.json").write_text(  # ghi manifest cuối cùng
                json.dumps(
                    {
                        "images": [f.filename for f in files],
                        "live": [f.filename for f in live_files],
                        "saved_at": time.time(),
                    }
                ),
                encoding="utf-8",
            )

        try:
            await asyncio.to_thread(_write)
            await asyncio.to_thread(self._cleanup_cache)
        except OSError as e:
            _log(f"lưu cache ảnh lỗi -> {_err(e)}")

    @staticmethod
    def _video_headers(url: str) -> dict | None:
        if url.startswith(VERVOX_BASE):
            return VERVOX_HEADERS
        if "tiktok" in url.split("/")[2]:
            return TIKTOK_CDN_HEADERS
        return None

    async def _fetch_video(self, url: str, dest: Path, size_limit: int):
        tmp = dest.with_name(f"{dest.name}.{uuid.uuid4().hex}.part")
        try:
            async with self.session.get(
                url,
                headers=self._video_headers(url),
                timeout=aiohttp.ClientTimeout(total=VIDEO_TIMEOUT),
            ) as response:
                response.raise_for_status()

                if (
                    response.content_length is not None
                    and response.content_length > size_limit
                ):
                    raise ValueError("Video quá lớn.")

                total = 0
                with open(tmp, "wb") as fp:
                    async for chunk in response.content.iter_chunked(256 * 1024):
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

    async def download_video(self, post: TikTokPost, size_limit: int) -> Path:
        """Tải video về /home/container/video (có cache). Trả về đường dẫn file.

        Tải từ TẤT CẢ nguồn cùng lúc (vervox + tokvid + tikwm + ...), nguồn nào xong trước thì dùng.
        Nếu các API khác trả kết quả muộn hơn thì khi có sẽ tải thêm luôn."""
        await asyncio.to_thread(VIDEO_DIR.mkdir, parents=True, exist_ok=True)

        path = VIDEO_DIR / f"{post.post_id}.mp4"

        # Cache hit: dùng lại nếu còn vừa giới hạn upload của server
        try:
            st = path.stat()
            if 0 < st.st_size <= size_limit:
                os.utime(path, None)
                post.video_source = "cache"
                return path
        except OSError:
            pass

        dl_tasks: set[asyncio.Task] = set()
        started: set[str] = set()
        waiting: set[asyncio.Task] = set()

        url_src: dict[str, str] = {}
        task_url: dict[asyncio.Task, str] = {}
        t_start = time.monotonic()

        async def timed_fetch(u: str, src: str) -> None:
            try:
                await self._fetch_video(u, path, size_limit)
                post.dl_times[src] = f"{(time.monotonic() - t_start) * 1000:.0f} ms"
            except asyncio.CancelledError:
                post.dl_times.setdefault(src, "hủy")
                raise
            except Exception as e:
                post.dl_times.setdefault(src, "lỗi")
                _log(f"tải video lỗi [{src}] {_short(u)} -> {_err(e)}")
                raise

        def start(urls: list[str], src: str) -> None:
            for u in urls:
                if u in started:
                    continue
                started.add(u)
                url_src[u] = src
                t = asyncio.create_task(timed_fetch(u, src))
                task_url[t] = u
                dl_tasks.add(t)
                waiting.add(t)

        start(post.video_candidates, post.source)
        extras = set(post.extra_tasks)
        waiting.update(extras)

        try:
            while waiting:
                done, pending = await asyncio.wait(
                    waiting, return_when=asyncio.FIRST_COMPLETED
                )
                waiting.clear()
                waiting.update(pending)

                for t in done:
                    if t in extras:
                        # API khác vừa có kết quả -> tải thêm từ nguồn của nó
                        try:
                            other = t.result()
                        except Exception:
                            continue
                        if not other.is_images:
                            start(other.video_candidates, other.source)
                        continue

                    try:
                        t.result()
                    except (ValueError, aiohttp.ClientError, asyncio.TimeoutError, OSError):
                        continue

                    post.video_source = url_src.get(task_url.get(t, ""), "")
                    await asyncio.to_thread(self._cleanup_cache)
                    return path
        finally:
            for t in dl_tasks:
                if not t.done():
                    t.cancel()
            if not post.minimal:  # bài cobalt còn cần các task này để bổ sung thông tin
                for e in extras:
                    if e is not post.tikwm_task and not e.done():
                        e.cancel()

        raise ValueError("Không tải được video.")

    async def _send_images(
        self, message: discord.Message, post: TikTokPost, url: str, size_limit: int
    ) -> None:
        images, live = post.images, post.live_images
        if live:
            images = []        # có ảnh động -> chỉ gửi ảnh động, bỏ ảnh thường
            live = live[:10]   # Discord tối đa 10 file/tin nhắn

        _t1 = time.monotonic()
        cached = await self._load_image_cache(post.post_id, size_limit)
        if cached is not None:
            files, live_files = cached  # có sẵn trong cache -> không tải lại
            post.video_source = "cache"
        else:
            if live:
                img_res, live_files = await asyncio.gather(
                    self.download_images(images, size_limit) if images else asyncio.sleep(0, result=[]),
                    self.download_live(live, size_limit),
                    return_exceptions=True,
                )
                files = [] if isinstance(img_res, BaseException) else img_res
                if isinstance(img_res, BaseException):
                    _log(f"tải ảnh thường lỗi -> {_err(img_res)}")
                live_files = [] if isinstance(live_files, BaseException) else live_files

                # Tổng dung lượng không vượt giới hạn upload: bỏ bớt ảnh động từ cuối
                def _size(fs):
                    return sum(f.fp.getbuffer().nbytes for f in fs)

                while live_files and _size(files) + _size(live_files) > size_limit:
                    live_files.pop()
                if not files and not live_files:
                    raise ValueError("Không tải được ảnh nào.")
            else:
                files = await self.download_images(images, size_limit)
                live_files = []
            post.video_source = post.source
            await self._save_image_cache(post.post_id, files, live_files)
        video_ms = (time.monotonic() - _t1) * 1000

        view = TikTokView(
            post,
            original_url=url,
            image_names=[f.filename for f in files] or None,
            live_names=[f.filename for f in live_files] or None,
        )
        view._video_ms = video_ms

        await message.reply(
            view=view,
            files=[*files, *live_files],
            mention_author=False,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        await self.suppress_embed(message)
        await self._save_post_cache(url, post)

    async def suppress_embed(self, message: discord.Message):
        """Xóa embed (link preview) của tin nhắn gốc. Cần quyền Manage Messages."""
        try:
            await message.edit(suppress=True)
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        if message.guild.id in self.disabled_guilds:
            return

        match = TIKTOK_PATTERN.search(message.content)
        if not match:
            return

        url = match.group(0).rstrip(".,!?)]}")

        if message.id in self.processing:
            return

        self.processing.add(message.id)

        post: TikTokPost | None = None
        try:
            size_limit = max(message.guild.filesize_limit, UPLOAD_LIMIT)

            # Gặp lại link đã gửi (còn video/ảnh trong cache) -> khỏi gọi API
            post = await self._load_post_cache(url, size_limit)
            if post is None:
                post = await self.get_post(url)

            if post.is_images:
                await self._send_images(message, post, url, size_limit)
            else:
                # Bắt đầu đếm thời gian chờ tikwm ngay (chạy song song với việc tải video)
                img_task = asyncio.create_task(self._tikwm_images(post))
                _t1 = time.monotonic()
                try:
                    path = await self.download_video(post, size_limit)
                except ValueError as e:
                    path = None  # Không tải được/quá nặng -> dùng URL gốc
                    _log(f"không tải được video {url} -> {_err(e)} (gửi link tiktokez thay thế)")
                video_ms = (time.monotonic() - _t1) * 1000

                # tikwm có "images" -> đây là bài ảnh: bỏ video, gửi ảnh
                img_post = await img_task
                if img_post is not None:
                    await self._send_images(message, img_post, url, size_limit)
                    return

                if path is not None:
                    await self._enrich_post(post)
                    filename = f"{post.post_id}.mp4"
                    view = TikTokView(post, original_url=url, video_name=filename)
                    view._video_ms = video_ms
                    file = discord.File(path, filename=filename)
                    await message.reply(
                        view=view,
                        file=file,
                        mention_author=False,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                    await self._save_post_cache(url, post)
                else:
                    # Video quá nặng → follow redirect để lấy link dài rồi đổi domain
                    try:
                        async with self.session.head(
                            url, allow_redirects=True, timeout=aiohttp.ClientTimeout(total=10)
                        ) as redir:
                            expanded = str(redir.url)
                    except Exception as e:
                        expanded = url  # fallback dùng link gốc nếu không follow được
                        _log(f"follow redirect lỗi {url} -> {_err(e)}")
                    ez_url = re.sub(
                        r"https?://(?:www\.|m\.|vt\.|vm\.)?tiktok\.com",
                        "https://d.tiktokez.com",
                        expanded,
                        count=1,
                    )
                    await message.reply(ez_url, mention_author=False)
                await self.suppress_embed(message)

        except ValueError as e:
            _log(f"xử lý {url} thất bại -> {_err(e)}")

        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            _log(f"lỗi mạng khi xử lý {url} -> {_err(e)}")

        except discord.HTTPException as e:
            _log(
                f"Discord từ chối khi gửi {url} -> HTTP {e.status}, code {e.code}: {e.text}"
            )

        finally:
            self.processing.discard(message.id)
            # Dọn task tikwm còn chạy dở (được giữ lại để kiểm tra "images")
            if post is not None and post.tikwm_task is not None and not post.tikwm_task.done():
                post.tikwm_task.cancel()


    @commands.hybrid_command(
        name="tiktok",
        description="Bật/tắt tự động gửi video/ảnh khi có link TikTok",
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
    async def tiktok_toggle(
        self, ctx: commands.Context, state: str | None = None
    ):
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
            "✅ Đã **bật** tự động gửi TikTok trong server này."
            if enable
            else "⛔ Đã **tắt** tự động gửi TikTok trong server này.",
            mention_author=False,
            ephemeral=True,
        )

    @tiktok_toggle.error
    async def tiktok_toggle_error(self, ctx: commands.Context, error):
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
    await bot.add_cog(TikTokCog(bot))