from __future__ import annotations

import re
import time
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Callable
from urllib.parse import urlsplit

import discord

from .config import GuildState, normalize_text

if TYPE_CHECKING:  # pragma: no cover
    pass

URL_RE = re.compile(r"(?i)(?:https?://|www\.)[^\s<>\]\)\"']+")
INVITE_RE = re.compile(
    r"(?i)(?:discord(?:app)?\.com/invite|discord\.gg|dsc\.gg|discord\.me|discord\.io|invite\.gg)/+([a-z0-9-]{2,32})"
)
CUSTOM_EMOJI_RE = re.compile(r"<a?:\w{2,32}:\d{15,25}>")
UNICODE_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U0001F000-\U0001F2FF\U0001F1E6-\U0001F1FF\u2600-\u27BF\u2B50\u2B55\u231A\u231B"
    "\u23E9-\u23F3\u2705\u274C\u2764]"
)
MENTION_STRIP_RE = re.compile(r"<[@#:][^>]+>")
IP_HOST_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "cutt.ly", "is.gd", "rb.gy", "shorturl.at", "ow.ly"}


@dataclass
class Hit:
    reason: str
    extra_messages: list[int] = field(default_factory=list)  # earlier message ids (same channel) to purge


def host_of(url: str) -> str | None:
    try:
        host = urlsplit(url if "://" in url else "http://" + url).hostname
    except ValueError:
        return None
    return host.lower().rstrip(".") if host else None


def domain_match(host: str, domain: str) -> bool:
    domain = domain.lower().strip().lstrip(".")
    return host == domain or host.endswith("." + domain)


def levenshtein(a: str, b: str, cap: int = 2) -> int:
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def registered_domain(host: str) -> str:
    parts = host.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


class Tracker:
    """Sliding-window timestamp store with periodic cleanup."""

    def __init__(self) -> None:
        self.data: dict[Any, deque] = defaultdict(deque)

    def push(self, key: Any, value: Any, window: float) -> deque:
        now = time.monotonic()
        dq = self.data[key]
        dq.append((now, value))
        while dq and now - dq[0][0] > window:
            dq.popleft()
        return dq

    def prune(self, max_age: float = 900.0) -> None:
        now = time.monotonic()
        for key in list(self.data):
            dq = self.data[key]
            while dq and now - dq[0][0] > max_age:
                dq.popleft()
            if not dq:
                del self.data[key]


