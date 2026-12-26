from __future__ import annotations

import json
import re
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable

from .database import Database

# ---------------------------------------------------------------------------
# Static definitions
# ---------------------------------------------------------------------------
CATEGORIES: dict[str, str] = {
    "message": "Message Protection",
    "member": "Member Protection",
    "security": "Server Security",
}

ACTION_LABELS: dict[str, str] = {
    "delete": "Delete Message",
    "warn": "Warn",
    "timeout": "Timeout",
    "kick": "Kick",
    "ban": "Ban",
    "quarantine": "Quarantine",
    "log": "Log Only",
    "escalate": "Escalation",
    "notify": "Notify Admins",
}

MESSAGE_ACTIONS = ("warn", "timeout", "kick", "ban", "quarantine", "log", "escalate")
MEMBER_ACTIONS = ("warn", "timeout", "kick", "ban", "quarantine", "log")
SECURITY_ACTIONS = ("log", "timeout", "kick", "ban", "quarantine")
LIMITED_ACTIONS = ("log",)
ESCALATION_STEP_ACTIONS = ("log", "warn", "timeout", "kick", "ban", "quarantine", "notify")

LOG_CATEGORIES: dict[str, str] = {
    "automod": "Automod Logs",
    "message": "Message Logs",
    "member": "Member Logs",
    "voice": "Voice Logs",
    "moderation": "Moderation Logs",
    "security": "Security Logs",
    "role": "Role Logs",
    "channel": "Channel Logs",
    "server": "Server Logs",
}

DEFAULT_ESCALATION: dict[str, Any] = {
    "window_minutes": 1440,
    "steps": [
        {"action": "warn"},
        {"action": "warn"},
        {"action": "timeout", "minutes": 5},
        {"action": "timeout", "minutes": 15},
        {"action": "timeout", "minutes": 30},
        {"action": "quarantine"},
    ],
}

# Generic per-module punishment settings (editable from the "Punishment" modal)
COMMON_DEFAULTS: dict[str, Any] = {"timeout_minutes": 10, "cooldown": 10, "ignored_ids": []}


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    kind: str  # int | bool | list
    default: Any
    lo: int = 0
    hi: int = 0


@dataclass(frozen=True)
class ModuleDef:
    key: str
    name: str
    category: str
    description: str
    actions: tuple[str, ...]
    default_action: str
    settings: tuple[Setting, ...] = ()
    # "author" -> message author, "member" -> joining/updated member, "actor" -> audit-log executor
    target: str = "author"


def _i(key: str, label: str, default: int, lo: int, hi: int) -> Setting:
    return Setting(key, label, "int", default, lo, hi)


def _b(key: str, label: str, default: bool) -> Setting:
    return Setting(key, label, "bool", default)


def _l(key: str, label: str, default: list[str] | None = None) -> Setting:
    return Setting(key, label, "list", list(default or []))


def _msg(key, name, desc, settings=(), default="escalate", actions=MESSAGE_ACTIONS) -> ModuleDef:
    return ModuleDef(key, name, "message", desc, actions, default, tuple(settings), "author")


def _mem(key, name, desc, settings=(), default="log") -> ModuleDef:
    return ModuleDef(key, name, "member", desc, MEMBER_ACTIONS, default, tuple(settings), "member")


def _sec(key, name, desc, threshold=1, interval=60, revert=False) -> ModuleDef:
    settings = [_i("threshold", "Threshold (actions)", threshold, 1, 50),
                _i("interval", "Window (seconds)", interval, 5, 3600)]
    if revert:
        # create-type modules: delete what a non-trusted user created, punish repeat offenders
        settings.append(_b("revert", "Auto-delete what they created", True))
    return ModuleDef(
        key, name, "security", desc, SECURITY_ACTIONS, "timeout" if revert else "log",
        tuple(settings),
        "actor",
    )


