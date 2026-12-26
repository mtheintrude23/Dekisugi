from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

import discord

from .config import GuildState, LOG_CATEGORIES
from .database import Database

log = logging.getLogger("automod.logs")

COLORS = {
    "automod": 0xE67E22, "message": 0x95A5A6, "member": 0x3498DB, "voice": 0x9B59B6,
    "moderation": 0xE74C3C, "security": 0xC0392B, "role": 0xF1C40F, "channel": 0x1ABC9C, "server": 0x2ECC71,
}
EMOJIS = {
    "automod": "🛡️", "message": "💬", "member": "👤", "voice": "🔊", "moderation": "🔨",
    "security": "🚨", "role": "🏷️", "channel": "📁", "server": "⚙️",
}
PERSISTED = {"automod", "moderation", "security"}
RATE_LIMIT = (60, 10.0)  # max log posts per category per guild in N seconds


@dataclass
class LogEntry:
    category: str
    title: str
    executor: int | None = None       # who did it
    target: int | None = None         # who was affected
    channel_id: int | None = None
    reason: str | None = None
    action: str | None = None
    message_id: int | None = None
    moderator_id: int | None = None
    violations: int | None = None
    extra: list[tuple[str, str]] = field(default_factory=list)
    ping_roles: list[int] = field(default_factory=list)
    route_channel_id: int | None = None  # deliver here instead of the category channel
    blocks: list[tuple[str, str]] = field(default_factory=list)  # full message content
    images: list[tuple[str, str]] = field(default_factory=list)  # (label, url)
    ts: int = field(default_factory=lambda: int(time.time()))


def _who(uid: int) -> str:
    return f"<@{uid}> (`{uid}`)"


def render(entry: LogEntry) -> str:
    lines = [f"### {EMOJIS.get(entry.category, '📋')} {entry.title}"]
    if entry.executor is not None:
        lines.append(f"**Executor:** {_who(entry.executor)}")
    if entry.target is not None:
        lines.append(f"**Affected:** {_who(entry.target)}")
    if entry.channel_id is not None:
        lines.append(f"**Channel:** <#{entry.channel_id}>")
    if entry.action:
        lines.append(f"**Action:** {entry.action}")
    if entry.reason:
        lines.append(f"**Reason:** {entry.reason[:400]}")
    if entry.message_id is not None:
        lines.append(f"**Message ID:** `{entry.message_id}`")
    if entry.moderator_id is not None:
        lines.append(f"**Moderator ID:** `{entry.moderator_id}`")
    if entry.violations is not None:
        lines.append(f"**Violation Count:** {entry.violations}")
    for k, v in entry.extra:
        lines.append(f"**{k}:** {v[:300]}")
    if entry.ping_roles:
        lines.append(" ".join(f"<@&{r}>" for r in entry.ping_roles))
    lines.append(f"-# <t:{entry.ts}:F> • {LOG_CATEGORIES.get(entry.category, entry.category)}")
    return "\n".join(lines)[:3900]


def pages(entry: LogEntry) -> list[str]:
    """Header plus the full content blocks, split so nothing is cut off."""
    out = [render(entry)]
    for label, text in entry.blocks:
        text = text.replace("```", "ˋˋˋ") or "(no text)"
        for i in range(0, len(text), 1700):
            part = f"**{label}{' (cont.)' if i else ''}:**\n```\n{text[i:i + 1700]}\n```"
            if len(out[-1]) + len(part) < 3900:
                out[-1] += "\n" + part
            else:
                out.append(part)
    return out


class LogView(discord.ui.LayoutView):
    def __init__(self, entry: LogEntry, text: str, images: bool = False) -> None:
        super().__init__(timeout=None)
        container = discord.ui.Container(accent_colour=discord.Colour(COLORS.get(entry.category, 0x95A5A6)))
        container.add_item(discord.ui.TextDisplay(text))
        for label, url in entry.images if images else []:
            container.add_item(discord.ui.Separator())
            container.add_item(discord.ui.TextDisplay(f"**{label}:**"))
            container.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(url)))
        self.add_item(container)


class LogManager:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.queue: asyncio.Queue[tuple[discord.abc.Messageable, LogView, discord.AllowedMentions]] = asyncio.Queue(5000)
        self.workers: list[asyncio.Task] = []
        self._rate: dict[tuple[int, str], deque] = defaultdict(deque)
        self.suppressed = 0

    def start(self) -> None:
        self.workers = [asyncio.create_task(self._worker(), name=f"automod-log-{i}") for i in range(1)]

    async def stop(self) -> None:
        for w in self.workers:
            w.cancel()
        await asyncio.gather(*self.workers, return_exceptions=True)
        self.workers.clear()

    def prune(self) -> None:
        now = time.monotonic()
        for key in list(self._rate):
            dq = self._rate[key]
            while dq and now - dq[0] > RATE_LIMIT[1]:
                dq.popleft()
            if not dq:
                del self._rate[key]

    def submit(self, guild: discord.Guild, state: GuildState, entry: LogEntry) -> bool:
        """Persist (if needed) and queue delivery. Returns False when throttled."""
        if entry.category in PERSISTED:
            self.db.queue(
                "INSERT INTO moderation_logs (guild_id, ts, category, event, actor_id, target_id, channel_id, "
                "message_id, action, reason, violations) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (guild.id, entry.ts, entry.category, entry.title, entry.executor, entry.target, entry.channel_id,
                 entry.message_id, (entry.action or "").split(" ")[0].lower() or None, entry.reason, entry.violations),
            )
        if not state.log_on(entry.category):
            return True
        channel_id = state.log_channels[entry.category][0]
        routed = guild.get_channel(entry.route_channel_id) if entry.route_channel_id else None
        channel = routed or (guild.get_channel(channel_id) if channel_id else None)
        if channel is None or not isinstance(channel, discord.abc.Messageable):
            return True  # not configured / deleted channel: silently skip
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.send_messages):
            return True
        key = (guild.id, entry.category)
        dq = self._rate[key]
        now = time.monotonic()
        while dq and now - dq[0] > RATE_LIMIT[1]:
            dq.popleft()
        if len(dq) >= RATE_LIMIT[0]:
            self.suppressed += 1
            return False
        dq.append(now)
        mentions = discord.AllowedMentions(roles=[discord.Object(r) for r in entry.ping_roles]) \
            if entry.ping_roles else discord.AllowedMentions.none()
        try:
            for n, text in enumerate(pages(entry)):
                self.queue.put_nowait((channel, LogView(entry, text, images=n == 0), mentions))
                mentions = discord.AllowedMentions.none()
        except asyncio.QueueFull:
            self.suppressed += 1
            return False
        return True

    async def _worker(self) -> None:
        while True:
            channel, view, mentions = await self.queue.get()
            try:
                await channel.send(view=view, allowed_mentions=mentions)
            except (discord.Forbidden, discord.NotFound):
                pass
            except discord.HTTPException as exc:
                log.warning("Log delivery failed: %s", exc)
            except Exception:  # noqa: BLE001
                log.exception("Unexpected log delivery error")
            await asyncio.sleep(0.25)