class MessageDetectors:
    def __init__(self) -> None:
        self.spam = Tracker()
        self.duplicate = Tracker()
        self.attach = Tracker()
        self.sticker = Tracker()
        self.webhook = Tracker()
        self._dispatch: dict[str, Callable[..., Hit | None]] = {
            "anti_spam": self.anti_spam, "anti_duplicate": self.anti_duplicate, "anti_caps": self.anti_caps,
            "anti_zalgo": self.anti_zalgo, "anti_emoji": self.anti_emoji,
            "anti_mass_mention": self.anti_mass_mention, "anti_everyone": self.anti_everyone,
            "anti_invite": self.anti_invite, "anti_link": self.anti_link, "anti_scam": self.anti_scam,
            "anti_phishing": self.anti_phishing, "anti_attachments": self.anti_attachments,
            "anti_stickers": self.anti_stickers, "anti_char_flood": self.anti_char_flood,
            "anti_blocked_words": self.anti_blocked_words, "anti_webhook_spam": self.anti_webhook_spam,
        }
        # modules that count *new* messages over time: skipped for message edits
        self.rate_based = {"anti_spam", "anti_duplicate", "anti_attachments", "anti_stickers", "anti_webhook_spam"}

    def prune(self) -> None:
        for t in (self.spam, self.duplicate, self.attach, self.sticker, self.webhook):
            t.prune()

    def check(self, key: str, m: discord.Message, s: dict[str, Any], st: GuildState, edited: bool = False) -> Hit | None:
        if edited and key in self.rate_based:
            return None
        if key == "anti_webhook_spam" and not m.webhook_id:
            return None
        if key != "anti_webhook_spam" and m.webhook_id:
            return None
        fn = self._dispatch.get(key)
        return fn(m, s, st) if fn else None

    # ------------------------------------------------------------ modules
    def anti_spam(self, m, s, st):
        dq = self.spam.push((m.guild.id, m.author.id), (m.channel.id, m.id), s["interval"])
        if len(dq) >= s["max_messages"]:
            extra = [mid for _, (cid, mid) in dq if cid == m.channel.id and mid != m.id]
            dq.clear()
            return Hit(f"Sent {s['max_messages']}+ messages within {s['interval']}s", extra)

    def anti_duplicate(self, m, s, st):
        text = normalize_text(m.content).strip()
        if len(text) < s["min_length"]:
            return None
        dq = self.duplicate.push((m.guild.id, m.author.id), (m.channel.id, m.id, text), s["interval"])
        same = [(cid, mid) for _, (cid, mid, t) in dq if t == text]
        if len(same) >= s["max_duplicates"]:
            extra = [mid for cid, mid in same if cid == m.channel.id and mid != m.id]
            dq.clear()
            return Hit(f"Repeated the same message {len(same)}x within {s['interval']}s", extra)

    def anti_caps(self, m, s, st):
        text = MENTION_STRIP_RE.sub("", URL_RE.sub("", m.content))
        letters = [c for c in text if c.isalpha()]
        if len(letters) < s["min_length"]:
            return None
        if not any(c.isupper() or c.islower() for c in letters):
            return None
        pct = sum(1 for c in letters if c.isupper()) * 100 / len(letters)
        if pct >= s["max_percent"]:
            return Hit(f"{pct:.0f}% capital letters")

    def anti_zalgo(self, m, s, st):
        text = unicodedata.normalize("NFC", m.content)  # keeps composed Vietnamese letters intact
        if not text:
            return None
        run = longest = total = 0
        for ch in text:
            if unicodedata.category(ch) in ("Mn", "Me"):
                run += 1
                total += 1
                longest = max(longest, run)
            else:
                run = 0
        if longest >= s["max_consecutive"]:
            return Hit(f"{longest} stacked combining marks")
        if total >= 12 and total * 100 / len(text) >= s["max_ratio"]:
            return Hit("Abnormal ratio of combining marks")

    def anti_emoji(self, m, s, st):
        n = len(CUSTOM_EMOJI_RE.findall(m.content)) + len(UNICODE_EMOJI_RE.findall(m.content))
        if n > s["max_emojis"]:
            return Hit(f"{n} emojis in one message")

    def anti_mass_mention(self, m, s, st):
        ids = {u.id for u in m.mentions}
        if s["count_roles"]:
            ids |= {r.id for r in m.role_mentions}
        if len(ids) > s["max_mentions"]:
            return Hit(f"Mentioned {len(ids)} users/roles")

    def anti_everyone(self, m, s, st):
        lowered = m.content.lower()
        if "@everyone" not in lowered and "@here" not in lowered:
            return None
        allowed = m.channel.permissions_for(m.author).mention_everyone
        if allowed and not s["block_even_with_permission"]:
            return None
        return Hit("Used @everyone/@here" + ("" if allowed else " without permission"))

    @staticmethod
    def _allowed(host, st) -> bool:
        """Domain whitelisted through Anti-Link / !whitelist."""
        return bool(host) and any(domain_match(host, d) for d in st.settings("anti_link")["whitelist"] if d.strip())

    def anti_invite(self, m, s, st):
        allowed = {c.lower() for c in s["whitelist"]}
        for code in INVITE_RE.findall(m.content):
            if code.lower() not in allowed:
                return Hit(f"Discord invite `{code}`")

    def anti_link(self, m, s, st):
        whitelist = [d.lower() for d in s["whitelist"]]
        for url in URL_RE.findall(m.content):
            host = host_of(url)
            invite = INVITE_RE.search(url)
            if invite and invite.group(1).lower() in {c.lower() for c in st.settings("anti_invite")["whitelist"]}:
                continue  # whitelisted invite
            if host and not any(domain_match(host, d) for d in whitelist):
                return Hit(f"Link to `{host}`")

    def anti_scam(self, m, s, st):
        urls = [u for u in URL_RE.findall(m.content) if not self._allowed(host_of(u), st)]
        low = m.content.lower()
        score = 0
        notes: list[str] = []
        if any(k.lower() in low for k in s["keywords"] if k):
            score += 2
            notes.append("scam phrase")
        for url in urls:
            host = host_of(url)
            if not host:
                continue
            if "xn--" in host:
                score += 2
                notes.append("punycode domain")
            if IP_HOST_RE.match(host):
                score += 2
                notes.append("IP address link")
            if host in SHORTENERS:
                score += 1
                notes.append("URL shortener")
            if "@" in url.split("//", 1)[-1].split("/", 1)[0]:
                score += 2
                notes.append("credentials in URL")
        if urls and score >= s["threshold"]:
            return Hit("Suspicious link pattern: " + ", ".join(sorted(set(notes))))

    def anti_phishing(self, m, s, st):
        blocked = [d.lower() for d in s["blocked_domains"]]
        protected = [d.lower() for d in s["protected_domains"]]
        candidates = [host_of(u) for u in URL_RE.findall(m.content)]
        for host in filter(None, candidates):
            if self._allowed(host, st):
                continue
            if any(domain_match(host, d) for d in blocked):
                return Hit(f"Blocked domain `{host}`")
            if s["lookalike"]:
                base = registered_domain(host)
                for good in protected:
                    good_base = registered_domain(good)
                    if base != good_base and levenshtein(base, good_base, 1) <= 1 and len(good_base) >= 8:
                        return Hit(f"Lookalike of `{good_base}`: `{host}`")

    def anti_attachments(self, m, s, st):
        n = len(m.attachments)
        if n == 0:
            return None
        if n > s["max_per_message"]:
            return Hit(f"{n} attachments in one message")
        dq = self.attach.push((m.guild.id, m.author.id), (m.channel.id, m.id, n), s["interval"])
        total = sum(v[2] for _, v in dq)
        if total > s["max_per_interval"]:
            extra = [v[1] for _, v in dq if v[0] == m.channel.id and v[1] != m.id]
            dq.clear()
            return Hit(f"{total} attachments within {s['interval']}s", extra)

    def anti_stickers(self, m, s, st):
        n = len(m.stickers)
        if n == 0:
            return None
        dq = self.sticker.push((m.guild.id, m.author.id), (m.channel.id, m.id, n), s["interval"])
        total = sum(v[2] for _, v in dq)
        if total > s["max_per_interval"]:
            extra = [v[1] for _, v in dq if v[0] == m.channel.id and v[1] != m.id]
            dq.clear()
            return Hit(f"{total} stickers within {s['interval']}s", extra)

    def anti_char_flood(self, m, s, st):
        text = URL_RE.sub("", m.content)
        match = re.search(r"(\S)\1{%d,}" % (s["max_repeat"] - 1), text)
        if match:
            return Hit(f"Character `{match.group(1)}` repeated {len(match.group(0))}x")

    def anti_blocked_words(self, m, s, st):
        pattern = st.blocked_pattern(s["whole_word"])
        if pattern is None:
            return None
        if pattern.search(normalize_text(m.content)):
            return Hit("Blocked word used")

    def anti_webhook_spam(self, m, s, st):
        dq = self.webhook.push((m.guild.id, m.webhook_id), (m.channel.id, m.id), s["interval"])
        if len(dq) >= s["max_messages"]:
            extra = [mid for _, (cid, mid) in dq if cid == m.channel.id and mid != m.id]
            dq.clear()
            return Hit(f"Webhook sent {s['max_messages']}+ messages within {s['interval']}s", extra)