_DEFAULT_LINK_WHITELIST = ["tenor.com", "giphy.com", "discord.com", "discordapp.com", "discordapp.net"]
_DEFAULT_SCAM_KEYWORDS = [
    "free nitro", "nitro gift", "steam gift", "claim your gift", "airdrop", "free skins",
    "gift from steam", "you have been gifted", "nitro for free", "100% free",
]
_DEFAULT_PROTECTED = ["discord.com", "discord.gg", "discordapp.com", "steamcommunity.com", "steampowered.com"]

MODULES: tuple[ModuleDef, ...] = (
    # ------------------------------------------------------------ message
    _msg("anti_spam", "Anti-Spam", "Messages sent too fast.",
         [_i("max_messages", "Max messages", 5, 2, 30), _i("interval", "Window (seconds)", 5, 2, 60)]),
    _msg("anti_duplicate", "Anti-Duplicate Message", "Repeated identical messages.",
         [_i("max_duplicates", "Max duplicates", 3, 2, 20), _i("interval", "Window (seconds)", 30, 5, 600),
          _i("min_length", "Min length", 3, 1, 100)]),
    _msg("anti_caps", "Anti-Caps", "Excessive capital letters.",
         [_i("min_length", "Min letters", 10, 4, 500), _i("max_percent", "Max caps (%)", 70, 30, 100)]),
    _msg("anti_zalgo", "Anti-Zalgo", "Abnormal stacked Unicode marks.",
         [_i("max_consecutive", "Max consecutive marks", 4, 2, 20),
          _i("max_ratio", "Max marks ratio (%)", 35, 10, 100)]),
    _msg("anti_emoji", "Anti-Emoji Spam", "Too many emojis in one message.",
         [_i("max_emojis", "Max emojis", 10, 2, 100)]),
    _msg("anti_mass_mention", "Anti-Mass Mention", "Too many users/roles mentioned.",
         [_i("max_mentions", "Max mentions", 5, 2, 50), _b("count_roles", "Count role mentions", True)]),
    _msg("anti_everyone", "Anti-Everyone", "Unauthorized @everyone / @here.",
         [_b("block_even_with_permission", "Block even if permitted", False)]),
    _msg("anti_invite", "Anti-Invite", "Discord server invites.",
         [_l("whitelist", "Allowed invite codes")]),
    _msg("anti_link", "Anti-Link", "Links outside the whitelist.",
         [_l("whitelist", "Allowed domains", _DEFAULT_LINK_WHITELIST)]),
    _msg("anti_scam", "Anti-Scam", "Suspicious scam-like link patterns.",
         [_i("threshold", "Score threshold", 2, 1, 10), _l("keywords", "Scam keywords", _DEFAULT_SCAM_KEYWORDS)]),
    _msg("anti_phishing", "Anti-Phishing", "Admin-managed fake / lookalike domains.",
         [_l("blocked_domains", "Blocked domains"), _l("protected_domains", "Protected domains", _DEFAULT_PROTECTED),
          _b("lookalike", "Detect lookalikes", True)]),
    _msg("anti_attachments", "Anti-Excessive Attachments", "Too many files.",
         [_i("max_per_message", "Max per message", 5, 1, 10), _i("max_per_interval", "Max per window", 8, 1, 50),
          _i("interval", "Window (seconds)", 10, 2, 120)]),
    _msg("anti_stickers", "Anti-Excessive Stickers", "Too many stickers.",
         [_i("max_per_interval", "Max per window", 3, 1, 30), _i("interval", "Window (seconds)", 10, 2, 120)]),
    _msg("anti_char_flood", "Anti-Character Flood", "Repeated characters (aaaaaaa).",
         [_i("max_repeat", "Max repeated chars", 12, 4, 200)]),
    _msg("anti_blocked_words", "Anti-Blocked Words", "Custom banned word list.",
         [_b("whole_word", "Whole word match", True)]),
    _msg("anti_webhook_spam", "Anti-Webhook Spam", "Webhooks flooding channels.",
         [_i("max_messages", "Max messages", 5, 2, 50), _i("interval", "Window (seconds)", 10, 2, 120),
          _b("delete_webhook", "Delete the webhook", False)],
         default="log", actions=LIMITED_ACTIONS),
    # ------------------------------------------------------------- member
    _mem("anti_raid", "Anti-Raid", "Abnormal number of joins.",
         [_i("join_threshold", "Joins to trigger", 10, 3, 100), _i("interval", "Window (seconds)", 10, 3, 300),
          _i("lockdown_seconds", "Lockdown (seconds)", 120, 10, 3600)], default="kick"),
    _mem("anti_bot_join", "Anti-Bot Join", "Bots not on the allow list.",
         [_l("allowed_bots", "Allowed bot IDs")], default="kick"),
    _mem("anti_alt", "Anti-Alt Account", "Multiple suspicious signals (never age alone).",
         [_i("min_signals", "Signals required", 3, 2, 6), _i("young_days", "Young account (days)", 7, 1, 90)]),
    _mem("account_age", "Account Age Check", "Minimum account age.",
         [_i("min_age_days", "Min age (days)", 3, 1, 365)], default="kick"),
    _mem("avatar_check", "Avatar Check", "Members without a custom avatar."),
    _mem("username_filter", "Username Filter", "Forbidden words/patterns in usernames.",
         [_l("patterns", "Patterns (words or regex)"), _b("use_blocked_words", "Also use blocked words", True)]),
    _mem("nickname_filter", "Nickname Filter", "Forbidden words/patterns in nicknames.",
         [_l("patterns", "Patterns (words or regex)"), _b("use_blocked_words", "Also use blocked words", True),
          _b("reset_nickname", "Reset offending nickname", True)], default="warn"),
    _mem("join_flood", "Join Flood Detection", "Many joins with near-identical names.",
         [_i("threshold", "Similar joins", 4, 2, 50), _i("interval", "Window (seconds)", 60, 5, 600)], default="kick"),
    _mem("suspicious_account", "Suspicious Account Detection", "Spammer flag / invite in name / zalgo name.",
         [_i("new_hours", "New account (hours)", 24, 1, 720), _b("flag_new_default", "Flag new + default avatar", True)]),
    # ----------------------------------------------------------- security
    _sec("anti_channel_delete", "Anti-Channel Delete", "Channels deleted by non-trusted users.", 2, 60),
    _sec("anti_channel_create", "Anti-Channel Create", "Channels created by non-trusted users are deleted; repeat = punishment.", 2, 300, revert=True),
    _sec("anti_role_delete", "Anti-Role Delete", "Roles deleted by non-trusted users.", 2, 60),
    _sec("anti_role_create", "Anti-Role Create", "Roles created by non-trusted users are deleted; repeat = punishment.", 2, 300, revert=True),
    _sec("anti_webhook_create", "Anti-Webhook Create", "Webhooks created by non-trusted users are deleted; repeat = punishment.", 2, 300, revert=True),
    _sec("anti_webhook_update", "Anti-Webhook Update", "Webhooks modified by non-trusted users.", 3, 60),
    _sec("anti_bot_add", "Anti-Bot Add", "Non-trusted users adding bots.", 1, 60),
    _sec("anti_server_settings", "Anti-Server Settings Change", "Server settings changed by non-trusted users.", 1, 60),
    _sec("anti_prune", "Anti-Prune", "Member prune by non-trusted users.", 1, 60),
    _sec("anti_perm_changes", "Anti-Unauthorized Permission Changes", "Dangerous permissions granted.", 1, 60),
    _sec("anti_mass_ban", "Anti-Unauthorized Mass Ban", "Mass bans by non-trusted users.", 3, 60),
    _sec("anti_mass_kick", "Anti-Unauthorized Mass Kick", "Mass kicks by non-trusted users.", 3, 60),
    # ------------------------------------------------ v2 detector additions
    _sec("anti_mass_role_update", "Anti-Mass Role Update", "Bulk role assignments by non-trusted users.", 5, 60),
    _sec("anti_mass_perm_change", "Anti-Mass Permission Change", "Bulk permission overwrites / role permission edits.", 5, 60),
    _sec("anti_emoji_delete", "Anti-Emoji Delete", "Emojis deleted by non-trusted users.", 3, 60),
    _sec("anti_sticker_delete", "Anti-Sticker Delete", "Stickers deleted by non-trusted users.", 2, 60),
    _sec("anti_thread_abuse", "Anti-Thread Abuse", "Thread spam / mass thread creation or deletion.", 6, 60),
    _sec("anti_event_abuse", "Anti-Event Abuse", "Scheduled events created or deleted in bulk.", 3, 120),
    _sec("anti_invite_abuse", "Anti-Invite Abuse", "Invite links created in bulk.", 5, 60),
    _sec("anti_webhook_spoof", "Anti-Webhook Message Spoof", "Messages spoofing via webhooks (fake staff/bot names).", 3, 60),
)