# ---------------------------------------------------------------------------
# Member detectors
# ---------------------------------------------------------------------------
def _matches_patterns(text: str, patterns: list[str], st: GuildState, use_blocked: bool) -> str | None:
    norm = normalize_text(text)
    for p in patterns:
        p = p.strip()
        if not p:
            continue
        try:
            if re.search(p, norm, re.IGNORECASE):
                return p
        except re.error:
            if normalize_text(p) in norm:
                return p
    if use_blocked:
        pattern = st.blocked_pattern(False)
        if pattern and pattern.search(norm):
            return "blocked word"
    return None


class MemberDetectors:
    def __init__(self) -> None:
        self.joins = Tracker()
        self.similar = Tracker()
        self.raid_until: dict[int, float] = {}

    def prune(self) -> None:
        self.joins.prune()
        self.similar.prune()
        now = time.monotonic()
        for gid in [g for g, t in self.raid_until.items() if t < now]:
            del self.raid_until[gid]

    # ------------------------------------------------------------ stateful
    def raid_check(self, member: discord.Member, s: dict[str, Any]) -> tuple[str | None, list[int]]:
        """Returns (reason, member_ids_to_punish). First trigger returns the whole window."""
        gid = member.guild.id
        dq = self.joins.push(gid, member.id, s["interval"])
        now = time.monotonic()
        if self.raid_until.get(gid, 0) > now:
            return "Join during raid lockdown", [member.id]
        if len(dq) >= s["join_threshold"]:
            self.raid_until[gid] = now + s["lockdown_seconds"]
            ids = list({v for _, v in dq})
            return f"{len(dq)} joins within {s['interval']}s (raid)", ids
        return None, []

    def flood_check(self, member: discord.Member, s: dict[str, Any]) -> tuple[str | None, list[int]]:
        stem = re.sub(r"\d+", "", normalize_text(member.name)) or "_"
        key = (member.guild.id, stem[:12])
        dq = self.similar.push(key, member.id, s["interval"])
        ids = list({v for _, v in dq})
        if len(ids) >= s["threshold"]:
            dq.clear()
            return f"{len(ids)} joins with near-identical names (`{stem[:12]}`) within {s['interval']}s", ids
        return None, []

    # ---------------------------------------------------------- stateless
    @staticmethod
    def account_age(member: discord.Member, s: dict[str, Any]) -> str | None:
        age = discord.utils.utcnow() - member.created_at
        if age < timedelta(days=s["min_age_days"]):
            return f"Account is {age.days}d old (min {s['min_age_days']}d)"

    @staticmethod
    def avatar(member: discord.Member, s: dict[str, Any]) -> str | None:
        if member.avatar is None:
            return "No custom avatar"

    @staticmethod
    def alt(member: discord.Member, s: dict[str, Any]) -> str | None:
        """Needs several independent signals; account age alone never triggers."""
        signals: list[str] = []
        age = discord.utils.utcnow() - member.created_at
        if age < timedelta(days=s["young_days"]):
            signals.append("young account")
        if member.avatar is None:
            signals.append("default avatar")
        if re.search(r"\d{4,}$", member.name) or re.fullmatch(r"[a-z]+_?\d{2,}", member.name.lower()):
            signals.append("generated-looking username")
        if member.public_flags.value == 0:
            signals.append("no public badges")
        if age < timedelta(hours=1):
            signals.append("joined <1h after creation")
        if member.global_name is None:
            signals.append("no display name")
        if len(signals) >= s["min_signals"]:
            return f"{len(signals)} signals: " + ", ".join(signals)

    @staticmethod
    def suspicious(member: discord.Member, s: dict[str, Any]) -> str | None:
        flags = getattr(member.public_flags, "spammer", False)
        if flags:
            return "Discord flagged this account as a spammer"
        names = f"{member.name} {member.global_name or ''}"
        if INVITE_RE.search(names) or URL_RE.search(names):
            return "Invite or link inside the username"
        marks = sum(1 for c in unicodedata.normalize("NFC", names) if unicodedata.category(c) in ("Mn", "Me"))
        if marks >= 8:
            return "Zalgo-style username"
        age = discord.utils.utcnow() - member.created_at
        if s["flag_new_default"] and member.avatar is None and age < timedelta(hours=s["new_hours"]):
            return f"Brand-new account ({age.total_seconds() / 3600:.1f}h) with default avatar"

    @staticmethod
    def username(member_or_user: discord.abc.User, s: dict[str, Any], st: GuildState) -> str | None:
        text = f"{member_or_user.name} {getattr(member_or_user, 'global_name', None) or ''}"
        hit = _matches_patterns(text, s["patterns"], st, s["use_blocked_words"])
        return f"Username matches `{hit}`" if hit else None

    @staticmethod
    def nickname(member: discord.Member, s: dict[str, Any], st: GuildState) -> str | None:
        if not member.nick:
            return None
        hit = _matches_patterns(member.nick, s["patterns"], st, s["use_blocked_words"])
        return f"Nickname matches `{hit}`" if hit else None