MODULE_MAP: dict[str, ModuleDef] = {m.key: m for m in MODULES}
MODULES_BY_CATEGORY: dict[str, list[ModuleDef]] = {
    c: [m for m in MODULES if m.category == c] for c in CATEGORIES
}
MESSAGE_MODULE_KEYS = tuple(m.key for m in MODULES_BY_CATEGORY["message"])
MODULES_PER_PAGE = 4

# ---------------------------------------------------------------------------
# v2: guild-level settings that do not belong to a single detector module.
# Stored in the guild_settings table as JSON, loaded into GuildState.extras.
# ---------------------------------------------------------------------------
DEFAULT_EXTRAS: dict[str, Any] = {
    # quarantine
    "quarantine_enabled": True,
    "quarantine_recovery": True,
    "quarantine_restore_roles": True,
    "quarantine_expiration_hours": 0,       # 0 = never expires
    "quarantine_log_channel": None,
    # risk engine
    "risk_enabled": True,
    "risk_decay_per_hour": 2,
    "risk_alert_threshold": 60,
    "risk_weights": {"low": 4, "medium": 10, "high": 20, "critical": 35},
    # adaptive anti-raid
    "adaptive_raid": True,
    "adaptive_raid_sensitivity": 50,        # 0..100, higher = more aggressive
    # incident retention (days)
    "incident_retention_days": 180,
    # monitoring
    "bot_monitor_enabled": True,
    "cross_correlation": True,
    "bot_message_threshold": 12,            # untrusted bot messages per 10s
    "bot_interaction_threshold": 10,        # untrusted bot interaction replies per 10s
    "auto_reports": True,                   # post a report when a critical incident is created
    "setup_auto": True,
    "setup_verification": False,
}

# Values that must be treated as integers when loaded from JSON-free storage
EXTRA_INT_KEYS = ("quarantine_expiration_hours", "risk_decay_per_hour", "risk_alert_threshold",
                  "adaptive_raid_sensitivity", "incident_retention_days")
EXTRA_BOOL_KEYS = ("quarantine_enabled", "quarantine_recovery", "quarantine_restore_roles", "risk_enabled",
                   "adaptive_raid", "bot_monitor_enabled", "cross_correlation", "setup_auto", "setup_verification")

SEVERITIES = ("low", "medium", "high", "critical")

#: Detector key -> default severity, used by the risk engine and incident records.
MODULE_SEVERITY: dict[str, str] = {
    "anti_spam": "low", "anti_duplicate": "low", "anti_caps": "low", "anti_zalgo": "medium",
    "anti_emoji": "low", "anti_mass_mention": "medium", "anti_everyone": "medium", "anti_invite": "medium",
    "anti_link": "low", "anti_scam": "high", "anti_phishing": "high", "anti_attachments": "low",
    "anti_stickers": "low", "anti_char_flood": "low", "anti_blocked_words": "medium",
    "anti_webhook_spam": "medium",
    "anti_raid": "critical", "anti_bot_join": "high", "anti_alt": "medium", "account_age": "low",
    "avatar_check": "low", "username_filter": "medium", "nickname_filter": "low", "join_flood": "high",
    "suspicious_account": "medium",
    "anti_channel_delete": "high", "anti_channel_create": "medium", "anti_role_delete": "high",
    "anti_role_create": "medium", "anti_webhook_create": "medium", "anti_webhook_update": "medium",
    "anti_bot_add": "high", "anti_server_settings": "medium", "anti_prune": "high",
    "anti_perm_changes": "critical", "anti_mass_ban": "critical", "anti_mass_kick": "critical",
    "anti_mass_role_update": "high", "anti_mass_perm_change": "critical", "anti_emoji_delete": "medium",
    "anti_sticker_delete": "low", "anti_thread_abuse": "medium", "anti_event_abuse": "low",
    "anti_invite_abuse": "medium", "anti_webhook_spoof": "high",
}
SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}
SEVERITY_EMOJI = {"low": "🟢", "medium": "🟡", "high": "🟠", "critical": "🔴"}