# ---------------------------------------------------------------------------
# v2: webhook spoof detection
# ---------------------------------------------------------------------------
STAFF_NAME_RE = re.compile(
    r"(?i)\b(admin(istrator)?|mod(erator)?|owner|staff|support|discord|system|security|"
    r"automod|dekisugi|nitro|official|verify)\b"
)


def webhook_spoof_reason(message: discord.Message, guild: discord.Guild, st: GuildState) -> str | None:
    """Detect webhook messages that impersonate staff, bots or Discord itself.

    Signals are weighted and at least two points are needed, so a single weak clue
    (a webhook merely called "Support") never deletes a message.
    """
    if not message.webhook_id or getattr(message, "interaction_metadata", None) is not None:
        return None  # slash-command replies also carry a webhook id
    if getattr(getattr(message, "flags", None), "is_crossposted", False):
        return None  # announcement channel follows
    name = (message.author.name or "").strip()
    lowered = name.lower()
    score, reasons = 0, []
    if STAFF_NAME_RE.search(lowered):
        score += 1
        reasons.append(f"uses a staff/brand name (`{name[:40]}`)")
    for member in guild.members:
        if not member.bot and member.display_name.lower() == lowered and member.id != message.author.id:
            perms = member.guild_permissions
            staff = (member.id == guild.owner_id or member.id in st.trusted_users or perms.administrator
                     or perms.manage_guild or perms.manage_messages)
            score += 2 if staff else 1
            reasons.append(f"clones the display name of {member.mention}")
            break
    if len({u.id for u in message.mentions}) >= 5:
        score += 1
        reasons.append("mass-mentions users")
    if message.mention_everyone:
        score += 1
        reasons.append("pings @everyone")
    if URL_RE.search(message.content or "") or INVITE_RE.search(message.content or ""):
        score += 1
        reasons.append("posts a link")
    if score < 2:
        return None
    return "Webhook message " + "; ".join(reasons[:3])


# ---------------------------------------------------------------------------
# v2: structural abuse detectors (role / perm / emoji / thread / event / invite)
# ---------------------------------------------------------------------------
class StructuralDetectors:
    """Sliding-window counters for server-structure abuse.

    Each detector keeps its own window so one noisy event type never consumes the
    budget of another. Counters are keyed by guild (mass actions are guild-wide)
    and optionally by actor when the audit log identifies one.
    """

    BUCKETS = ("roles", "perm", "emoji", "sticker", "thread", "event", "invite", "webhook_spoof")

    def __init__(self) -> None:
        self.windows: dict[str, Tracker] = {b: Tracker() for b in self.BUCKETS}

    def prune(self) -> None:
        for t in self.windows.values():
            t.prune(3600)

    def hit(self, bucket: str, key: Any, window: int) -> int:
        """Record one event and return how many are inside the window."""
        return len(self.windows[bucket].push(key, 1, window))

    def reset(self, bucket: str, key: Any) -> None:
        self.windows[bucket].data.pop(key, None)