def module_severity(key: str) -> str:
    return MODULE_SEVERITY.get(key, "medium")

# Always whitelisted on every server (user, bot, role, channel or category IDs)
WHITELIST_IDS: frozenset[int] = frozenset({1219514896778133594})


def config_pages() -> list[tuple[str, list[ModuleDef]]]:
    pages: list[tuple[str, list[ModuleDef]]] = []
    for cat, mods in MODULES_BY_CATEGORY.items():
        for i in range(0, len(mods), MODULES_PER_PAGE):
            pages.append((cat, mods[i:i + MODULES_PER_PAGE]))
    return pages


# ---------------------------------------------------------------------------
# Runtime state (RAM cache)
# ---------------------------------------------------------------------------
ZERO_WIDTH_RE = re.compile("[\u200b-\u200f\u2060\ufeff\u00ad]")


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", ZERO_WIDTH_RE.sub("", text)).casefold()


@dataclass
class ModuleState:
    enabled: bool = False
    settings: dict[str, Any] = field(default_factory=dict)


SET_TABLES = {
    "whitelist": ("whitelist", "target_id"),
    "trusted_users": ("trusted_users", "user_id"),
    "trusted_roles": ("trusted_roles", "role_id"),
    "exempt_channels": ("exempt_channels", "channel_id"),
    "exempt_roles": ("exempt_roles", "role_id"),
    "exempt_members": ("exempt_members", "user_id"),
}


class GuildState:
    def __init__(self, guild_id: int) -> None:
        self.guild_id = guild_id
        self.enabled = True
        self.quarantine_role_id: int | None = None
        self.exempt_admins = True
        self.escalation: dict[str, Any] = json.loads(json.dumps(DEFAULT_ESCALATION))
        self.created_at = int(time.time())
        self.updated_at = self.created_at
        self.modules: dict[str, ModuleState] = {}
        for m in MODULES:
            self.modules[m.key] = ModuleState(False, self.default_settings(m))
        self.trusted_users: set[int] = set()
        self.trusted_roles: set[int] = set()
        self.exempt_channels: set[int] = set()
        self.exempt_roles: set[int] = set()
        self.exempt_members: set[int] = set()
        self.whitelist: set[int] = set()  # !whitelist: user / bot / role / channel / category IDs
        self.blocked_words: set[str] = set()
        self.trusted_bots: set[int] = set()
        self.extras: dict[str, Any] = json.loads(json.dumps(DEFAULT_EXTRAS))
        self._blocked_cache: dict[bool, re.Pattern[str] | None] = {}
        self.log_channels: dict[str, list[Any]] = {c: [None, True] for c in LOG_CATEGORIES}
        self._active: dict[str, list[str]] = {}
        self.rebuild_active()

    # ---------------------------------------------------------- extras
    def x(self, key: str) -> Any:
        """Read a guild-level extra setting (falls back to the factory default)."""
        return self.extras.get(key, DEFAULT_EXTRAS.get(key))

    def xint(self, key: str) -> int:
        """Integer extra where 0 is a real value (``x(key) or default`` would lose it)."""
        try:
            return int(self.x(key))
        except (TypeError, ValueError):
            return int(DEFAULT_EXTRAS.get(key) or 0)

    def severity(self, key: str) -> str:
        return MODULE_SEVERITY.get(key, "medium")

    # ------------------------------------------------------------ helpers
    @staticmethod
    def default_settings(m: ModuleDef) -> dict[str, Any]:
        out: dict[str, Any] = {"action": m.default_action, **COMMON_DEFAULTS, "ignored_ids": []}
        for s in m.settings:
            out[s.key] = list(s.default) if s.kind == "list" else s.default
        return out

    def rebuild_active(self) -> None:
        self._active = {
            c: [m.key for m in MODULES_BY_CATEGORY[c] if self.modules[m.key].enabled]
            for c in CATEGORIES
        }

    def active(self, category: str) -> list[str]:
        return self._active.get(category, []) if self.enabled else []

    def on(self, key: str) -> bool:
        return self.enabled and self.modules[key].enabled

    def settings(self, key: str) -> dict[str, Any]:
        return self.modules[key].settings

    def enabled_count(self) -> int:
        return sum(1 for m in self.modules.values() if m.enabled)

    def is_active(self) -> bool:
        return self.enabled and self.enabled_count() > 0

    def log_on(self, category: str) -> bool:
        return bool(self.log_channels[category][1])

    def blocked_pattern(self, whole_word: bool) -> re.Pattern[str] | None:
        if whole_word in self._blocked_cache:
            return self._blocked_cache[whole_word]
        pattern = None
        if self.blocked_words:
            words = sorted((re.escape(normalize_text(w)) for w in self.blocked_words), key=len, reverse=True)
            body = "|".join(words)
            pattern = re.compile(rf"(?<!\w)(?:{body})(?!\w)" if whole_word else body)
        self._blocked_cache[whole_word] = pattern
        return pattern

    def invalidate_blocked(self) -> None:
        self._blocked_cache.clear()


class ConfigStore:
    """Persistent per-guild config with a RAM cache. All mutations write through."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.on_enable = None  # callback(state), set by the cog
        self.states: dict[int, GuildState] = {}

    # ------------------------------------------------------------- loading
    async def load_all(self) -> None:
        rows = await self.db.fetchall("SELECT * FROM guild_config")
        for r in rows:
            st = GuildState(r["guild_id"])
            st.enabled = bool(r["enabled"])
            st.quarantine_role_id = r["quarantine_role_id"]
            st.exempt_admins = bool(r["exempt_admins"])
            st.created_at, st.updated_at = r["created_at"], r["updated_at"]
            if r["escalation"]:
                try:
                    st.escalation = json.loads(r["escalation"])
                except json.JSONDecodeError:
                    pass
            self.states[st.guild_id] = st
        if not self.states:
            return
        for r in await self.db.fetchall("SELECT * FROM automod_modules"):
            st = self.states.get(r["guild_id"])
            if st and r["module"] in st.modules:
                st.modules[r["module"]].enabled = bool(r["enabled"])
        for r in await self.db.fetchall("SELECT * FROM automod_settings"):
            st = self.states.get(r["guild_id"])
            if st and r["module"] in st.modules:
                try:
                    st.modules[r["module"]].settings.update(json.loads(r["settings"]))
                except json.JSONDecodeError:
                    pass
        for attr, (table, col) in SET_TABLES.items():
            for r in await self.db.fetchall(f"SELECT guild_id, {col} AS v FROM {table}"):
                st = self.states.get(r["guild_id"])
                if st:
                    getattr(st, attr).add(r["v"])
        for r in await self.db.fetchall("SELECT * FROM blocked_words"):
            st = self.states.get(r["guild_id"])
            if st:
                st.blocked_words.add(r["word"])
        for r in await self.db.fetchall("SELECT * FROM log_channels"):
            st = self.states.get(r["guild_id"])
            if st and r["category"] in st.log_channels:
                st.log_channels[r["category"]] = [r["channel_id"], bool(r["enabled"])]
        try:
            extra_rows = await self.db.fetchall("SELECT guild_id, key, value FROM guild_settings")
        except Exception:  # noqa: BLE001 - table exists from migration v5 onward
            extra_rows = []
        for r in extra_rows:
            st = self.states.get(r["guild_id"])
            if st is None:
                continue
            try:
                st.extras[r["key"]] = json.loads(r["value"]) if r["value"] is not None else None
            except (TypeError, ValueError):
                st.extras[r["key"]] = r["value"]
        for r in await self.db.fetchall("SELECT guild_id, bot_id FROM trusted_bots"):
            st = self.states.get(r["guild_id"])
            if st:
                st.trusted_bots.add(r["bot_id"])
        for st in self.states.values():
            st.rebuild_active()

    def peek(self, guild_id: int) -> GuildState | None:
        return self.states.get(guild_id)

    async def get(self, guild_id: int) -> GuildState:
        st = self.states.get(guild_id)
        if st is not None:
            return st
        st = GuildState(guild_id)
        self.states[guild_id] = st
        now = int(time.time())
        await self.db.execute(
            "INSERT OR IGNORE INTO guild_config (guild_id, enabled, exempt_admins, escalation, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?)",
            (guild_id, 1, 1, json.dumps(st.escalation), now, now),
        )
        return st

    async def _touch(self, st: GuildState) -> None:
        st.updated_at = int(time.time())
        await self.db.execute("UPDATE guild_config SET updated_at=? WHERE guild_id=?", (st.updated_at, st.guild_id))

    # ------------------------------------------------------------- modules
    async def set_modules_enabled(self, st: GuildState, keys: Iterable[str], enabled: bool) -> None:
        keys = [k for k in keys if k in st.modules]
        stmts = [
            ("INSERT INTO automod_modules (guild_id, module, enabled) VALUES (?,?,?) "
             "ON CONFLICT(guild_id, module) DO UPDATE SET enabled=excluded.enabled",
             (st.guild_id, k, int(enabled)))
            for k in keys
        ]
        if enabled and keys and not st.enabled:
            st.enabled = True
            stmts.append(("UPDATE guild_config SET enabled=1 WHERE guild_id=?", (st.guild_id,)))
        await self.db.transaction(stmts)
        for k in keys:
            st.modules[k].enabled = enabled
        st.rebuild_active()
        await self._touch(st)
        if enabled and keys and self.on_enable:
            self.on_enable(st)

    async def toggle_module(self, st: GuildState, key: str) -> bool:
        new = not st.modules[key].enabled
        await self.set_modules_enabled(st, [key], new)
        return new

    async def set_all(self, st: GuildState, enabled: bool) -> None:
        await self.set_modules_enabled(st, [m.key for m in MODULES], enabled)
        st.enabled = enabled
        await self.db.execute("UPDATE guild_config SET enabled=? WHERE guild_id=?", (int(enabled), st.guild_id))

    async def update_settings(self, st: GuildState, key: str, updates: dict[str, Any]) -> None:
        st.modules[key].settings.update(updates)
        await self.db.execute(
            "INSERT INTO automod_settings (guild_id, module, settings) VALUES (?,?,?) "
            "ON CONFLICT(guild_id, module) DO UPDATE SET settings=excluded.settings",
            (st.guild_id, key, json.dumps(st.modules[key].settings)),
        )
        await self._touch(st)

    # ------------------------------------------------------------- global
    async def toggle_id(self, st: GuildState, attr: str, value: int) -> bool:
        table, col = SET_TABLES[attr]
        bucket: set[int] = getattr(st, attr)
        if value in bucket:
            bucket.discard(value)
            await self.db.execute(f"DELETE FROM {table} WHERE guild_id=? AND {col}=?", (st.guild_id, value))
            added = False
        else:
            bucket.add(value)
            await self.db.execute(f"INSERT OR IGNORE INTO {table} (guild_id, {col}) VALUES (?,?)", (st.guild_id, value))
            added = True
        await self._touch(st)
        return added

    async def set_quarantine_role(self, st: GuildState, role_id: int | None) -> None:
        st.quarantine_role_id = role_id
        await self.db.execute("UPDATE guild_config SET quarantine_role_id=? WHERE guild_id=?", (role_id, st.guild_id))
        await self._touch(st)

    async def set_exempt_admins(self, st: GuildState, value: bool) -> None:
        st.exempt_admins = value
        await self.db.execute("UPDATE guild_config SET exempt_admins=? WHERE guild_id=?", (int(value), st.guild_id))
        await self._touch(st)

    async def set_escalation(self, st: GuildState, data: dict[str, Any]) -> None:
        st.escalation = data
        await self.db.execute("UPDATE guild_config SET escalation=? WHERE guild_id=?", (json.dumps(data), st.guild_id))
        await self._touch(st)

    async def set_blocked_words(self, st: GuildState, words: Iterable[str]) -> None:
        clean = {normalize_text(w).strip() for w in words if w and w.strip()}
        stmts = [("DELETE FROM blocked_words WHERE guild_id=?", (st.guild_id,))]
        stmts += [("INSERT OR IGNORE INTO blocked_words (guild_id, word) VALUES (?,?)", (st.guild_id, w)) for w in clean]
        await self.db.transaction(stmts)
        st.blocked_words = clean
        st.invalidate_blocked()
        await self._touch(st)

    async def set_log_channel(self, st: GuildState, category: str, channel_id: int | None) -> None:
        st.log_channels[category][0] = channel_id
        await self._save_log(st, category)

    async def set_log_enabled(self, st: GuildState, category: str, enabled: bool) -> None:
        st.log_channels[category][1] = enabled
        await self._save_log(st, category)

    async def _save_log(self, st: GuildState, category: str) -> None:
        ch, en = st.log_channels[category]
        await self.db.execute(
            "INSERT INTO log_channels (guild_id, category, channel_id, enabled) VALUES (?,?,?,?) "
            "ON CONFLICT(guild_id, category) DO UPDATE SET channel_id=excluded.channel_id, enabled=excluded.enabled",
            (st.guild_id, category, ch, int(en)),
        )
        await self._touch(st)

    # ------------------------------------------------------ extras / bots
    async def set_extra(self, st: GuildState, key: str, value: Any) -> None:
        """Persist one guild-level extra setting (JSON encoded)."""
        st.extras[key] = value
        await self.db.execute(
            "INSERT INTO guild_settings (guild_id, key, value) VALUES (?,?,?) "
            "ON CONFLICT(guild_id, key) DO UPDATE SET value=excluded.value",
            (st.guild_id, key, json.dumps(value)),
        )
        await self._touch(st)

    async def toggle_trusted_bot(self, st: GuildState, bot_id: int, actor_id: int | None = None) -> bool:
        """Add/remove a bot from the per-guild trusted registry. Returns True when added."""
        if bot_id in st.trusted_bots:
            st.trusted_bots.discard(bot_id)
            await self.db.execute("DELETE FROM trusted_bots WHERE guild_id=? AND bot_id=?", (st.guild_id, bot_id))
            added = False
        else:
            st.trusted_bots.add(bot_id)
            await self.db.execute(
                "INSERT OR REPLACE INTO trusted_bots (guild_id, bot_id, added_by, added_at) VALUES (?,?,?,?)",
                (st.guild_id, bot_id, actor_id, int(time.time())),
            )
            added = True
        await self._touch(st)
        return added

    async def reset(self, st: GuildState) -> None:
        """Restore factory defaults (history/statistics are kept)."""
        gid = st.guild_id
        tables = ["automod_modules", "automod_settings", "trusted_users", "trusted_roles", "exempt_channels",
                  "exempt_roles", "exempt_members", "whitelist", "blocked_words", "log_channels", "guild_settings"]
        fresh = GuildState(gid)
        fresh.created_at = st.created_at
        stmts = [(f"DELETE FROM {t} WHERE guild_id=?", (gid,)) for t in tables if t != "guild_settings"]
        # Only the server owner changes quarantine access, so a reset must not wipe it.
        access = st.extras.get("quarantine_access_ids")
        if access:
            fresh.extras["quarantine_access_ids"] = access
        stmts.append(("DELETE FROM guild_settings WHERE guild_id=? AND key!='quarantine_access_ids'", (gid,)))
        stmts.append((
            "UPDATE guild_config SET enabled=1, quarantine_role_id=NULL, exempt_admins=1, escalation=?, updated_at=? "
            "WHERE guild_id=?", (json.dumps(fresh.escalation), int(time.time()), gid)))
        await self.db.transaction(stmts)
        fresh.trusted_bots = set(st.trusted_bots)  # trusted bots survive a config reset
        self.states[gid] = fresh