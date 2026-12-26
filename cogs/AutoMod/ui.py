from __future__ import annotations

import functools
import io
import logging
import time
from typing import TYPE_CHECKING, Any, Awaitable, Callable

import discord

from . import (botsecurity, hierarchy, incidents as inc, quarantine, scanner, setup_wizard,
               simulation)
from .config import (
    ACTION_LABELS, CATEGORIES, ESCALATION_STEP_ACTIONS, LOG_CATEGORIES, MODULE_MAP, MODULES,
    MODULES_BY_CATEGORY, MODULE_SEVERITY, SEVERITIES, ModuleDef, Setting, config_pages,
)
from .monitoring import start_of_today_ts

if TYPE_CHECKING:  # pragma: no cover
    from .automod import AutoMod

log = logging.getLogger("automod.ui")

GREEN, GREY, RED, BLUE, ORANGE, PURPLE = (
    discord.Colour(c) for c in (0x2ECC71, 0x95A5A6, 0xE74C3C, 0x3498DB, 0xE67E22, 0x9B59B6))
PAGES = config_pages()
ST = discord.ButtonStyle

#: The 15 security dashboard pages, in menu order.
SECURITY_PAGES: dict[str, str] = {
    "overview": "Security Overview",
    "bots": "Bot Security",
    "antiraid": "Anti-Raid",
    "threat": "Threat Intelligence",
    "risk": "Risk Analysis",
    "permissions": "Permission Scanner",
    "config": "Security Configuration Scanner",
    "incidents": "Incident History",
    "reports": "Security Reports",
    "trusted": "Trusted Users & Bots",
    "detectors": "Detector Configuration",
    "setup": "Automatic Setup",
    "hierarchy": "Bot Role Hierarchy",
    "quarantine": "Quarantine Management",
    "settings": "System Settings",
}

#: Emoji shown next to each page in the console selector.
SECURITY_PAGE_ICONS: dict[str, str] = {
    "overview": "🛡️", "bots": "🤖", "antiraid": "🚨", "threat": "🕵️", "risk": "📊",
    "permissions": "🔑", "config": "🧩", "incidents": "🗂️", "reports": "🧾", "trusted": "✅",
    "detectors": "🎛️", "setup": "🧙", "hierarchy": "🪜", "quarantine": "🔒", "settings": "⚙️",
}


def onoff(flag: bool) -> str:
    return "🟢 **ON**" if flag else "🔴 **OFF**"


def fmt_value(kind: str, value: Any) -> str:
    if kind == "bool":
        return "yes" if value else "no"
    if kind == "list":
        if not value:
            return "none"
        txt = ", ".join(str(v) for v in value[:6])
        return txt + (f" (+{len(value) - 6})" if len(value) > 6 else "")
    return str(value)


def mentions(ids: set[int], prefix: str, limit: int = 8) -> str:
    if not ids:
        return "none"
    shown = " ".join(f"<{prefix}{i}>" for i in list(ids)[:limit])
    return shown + (f" (+{len(ids) - limit})" if len(ids) > limit else "")


# ---------------------------------------------------------------------------
# Base view
# ---------------------------------------------------------------------------
class BaseView(discord.ui.LayoutView):
    def __init__(self, cog: "AutoMod", owner_id: int, guild: discord.Guild, prefix: str,
                 message: discord.Message | None = None, timeout: float = 600) -> None:
        super().__init__(timeout=timeout)
        self.cog = cog
        self.owner_id = owner_id
        self.guild = guild
        self.prefix = prefix
        self.message = message
        self._busy = False

    # --- lifecycle -------------------------------------------------------
    async def load(self) -> None:
        """Fetch async data before build()."""

    def build(self) -> None:
        raise NotImplementedError

    @property
    def state(self):
        return self.cog.store.peek(self.guild.id)

    def _clone_args(self) -> tuple:
        return (self.cog, self.owner_id, self.guild, self.prefix)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("❌ Only the person who opened this dashboard can use these buttons.", ephemeral=True)
            return False
        perms = getattr(interaction.user, "guild_permissions", None)
        if perms is None or not (perms.administrator or perms.manage_guild):
            await interaction.response.send_message("❌ You need **Manage Server**.", ephemeral=True)
            return False
        if self.state is None:
            await interaction.response.send_message("❌ Config not ready, run the command again.", ephemeral=True)
            return False
        return True

    async def on_timeout(self) -> None:
        for child in self.walk_children():
            if hasattr(child, "disabled"):
                child.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item) -> None:
        log.exception("UI error in %s", type(self).__name__, exc_info=error)
        text = "❌ Something went wrong."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(text, ephemeral=True)
            else:
                await interaction.response.send_message(text, ephemeral=True)
        except discord.HTTPException:
            pass

    # --- widgets ---------------------------------------------------------
    def wrap(self, cb: Callable[[discord.Interaction], Awaitable[None]]):
        @functools.wraps(cb)
        async def inner(interaction: discord.Interaction) -> None:
            if self._busy:  # anti double-click
                if not interaction.response.is_done():
                    await interaction.response.send_message("⏳ Working, please wait…", ephemeral=True)
                return
            self._busy = True
            try:
                await cb(interaction)
            finally:
                self._busy = False
        return inner

    def button(self, label: str, cb, style: ST = ST.secondary, disabled: bool = False) -> discord.ui.Button:
        b = discord.ui.Button(label=label, style=style, disabled=disabled)
        b.callback = self.wrap(cb)
        return b

    @staticmethod
    def row(*items: discord.ui.Item) -> discord.ui.ActionRow:
        r = discord.ui.ActionRow()
        for it in items:
            r.add_item(it)
        return r

    def string_select(self, placeholder: str, options: list[discord.SelectOption], cb, *, min_values=1, max_values=1):
        sel = discord.ui.Select(placeholder=placeholder, options=options, min_values=min_values, max_values=max_values)

        async def handler(interaction: discord.Interaction) -> None:
            await cb(interaction, list(sel.values))
        sel.callback = self.wrap(handler)
        return sel

    def entity_select(self, sel: discord.ui.Item, cb):
        async def handler(interaction: discord.Interaction) -> None:
            await cb(interaction, list(sel.values))
        sel.callback = self.wrap(handler)
        return sel

    # --- navigation ------------------------------------------------------
    async def redraw(self, interaction: discord.Interaction) -> None:
        """Rebuild this same view in place (edit_message, no new message)."""
        await self.load()
        self.clear_items()
        self.build()
        await self._show(interaction, self)

    async def go(self, interaction: discord.Interaction, view: "BaseView") -> None:
        view.message = interaction.message or self.message
        await view.load()
        view.build()
        self.stop()
        await self._show(interaction, view)

    async def _show(self, interaction: discord.Interaction, view: "BaseView") -> None:
        response = interaction.response
        if not response.is_done():
            await response.edit_message(view=view)
        elif response.type in (discord.InteractionResponseType.deferred_message_update,
                               discord.InteractionResponseType.message_update):
            await interaction.edit_original_response(view=view)
        elif (message := interaction.message or self.message) is not None:
            # An ephemeral notice was the response: edit the dashboard message itself.
            await message.edit(view=view)

    def dashboard(self) -> "DashboardView":
        return DashboardView(*self._clone_args())

    async def deny(self, interaction: discord.Interaction, text: str) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
class DashboardView(BaseView):
    async def load(self) -> None:
        self.data = await self.cog.dashboard_data(self.guild)

    def build(self) -> None:
        st, d = self.state, self.data
        total = len(MODULES)
        on = st.enabled_count()
        status = "ENABLED" if st.is_active() else "DISABLED"
        c = discord.ui.Container(accent_colour=GREEN if st.is_active() else GREY)
        c.add_item(discord.ui.TextDisplay(
            f"## 🛡️ AutoMod Dashboard\n"
            f"**{self.guild.name}** • `{self.guild.id}`\n"
            f"**Status:** {'🟢' if st.is_active() else '🔴'} **{status}**\n"
            f"**Modules:** ✅ {on} on • ❌ {total - on} off\n"
            f"**Violations today:** {d['violations']}\n"
            f"**Members warned:** {d['warned']}\n"
            f"**Moderation actions today:** {d['actions']}\n"
            f"**Security incidents:** {d.get('incidents', 0)} "
            f"(🔴 {d.get('critical', 0)} critical)\n"
            f"**Prefix:** `{self.prefix}`\n"
            f"-# Last updated <t:{st.updated_at}:R>"))
        c.add_item(discord.ui.Separator())
        c.add_item(self.row(
            self.button("Security Console", self.on_security, ST.primary),
            self.button("Configuration", self.on_config),
            self.button("Monitoring", self.on_monitor),
            self.button("Logs", self.on_logs)))
        c.add_item(self.row(
            self.button("Statistics", self.on_stats),
            self.button("Quarantine", self.on_quarantine, ST.danger),
            self.button("Setup Wizard", self.on_setup)))
        c.add_item(self.row(
            self.button("Enable All", self.on_enable_all, ST.success),
            self.button("Disable All", self.on_disable_all, ST.danger),
            self.button("Reset Config", self.on_reset, ST.danger)))
        c.add_item(self.row(
            self.button("Global Settings", self.on_global),
            self.button("Log Channels", self.on_logchannels),
            self.button("Refresh", self.on_refresh)))
        self.add_item(c)

    async def on_refresh(self, i): await self.redraw(i)
    async def on_config(self, i): await self.go(i, ConfigView(*self._clone_args(), page=0))
    async def on_monitor(self, i): await self.go(i, MonitorView(*self._clone_args(), page="overview", back=True))
    async def on_logs(self, i): await self.go(i, LogsView(*self._clone_args()))
    async def on_stats(self, i): await self.go(i, StatsView(*self._clone_args()))
    async def on_global(self, i): await self.go(i, GlobalView(*self._clone_args()))
    async def on_logchannels(self, i): await self.go(i, LogChannelsView(*self._clone_args()))
    async def on_security(self, i): await self.go(i, SecurityView(*self._clone_args(), page="overview"))
    async def on_quarantine(self, i): await self.go(i, SecurityView(*self._clone_args(), page="quarantine"))
    async def on_setup(self, i): await self.go(i, SecurityView(*self._clone_args(), page="setup"))

    async def on_enable_all(self, i):
        async def do():
            await self.cog.store.set_all(self.state, True)
        await self.go(i, ConfirmView(*self._clone_args(), text="Enable **all** AutoMod modules?", confirm_label="Enable All",
                                     on_confirm=do))

    async def on_disable_all(self, i):
        async def do():
            await self.cog.store.set_all(self.state, False)
        await self.go(i, ConfirmView(*self._clone_args(), text="Disable **all** AutoMod modules? The bot will stop moderating.",
                                     confirm_label="Disable All", on_confirm=do))

    async def on_reset(self, i):
        if True and not await self.cog.jail.can_manage(self.guild, i.user):
            return await self.deny(i, "❌ You need quarantine access to reset the configuration. Ask the server owner.")
        async def do():
            await self.cog.store.reset(self.state)
        await self.go(i, ConfirmView(
            *self._clone_args(),
            text="Reset **all settings** to default? (modules, thresholds, whitelists, blocked words, log channels). "
                 "Violation history and statistics are kept.",
            confirm_label="Reset Config", on_confirm=do))


class ConfirmView(BaseView):
    def __init__(self, *args, text: str, confirm_label: str, on_confirm: Callable[[], Awaitable[None]]) -> None:
        super().__init__(*args, timeout=120)
        self.text, self.confirm_label, self.on_confirm = text, confirm_label, on_confirm

    def build(self) -> None:
        c = discord.ui.Container(accent_colour=ORANGE)
        c.add_item(discord.ui.TextDisplay(f"## ⚠️ Confirm\n{self.text}"))
        c.add_item(discord.ui.Separator())
        c.add_item(self.row(self.button(self.confirm_label, self.yes, ST.danger), self.button("Cancel", self.no)))
        self.add_item(c)

    async def yes(self, i):
        await self.on_confirm()
        await self.go(i, self.dashboard())

    async def no(self, i):
        await self.go(i, self.dashboard())


# ---------------------------------------------------------------------------
# Configuration (paged)
# ---------------------------------------------------------------------------
class ConfigView(BaseView):
    def __init__(self, *args, page: int = 0) -> None:
        super().__init__(*args)
        self.page = page % len(PAGES)

    def build(self) -> None:
        st = self.state
        cat, mods = PAGES[self.page]
        self.add_item(discord.ui.TextDisplay(
            f"## ⚙️ AUTOMOD CONFIGURATION\n**{CATEGORIES[cat]}** • page {self.page + 1}/{len(PAGES)}"))
        for m in mods:
            ms = st.modules[m.key]
            c = discord.ui.Container(accent_colour=GREEN if ms.enabled else GREY)
            c.add_item(discord.ui.TextDisplay(
                f"### {m.name}\nStatus: {onoff(ms.enabled)} • Action: `{ACTION_LABELS[ms.settings['action']]}`\n-# {m.description}"))
            c.add_item(discord.ui.Separator(visible=False))
            c.add_item(self.row(
                self.button("Disable" if ms.enabled else "Enable", self._toggler(m.key),
                            ST.danger if ms.enabled else ST.success),
                self.button("Settings", self._opener(m.key), ST.primary)))
            self.add_item(c)
        foot = discord.ui.Container(accent_colour=BLUE)
        options = [discord.SelectOption(label=m.name[:100], value=m.key,
                                        description="Currently ON" if st.modules[m.key].enabled else "Currently OFF")
                   for m in mods]
        foot.add_item(self.row(self.string_select("Bulk toggle: choose modules to flip ON/OFF", options, self.on_bulk,
                                                  min_values=1, max_values=len(options))))
        foot.add_item(self.row(self.button("Enable Category", self.on_cat_on, ST.success),
                               self.button("Disable Category", self.on_cat_off, ST.danger)))
        foot.add_item(self.row(self.button("Previous Page", self.on_prev, disabled=len(PAGES) < 2),
                               self.button("Next Page", self.on_next, disabled=len(PAGES) < 2),
                               self.button("Refresh", self.on_refresh),
                               self.button("Back to Dashboard", self.on_back)))
        self.add_item(foot)

    def _toggler(self, key: str):
        async def cb(i):
            await self.cog.store.toggle_module(self.state, key)
            await self.redraw(i)
        return cb

    def _opener(self, key: str):
        async def cb(i):
            await self.go(i, ModuleView(*self._clone_args(), key=key, page=self.page))
        return cb

    async def on_bulk(self, i, values):
        st = self.state
        for key in values:
            await self.cog.store.set_modules_enabled(st, [key], not st.modules[key].enabled)
        await self.redraw(i)

    async def on_cat_on(self, i):
        await self.cog.store.set_modules_enabled(self.state, [m.key for m in MODULES_BY_CATEGORY[PAGES[self.page][0]]], True)
        await self.redraw(i)

    async def on_cat_off(self, i):
        await self.cog.store.set_modules_enabled(self.state, [m.key for m in MODULES_BY_CATEGORY[PAGES[self.page][0]]], False)
        await self.redraw(i)

    async def on_prev(self, i):
        self.page = (self.page - 1) % len(PAGES)
        await self.redraw(i)

    async def on_next(self, i):
        self.page = (self.page + 1) % len(PAGES)
        await self.redraw(i)

    async def on_refresh(self, i): await self.redraw(i)
    async def on_back(self, i): await self.go(i, self.dashboard())


# ---------------------------------------------------------------------------
# Modals
# ---------------------------------------------------------------------------
def parse_setting(s: Setting, raw: str) -> Any:
    raw = raw.strip()
    if s.kind == "int":
        value = int(raw)
        if not (s.lo <= value <= s.hi):
            raise ValueError(f"{s.label}: must be between {s.lo} and {s.hi}")
        return value
    if s.kind == "bool":
        low = raw.lower()
        if low in ("true", "yes", "on", "1"):
            return True
        if low in ("false", "no", "off", "0"):
            return False
        raise ValueError(f"{s.label}: use true/false")
    items: list[str] = []
    for part in raw.replace("\n", ",").split(","):
        part = part.strip().lower()
        if part and part not in items:
            items.append(part)
    if len(items) > 200:
        raise ValueError(f"{s.label}: at most 200 entries")
    return items


def raw_value(s: Setting, value: Any) -> str:
    if s.kind == "list":
        return ", ".join(value)
    if s.kind == "bool":
        return "true" if value else "false"
    return str(value)


class SettingsModal(discord.ui.Modal):
    def __init__(self, view: BaseView, key: str, settings: list[Setting], title: str) -> None:
        super().__init__(title=title[:45], timeout=300)
        self.parent, self.key, self.specs = view, key, settings
        current = view.state.settings(key)
        self.inputs: dict[str, discord.ui.TextInput] = {}
        for s in settings:
            hint = f"{s.lo}-{s.hi}" if s.kind == "int" else ("true/false" if s.kind == "bool" else "comma separated")
            ti = discord.ui.TextInput(
                label=s.label[:45], default=raw_value(s, current.get(s.key, s.default))[:1000],
                placeholder=hint, required=s.kind != "list",
                style=discord.TextStyle.paragraph if s.kind == "list" else discord.TextStyle.short,
                max_length=1000)
            self.inputs[s.key] = ti
            self.add_item(ti)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        perms = getattr(interaction.user, "guild_permissions", None)
        if interaction.user.id != self.parent.owner_id or perms is None or not (perms.administrator or perms.manage_guild):
            return await interaction.response.send_message("❌ No permission.", ephemeral=True)
        updates: dict[str, Any] = {}
        errors: list[str] = []
        for s in self.specs:
            try:
                updates[s.key] = parse_setting(s, self.inputs[s.key].value)
            except ValueError as exc:
                errors.append(str(exc) if "must" in str(exc) or ":" in str(exc) else f"{s.label}: invalid value")
        if errors:
            return await interaction.response.send_message("❌ " + "\n".join(errors), ephemeral=True)
        await self.parent.cog.store.update_settings(self.parent.state, self.key, updates)
        await self.parent.redraw(interaction)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.exception("Modal error", exc_info=error)
        if not interaction.response.is_done():
            await interaction.response.send_message("❌ Failed to save config.", ephemeral=True)


PUNISH_SETTINGS = (
    Setting("timeout_minutes", "Timeout duration (minutes)", "int", 10, 1, 40320),
    Setting("cooldown", "Action cooldown per user (seconds)", "int", 10, 0, 3600),
    Setting("ignored_ids", "Ignored user/role/channel IDs", "list", []),
)


class WordsModal(discord.ui.Modal):
    def __init__(self, view: BaseView) -> None:
        super().__init__(title="Blocked Words", timeout=300)
        self.parent = view
        self.words = discord.ui.TextInput(
            label="One word/phrase per line", style=discord.TextStyle.paragraph, required=False, max_length=4000,
            default="\n".join(sorted(view.state.blocked_words))[:4000])
        self.add_item(self.words)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        words = [w.strip() for w in self.words.value.replace(",", "\n").splitlines() if w.strip()]
        if len(words) > 500 or any(len(w) > 60 for w in words):
            return await interaction.response.send_message("❌ Max 500 words, each ≤ 60 characters.", ephemeral=True)
        await self.parent.cog.store.set_blocked_words(self.parent.state, words)
        await self.parent.redraw(interaction)


class EscalationModal(discord.ui.Modal):
    def __init__(self, view: BaseView) -> None:
        super().__init__(title="Escalation ladder", timeout=300)
        self.parent = view
        esc = view.state.escalation
        self.window = discord.ui.TextInput(label="Violation window (minutes)", default=str(esc["window_minutes"]), max_length=5)
        lines = []
        for step in esc["steps"]:
            lines.append(step["action"] + (f" {step['minutes']}" if step.get("minutes") else ""))
        self.steps = discord.ui.TextInput(
            label="Steps (one per line)", style=discord.TextStyle.paragraph, default="\n".join(lines),
            placeholder="warn\ntimeout 10\ntimeout 60\nnotify", max_length=500)
        self.add_item(self.window)
        self.add_item(self.steps)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            window = int(self.window.value)
            if not 1 <= window <= 10080:
                raise ValueError("window")
            steps = []
            for line in self.steps.value.splitlines():
                parts = line.strip().lower().split()
                if not parts:
                    continue
                if parts[0] not in ESCALATION_STEP_ACTIONS:
                    raise ValueError(parts[0])
                step: dict[str, Any] = {"action": parts[0]}
                if parts[0] == "timeout":
                    step["minutes"] = max(1, min(int(parts[1]) if len(parts) > 1 else 10, 40320))
                steps.append(step)
            if not 1 <= len(steps) <= 10:
                raise ValueError("steps")
        except ValueError as exc:
            return await interaction.response.send_message(
                f"❌ Invalid (`{exc}`). Use: {', '.join(ESCALATION_STEP_ACTIONS)}; e.g. `timeout 10`. 1–10 steps.",
                ephemeral=True)
        await self.parent.cog.store.set_escalation(self.parent.state, {"window_minutes": window, "steps": steps})
        await self.parent.redraw(interaction)


# ---------------------------------------------------------------------------
# Module settings
# ---------------------------------------------------------------------------
class ModuleView(BaseView):
    def __init__(self, *args, key: str, page: int) -> None:
        super().__init__(*args)
        self.key, self.page = key, page

    @property
    def mod(self) -> ModuleDef:
        return MODULE_MAP[self.key]

    def build(self) -> None:
        st, m = self.state, self.mod
        ms = st.modules[self.key]
        lines = [f"## {m.name}", f"{m.description}", f"**Status:** {onoff(ms.enabled)}",
                 f"**Action:** `{ACTION_LABELS[ms.settings['action']]}`"]
        if ms.settings["action"] in ("timeout", "escalate"):
            lines.append(f"**Timeout:** {ms.settings['timeout_minutes']} min")
        lines.append(f"**Cooldown:** {ms.settings['cooldown']}s")
        for s in m.settings:
            lines.append(f"**{s.label}:** {fmt_value(s.kind, ms.settings[s.key])}")
        if self.key == "anti_blocked_words":
            lines.append(f"**Words stored:** {len(st.blocked_words)}")
        if m.target == "actor":
            lines.append("-# Punishes the audit-log executor only when identified; trusted users/roles are never punished.")
        c = discord.ui.Container(accent_colour=GREEN if ms.enabled else GREY)
        c.add_item(discord.ui.TextDisplay("\n".join(lines)[:3500]))
        c.add_item(discord.ui.Separator())
        options = [discord.SelectOption(label=ACTION_LABELS[a], value=a, default=a == ms.settings["action"]) for a in m.actions]
        c.add_item(self.row(self.string_select("Action when triggered", options, self.on_action)))
        buttons = [
            self.button("Disable" if ms.enabled else "Enable", self.on_toggle, ST.danger if ms.enabled else ST.success),
            self.button("Thresholds", self.on_thresholds, ST.primary, disabled=not m.settings),
            self.button("Punishment", self.on_punish),
        ]
        if self.key == "anti_blocked_words":
            buttons.append(self.button("Edit Words", self.on_words))
        buttons.append(self.button("Back", self.on_back))
        c.add_item(self.row(*buttons))
        self.add_item(c)

    async def on_action(self, i, values):
        await self.cog.store.update_settings(self.state, self.key, {"action": values[0]})
        await self.redraw(i)

    async def on_toggle(self, i):
        await self.cog.store.toggle_module(self.state, self.key)
        await self.redraw(i)

    async def on_thresholds(self, i):
        await i.response.send_modal(SettingsModal(self, self.key, list(self.mod.settings), f"{self.mod.name} thresholds"))

    async def on_punish(self, i):
        await i.response.send_modal(SettingsModal(self, self.key, list(PUNISH_SETTINGS), "Punishment settings"))

    async def on_words(self, i):
        await i.response.send_modal(WordsModal(self))

    async def on_back(self, i):
        await self.go(i, ConfigView(*self._clone_args(), page=self.page))


# ---------------------------------------------------------------------------
# Global settings (trusted / exempt / quarantine / escalation)
# ---------------------------------------------------------------------------
GLOBAL_MODES = {
    "trusted_users": ("Trusted Users", "user"),
    "trusted_roles": ("Trusted Roles", "role"),
    "exempt_members": ("Exempt Members", "user"),
    "exempt_roles": ("Exempt Roles", "role"),
    "exempt_channels": ("Exempt Channels", "channel"),
    "quarantine_role": ("Quarantine Role", "role"),
}


class GlobalView(BaseView):
    def __init__(self, *args, mode: str = "trusted_users") -> None:
        super().__init__(*args)
        self.mode = mode

    def build(self) -> None:
        st = self.state
        esc = " → ".join(s["action"] + (f"({s['minutes']}m)" if s.get("minutes") else "") for s in st.escalation["steps"])
        q = f"<@&{st.quarantine_role_id}>" if st.quarantine_role_id else "not set"
        c = discord.ui.Container(accent_colour=BLUE)
        c.add_item(discord.ui.TextDisplay(
            "## 🔧 Global Settings\n"
            f"**Trusted Users:** {mentions(st.trusted_users, '@')}\n"
            f"**Trusted Roles:** {mentions(st.trusted_roles, '@&')}\n"
            f"**Exempt Members:** {mentions(st.exempt_members, '@')}\n"
            f"**Exempt Roles:** {mentions(st.exempt_roles, '@&')}\n"
            f"**Exempt Channels:** {mentions(st.exempt_channels, '#')}\n"
            f"**Quarantine Role:** {q}\n"
            f"**Exempt Admins/Manage Server (message & member modules):** {'yes' if st.exempt_admins else 'no'}\n"
            f"**Escalation** ({st.escalation['window_minutes']} min window): {esc}\n"
            "-# Select entries below to **toggle** them (add/remove). Trusted users/roles are never punished by Server Security."))
        c.add_item(discord.ui.Separator())
        options = [discord.SelectOption(label=v[0], value=k, default=k == self.mode) for k, v in GLOBAL_MODES.items()]
        c.add_item(self.row(self.string_select("What do you want to edit?", options, self.on_mode)))
        kind = GLOBAL_MODES[self.mode][1]
        if kind == "user":
            sel: discord.ui.Item = discord.ui.UserSelect(placeholder="Pick members to toggle", min_values=1, max_values=10)
        elif kind == "role":
            sel = discord.ui.RoleSelect(placeholder="Pick roles to toggle" if self.mode != "quarantine_role" else
                                        "Pick the quarantine role (pick again to clear)",
                                        min_values=1, max_values=10 if self.mode != "quarantine_role" else 1)
        else:
            sel = discord.ui.ChannelSelect(placeholder="Pick channels/categories to toggle", min_values=1, max_values=10)
        c.add_item(self.row(self.entity_select(sel, self.on_entities)))
        c.add_item(self.row(
            self.button("Toggle Exempt Admins", self.on_admins),
            self.button("Escalation", self.on_escalation),
            self.button("Back", self.on_back)))
        self.add_item(c)

    async def on_mode(self, i, values):
        self.mode = values[0]
        await self.redraw(i)

    async def on_entities(self, i, values):
        if self.mode == "quarantine_role" and not await self.cog.jail.can_manage(self.guild, i.user):
            return await self.deny(i, "❌ You need quarantine access to change quarantine settings. Ask the server owner.")
        st = self.state
        if self.mode == "quarantine_role":
            role = values[0]
            if role.is_default() or role.managed:
                return await self.deny(i, "❌ @everyone/managed roles cannot be used for quarantine.")
            await self.cog.store.set_quarantine_role(st, None if st.quarantine_role_id == role.id else role.id)
        else:
            for v in values:
                await self.cog.store.toggle_id(st, self.mode, v.id)
        await self.redraw(i)

    async def on_admins(self, i):
        await self.cog.store.set_exempt_admins(self.state, not self.state.exempt_admins)
        await self.redraw(i)

    async def on_escalation(self, i):
        await i.response.send_modal(EscalationModal(self))

    async def on_back(self, i):
        await self.go(i, self.dashboard())


# ---------------------------------------------------------------------------
# Log channels
# ---------------------------------------------------------------------------
class LogChannelsView(BaseView):
    def __init__(self, *args, category: str = "automod") -> None:
        super().__init__(*args)
        self.category = category

    def build(self) -> None:
        st = self.state
        lines = ["## 📜 Log Channels"]
        for k, label in LOG_CATEGORIES.items():
            ch, en = st.log_channels[k]
            lines.append(f"{'🟢' if en else '🔴'} **{label}** → {f'<#{ch}>' if ch else '*not set*'}")
        lines.append(f"\n-# Selected: **{LOG_CATEGORIES[self.category]}**. "
                     "Disabling monitoring categories (member, voice, message, role, channel, server) also stops tracking those events.")
        c = discord.ui.Container(accent_colour=BLUE)
        c.add_item(discord.ui.TextDisplay("\n".join(lines)))
        c.add_item(discord.ui.Separator())
        options = [discord.SelectOption(label=v, value=k, default=k == self.category) for k, v in LOG_CATEGORIES.items()]
        c.add_item(self.row(self.string_select("Choose a log category", options, self.on_category)))
        c.add_item(self.row(self.entity_select(
            discord.ui.ChannelSelect(placeholder="Set channel for the selected category",
                                     channel_types=[discord.ChannelType.text, discord.ChannelType.news]), self.on_channel)))
        enabled = st.log_channels[self.category][1]
        c.add_item(self.row(
            self.button("Disable" if enabled else "Enable", self.on_toggle, ST.danger if enabled else ST.success),
            self.button("Clear Channel", self.on_clear),
            self.button("Back", self.on_back)))
        self.add_item(c)

    async def on_category(self, i, values):
        self.category = values[0]
        await self.redraw(i)

    async def on_channel(self, i, values):
        channel = self.guild.get_channel(values[0].id)
        if channel is None:
            return await self.deny(i, "❌ Channel not found.")
        perms = channel.permissions_for(self.guild.me)
        if not (perms.view_channel and perms.send_messages):
            return await self.deny(i, f"❌ I cannot view/send in {channel.mention}.")
        await self.cog.store.set_log_channel(self.state, self.category, channel.id)
        await self.redraw(i)

    async def on_toggle(self, i):
        cur = self.state.log_channels[self.category][1]
        await self.cog.store.set_log_enabled(self.state, self.category, not cur)
        await self.redraw(i)

    async def on_clear(self, i):
        await self.cog.store.set_log_channel(self.state, self.category, None)
        await self.redraw(i)

    async def on_back(self, i):
        await self.go(i, self.dashboard())


# ---------------------------------------------------------------------------
# Violation history
# ---------------------------------------------------------------------------
class LogsView(BaseView):
    PER_PAGE = 6

    def __init__(self, *args, page: int = 0) -> None:
        super().__init__(*args)
        self.page = page

    async def load(self) -> None:
        await self.cog.db.flush()
        row = await self.cog.db.fetchone(
            "SELECT COUNT(*) AS n FROM moderation_logs WHERE guild_id=? AND category IN ('automod','security','moderation')",
            (self.guild.id,))
        self.total = row["n"] if row else 0
        self.pages = max(1, -(-self.total // self.PER_PAGE))
        self.page = min(self.page, self.pages - 1)
        self.rows = await self.cog.db.fetchall(
            "SELECT * FROM moderation_logs WHERE guild_id=? AND category IN ('automod','security','moderation') "
            "ORDER BY id DESC LIMIT ? OFFSET ?", (self.guild.id, self.PER_PAGE, self.page * self.PER_PAGE))

    def build(self) -> None:
        lines = [f"## 📋 Violation Logs\n-# {self.total} entries • page {self.page + 1}/{self.pages}"]
        if not self.rows:
            lines.append("No entries yet.")
        for r in self.rows:
            target = f"<@{r['target_id']}>" if r["target_id"] else "—"
            reason = (r["reason"] or "—")[:90]
            lines.append(f"<t:{r['ts']}:R> **{r['event']}** → {target} • `{r['action'] or 'log'}`\n-# {reason}")
        c = discord.ui.Container(accent_colour=ORANGE)
        c.add_item(discord.ui.TextDisplay("\n".join(lines)[:3800]))
        c.add_item(discord.ui.Separator())
        c.add_item(self.row(self.button("Previous", self.on_prev, disabled=self.page <= 0),
                            self.button("Next", self.on_next, disabled=self.page >= self.pages - 1),
                            self.button("Refresh", self.on_refresh),
                            self.button("Back", self.on_back)))
        self.add_item(c)

    async def on_prev(self, i):
        self.page -= 1
        await self.redraw(i)

    async def on_next(self, i):
        self.page += 1
        await self.redraw(i)

    async def on_refresh(self, i): await self.redraw(i)
    async def on_back(self, i): await self.go(i, self.dashboard())


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------
class StatsView(BaseView):
    async def load(self) -> None:
        await self.cog.stats.flush()
        self.today = await self.cog.stats.day(self.guild.id)
        self.week = await self.cog.stats.range(self.guild.id, 7)
        self.top = await self.cog.db.fetchall(
            "SELECT module, COUNT(*) AS n FROM violation_history WHERE guild_id=? AND ts>=? "
            "GROUP BY module ORDER BY n DESC LIMIT 5", (self.guild.id, int(time.time()) - 7 * 86400))
        self.acts = await self.cog.db.fetchall(
            "SELECT action, COUNT(*) AS n FROM moderation_logs WHERE guild_id=? AND ts>=? AND action IS NOT NULL "
            "AND category IN ('automod','security') GROUP BY action ORDER BY n DESC", (self.guild.id, start_of_today_ts()))

    def build(self) -> None:
        t, w = self.today, self.week
        top = "\n".join(f"• {MODULE_MAP[r['module']].name if r['module'] in MODULE_MAP else r['module']}: **{r['n']}**"
                        for r in self.top) or "• none"
        acts = ", ".join(f"{r['action']}: {r['n']}" for r in self.acts) or "none"
        c = discord.ui.Container(accent_colour=BLUE)
        c.add_item(discord.ui.TextDisplay(
            "## 📊 Statistics (UTC)\n"
            f"**Today** — violations **{t.get('violations', 0)}** • mod actions **{t.get('mod_actions', 0)}** • "
            f"security events **{t.get('security_events', 0)}**\n"
            f"**Last 7 days** — violations **{w.get('violations', 0)}** • mod actions **{w.get('mod_actions', 0)}** • "
            f"security events **{w.get('security_events', 0)}**\n"
            f"**Actions today:** {acts}\n\n**Top modules (7d)**\n{top}"))
        c.add_item(discord.ui.Separator())
        c.add_item(self.row(self.button("Refresh", self.on_refresh), self.button("Back", self.on_back)))
        self.add_item(c)

    async def on_refresh(self, i): await self.redraw(i)
    async def on_back(self, i): await self.go(i, self.dashboard())


# ---------------------------------------------------------------------------
# Monitoring
# ---------------------------------------------------------------------------
MONITOR_PAGES = {
    "overview": "Overview", "members": "Member Activity", "messages": "Message Activity",
    "voice": "Voice Activity", "security": "Security Activity", "moderation": "Moderation Statistics",
}


class MonitorView(BaseView):
    def __init__(self, *args, page: str = "overview", back: bool = False) -> None:
        super().__init__(*args)
        self.page, self.back = page, back

    async def load(self) -> None:
        await self.cog.stats.flush()
        self.t = await self.cog.stats.day(self.guild.id)
        self.w = await self.cog.stats.range(self.guild.id, 7)
        self.mod_rows = []
        if self.page == "moderation":
            self.mod_rows = await self.cog.db.fetchall(
                "SELECT action, COUNT(*) AS n FROM moderation_logs WHERE guild_id=? AND ts>=? AND action IS NOT NULL "
                "GROUP BY action ORDER BY n DESC", (self.guild.id, start_of_today_ts()))

    def build(self) -> None:
        g, t, w = self.guild, self.t, self.w
        st = self.state
        if self.page == "overview":
            members = g.members
            bots = sum(1 for m in members if m.bot)
            presences = self.cog.bot.intents.presences
            online = (str(sum(1 for m in members if m.status is not discord.Status.offline))
                      if presences else "n/a (Presence intent off)")
            body = (f"**Members:** {g.member_count} • **Bots:** {bots} • **Online:** {online}\n"
                    f"**Channels:** {len(g.channels)} • **Roles:** {len(g.roles)} • **Emojis:** {len(g.emojis)}\n"
                    f"**Boosts:** {g.premium_subscription_count} • **Boost level:** {g.premium_tier}\n"
                    f"**Joined today:** {t.get('members_joined', 0)} • **Left today:** {t.get('members_left', 0)}\n"
                    f"**AutoMod violations today:** {t.get('violations', 0)}\n"
                    f"**Moderation actions today:** {t.get('mod_actions', 0)}\n"
                    f"**Security events today:** {t.get('security_events', 0)}")
        elif self.page == "members":
            body = ("**Today** (7d in brackets)\n" + "\n".join(
                f"{label}: **{t.get(k, 0)}** ({w.get(k, 0)})" for k, label in (
                    ("members_joined", "Joins"), ("members_left", "Leaves"), ("members_banned", "Bans"),
                    ("members_unbanned", "Unbans"), ("member_updates", "Member updates"),
                    ("username_changes", "Username changes"), ("nickname_changes", "Nickname changes"),
                    ("avatar_changes", "Avatar changes"), ("roles_added", "Roles added"),
                    ("roles_removed", "Roles removed"), ("timeouts_added", "Timeouts added"),
                    ("timeouts_removed", "Timeouts removed"))))
        elif self.page == "messages":
            body = ("**Today** (7d in brackets)\n" + "\n".join(
                f"{label}: **{t.get(k, 0)}** ({w.get(k, 0)})" for k, label in (
                    ("messages", "Messages seen"), ("messages_edited", "Edits (cached)"),
                    ("messages_deleted", "Deletions"), ("violations_message", "Message violations"))))
        elif self.page == "voice":
            in_voice = [(c, len(c.members)) for c in g.voice_channels + g.stage_channels if c.members]
            in_voice.sort(key=lambda x: -x[1])
            live = "\n".join(f"• {c.mention}: {n}" for c, n in in_voice[:8]) or "• nobody in voice"
            body = ("**Today** (7d in brackets)\n" + "\n".join(
                f"{label}: **{t.get(k, 0)}** ({w.get(k, 0)})" for k, label in (
                    ("voice_joins", "Joins"), ("voice_leaves", "Leaves"), ("voice_moves", "Moves"),
                    ("voice_mutes", "Mute/unmute"), ("voice_deafens", "Deafen/undeafen"),
                    ("voice_channels_created", "Voice channels created"), ("voice_channels_deleted", "Voice channels deleted")))
                    + f"\n\n**Live now:** {sum(n for _, n in in_voice)} in {len(in_voice)} channel(s)\n{live}")
        elif self.page == "security":
            me = g.me.guild_permissions
            active = [m.name for m in MODULES_BY_CATEGORY["security"] if st.modules[m.key].enabled]
            body = (f"**Security events:** today **{t.get('security_events', 0)}** • 7d **{w.get('security_events', 0)}**\n"
                    f"**Role events today:** {t.get('role_events', 0)} • **Channel events today:** {t.get('channel_events', 0)} • "
                    f"**Server changes today:** {t.get('server_events', 0)}\n"
                    f"**Active security modules:** {len(active)}/{len(MODULES_BY_CATEGORY['security'])}\n"
                    f"**Audit log access:** {'✅' if me.view_audit_log else '❌ missing View Audit Log'}\n"
                    f"**Trusted users/roles:** {len(st.trusted_users)}/{len(st.trusted_roles)}")
        else:
            acts = "\n".join(f"• `{r['action']}`: **{r['n']}**" for r in self.mod_rows) or "• none today"
            body = (f"**Today:** violations **{t.get('violations', 0)}** • actions **{t.get('mod_actions', 0)}**\n"
                    f"**7 days:** violations **{w.get('violations', 0)}** • actions **{w.get('mod_actions', 0)}**\n"
                    f"**By action today**\n{acts}")
        c = discord.ui.Container(accent_colour=BLUE)
        c.add_item(discord.ui.TextDisplay(f"## 📡 {g.name} • {MONITOR_PAGES[self.page]}\n{body}\n-# UTC day • updated <t:{int(time.time())}:R>"))
        c.add_item(discord.ui.Separator())
        options = [discord.SelectOption(label=v, value=k, default=k == self.page) for k, v in MONITOR_PAGES.items()]
        c.add_item(self.row(self.string_select("Monitoring page", options, self.on_page)))
        buttons = [self.button("Refresh", self.on_refresh)]
        if self.back:
            buttons.append(self.button("Back", self.on_back))
        c.add_item(self.row(*buttons))
        self.add_item(c)

    async def on_page(self, i, values):
        self.page = values[0]
        await self.redraw(i)

    async def on_refresh(self, i): await self.redraw(i)
    async def on_back(self, i): await self.go(i, self.dashboard())


# ---------------------------------------------------------------------------
# Security console — shared modals
# ---------------------------------------------------------------------------
class ReasonModal(discord.ui.Modal):
    """Single free-text prompt used by the quarantine / incident actions."""

    def __init__(self, view: "BaseView", title: str, label: str, *, placeholder: str = "",
                 default: str = "", on_submit: Callable[[discord.Interaction, str], Awaitable[None]],
                 paragraph: bool = False) -> None:
        super().__init__(title=title[:45], timeout=300)
        self.parent = view
        self._on_submit = on_submit
        self.field = discord.ui.TextInput(
            label=label[:45], default=default[:400], placeholder=placeholder[:100],
            required=False, max_length=400,
            style=discord.TextStyle.paragraph if paragraph else discord.TextStyle.short)
        self.add_item(self.field)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        perms = getattr(interaction.user, "guild_permissions", None)
        if interaction.user.id != self.parent.owner_id or perms is None or not (
                perms.administrator or perms.manage_guild):
            return await interaction.response.send_message("❌ No permission.", ephemeral=True)
        await self._on_submit(interaction, self.field.value.strip())

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.exception("Security modal error", exc_info=error)
        if not interaction.response.is_done():
            await interaction.response.send_message("❌ That input could not be processed.", ephemeral=True)


class DurationModal(discord.ui.Modal):
    """Quarantine with a reason + optional duration (hours, 0 = never)."""

    def __init__(self, view: "BaseView", member: discord.Member) -> None:
        super().__init__(title=f"Quarantine {member.display_name}"[:45], timeout=300)
        self.parent, self.member = view, member
        self.reason = discord.ui.TextInput(label="Reason", placeholder="e.g. raid participation",
                                           max_length=200, required=True)
        default_hours = int(view.state.x("quarantine_expiration_hours") or 0)
        self.hours = discord.ui.TextInput(label="Duration in hours (0 = never)", default=str(default_hours),
                                          max_length=5, required=False)
        self.add_item(self.reason)
        self.add_item(self.hours)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        perms = getattr(interaction.user, "guild_permissions", None)
        if interaction.user.id != self.parent.owner_id or perms is None or not (
                perms.administrator or perms.manage_guild):
            return await interaction.response.send_message("❌ No permission.", ephemeral=True)
        try:
            hours = int(self.hours.value or 0)
        except ValueError:
            return await interaction.response.send_message("❌ Duration must be a whole number of hours.",
                                                           ephemeral=True)
        hours = max(0, min(hours, 8760)) or None
        ok, msg = await self.parent.cog.quarantine.apply(
            self.member, self.parent.state, reason=self.reason.value[:200] or "No reason provided",
            moderator=interaction.user, source="dashboard", expires_in_hours=hours)
        view = self.parent
        await view.load()
        if not ok:
            return await view.deny(interaction, f"❌ {msg}")
        await view.redraw(interaction)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.exception("Quarantine modal error", exc_info=error)
        if not interaction.response.is_done():
            await interaction.response.send_message("❌ Could not quarantine that member.", ephemeral=True)


# ---------------------------------------------------------------------------
# Security console — main view (15 pages)
# ---------------------------------------------------------------------------
class SecurityView(BaseView):
    """Components V2 security dashboard. One page per entry in SECURITY_PAGES."""

    def __init__(self, *args, page: str = "overview", **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.page = page if page in SECURITY_PAGES else "overview"
        # page-local state (kept across redraws)
        self.bot_index = 0
        self.incident_page = 0
        self.incident_filter: dict[str, str | None] = {"severity": None, "category": None, "status": None}
        self.incident_id: int | None = None
        self.q_page = 0
        self.q_user: int | None = None
        self.report_days = 7
        self.sim_result: dict[str, Any] | None = None
        self.sim_scenario = "raid"
        self.report_text: str | None = None
        self.q_confirm = False
        self.q_diag: list[str] | None = None
        self.incident_query: str | None = None
        self.det_cat = 0
        self.det_confirm: bool | None = None
        self.step_cursor = 0

    # ------------------------------------------------------------------ load
    async def load(self) -> None:
        self._loaded: dict[str, Any] = {}
        loader = getattr(self, f"load_{self.page}", None)
        if loader is not None:
            await loader()

    # --- per-page loaders (only the active page pays the cost) -----------
    async def load_overview(self) -> None:
        self.inc_counts = await self.cog.incidents.counts(self.guild.id)
        self.inc_open = await self.cog.incidents.open_count(self.guild.id)
        self.q_active = await self.cog.quarantine.active_count(self.guild.id)

    async def load_bots(self) -> None:
        await self._load_bots()

    async def load_antiraid(self) -> None:
        pass

    async def load_threat(self) -> None:
        pass

    async def load_risk(self) -> None:
        self.risk_board = await self.cog.risk.leaderboard(
            self.guild.id, limit=8, per_hour=self.state.xint("risk_decay_per_hour"))

    async def load_permissions(self) -> None:
        pass

    async def load_config(self) -> None:
        pass

    async def load_incidents(self) -> None:
        await self._load_incidents()
        if self.incident_id is not None:
            self.inc_detail = await self.cog.incidents.get(self.guild.id, self.incident_id)
            self.inc_events = (await self.cog.incidents.timeline(self.guild.id, self.incident_id, limit=20)
                               if self.inc_detail else [])

    async def load_reports(self) -> None:
        pass

    async def load_trusted(self) -> None:
        pass

    async def load_detectors(self) -> None:
        pass

    async def load_setup(self) -> None:
        self.status_obj = await self.cog.setup.load(self.guild.id)

    async def load_hierarchy(self) -> None:
        pass

    async def load_quarantine(self) -> None:
        await self._load_quarantine()
        self.q_manage = await self.cog.quarantine.can_manage(self.guild, discord.Object(id=self.owner_id))
        if not self.q_manage:
            self.q_user, self.q_diag, self.q_recent = None, None, []
        if self.q_user is not None:
            self.q_entry = await self.cog.quarantine.record_of(self.guild.id, self.q_user)
            self.q_history = await self.cog.quarantine.history_of(self.guild.id, self.q_user, limit=8)

    async def load_settings(self) -> None:
        pass

    async def _load_bots(self) -> None:
        st = self.state
        self.findings = botsecurity.scan_guild_bots(self.guild, st)
        bots = [m for m in self.guild.members if m.bot]
        self.bot_members = bots
        self.bot_index = max(0, min(self.bot_index, len(self.findings) - 1)) if self.findings else 0
        self.bot_added_by: dict[int, int] = {}
        if self.findings:
            target = self.findings[self.bot_index]
            member = self.guild.get_member(target.bot_id)
            self.bot_added_by[target.bot_id] = 0
            if member is not None:
                owner = await self.cog.bots.owner_of(self.guild, member)
                if owner:
                    self.bot_added_by[target.bot_id] = owner
            self.bot_behaviour = self.cog.bots.stat(self.guild.id, target.bot_id)

    async def _load_incidents(self) -> None:
        self.inc_counts = await self.cog.incidents.counts(self.guild.id)
        self.inc_open = await self.cog.incidents.open_count(self.guild.id)
        self.inc_rows, self.inc_total, self.inc_pages = await self.cog.incidents.search(
            self.guild.id, page=self.incident_page, per_page=5,
            severity=self.incident_filter["severity"], category=self.incident_filter["category"],
            status=self.incident_filter["status"], query=self.incident_query)
        self.incident_page = max(0, min(self.incident_page, self.inc_pages - 1))

    async def _load_quarantine(self) -> None:
        q = self.cog.quarantine
        self.q_role = q.find_role(self.guild, self.state)
        self.q_active = await q.active_count(self.guild.id)
        self.q_entries = await q.list_active(self.guild.id, limit=200)
        self.q_recent = await q.recent_actions(self.guild.id, limit=6)
        pages = max(1, -(-len(self.q_entries) // 5))
        self.q_page = max(0, min(self.q_page, pages - 1))
        self.q_pages = pages

    # ----------------------------------------------------------------- build
    def build(self) -> None:
        builder = getattr(self, f"build_{self.page}", None)
        if builder is None:
            self.build_overview()
            return
        builder()

    def _chrome(self, container: discord.ui.Container, *, back: bool = True,
                extra: list | None = None, select: bool = True,
                rows: list[list] | None = None) -> None:
        """Append the shared footer (page select + action row) to a page container."""
        container.add_item(discord.ui.Separator())
        for row in rows or []:
            if row:
                container.add_item(self.row(*row[:5]))
        if select:
            options = [discord.SelectOption(label=v, value=k, default=k == self.page,
                                            emoji=SECURITY_PAGE_ICONS.get(k))
                       for k, v in SECURITY_PAGES.items()]
            container.add_item(self.row(self.string_select("Security console page", options, self.on_page)))
        buttons = list(extra or [])
        buttons.append(self.button("Refresh", self.on_refresh))
        if back:
            buttons.append(self.button("Dashboard", self.on_back))
        container.add_item(self.row(*buttons))

    def _panel(self, title: str, body: str, colour: discord.Colour = PURPLE, *,
               back: bool = True, extra: list[discord.ui.Item] | None = None,
               select: bool = True, footer: str | None = None,
               rows: list[list] | None = None) -> None:
        """Standard page shell: text block, extra action row(s), page select, nav.

        ``extra`` fills the first action row; ``rows`` adds further rows above the
        page selector when more than five buttons are needed.
        """
        c = discord.ui.Container(accent_colour=colour)
        text = f"{title}\n{body}" + (f"\n{footer}" if footer else "")
        c.add_item(discord.ui.TextDisplay(text if len(text) <= 3900 else text[:3899] + "…"))
        self._chrome(c, back=back, extra=extra, select=select, rows=rows)
        self.add_item(c)

    # ------------------------------------------------------------- 1 overview
    def build_overview(self) -> None:
        g, st = self.guild, self.state
        counts = self.inc_counts
        bots = [m for m in g.members if m.bot]
        untrusted = [m for m in bots if not botsecurity.BotSecurity.is_trusted(st, g, m.id)]
        sec_modules = MODULES_BY_CATEGORY["security"]
        active = sum(1 for m in sec_modules if st.modules[m.key].enabled)
        me = g.me.guild_permissions
        role = self.cog.quarantine.find_role(g, st)
        health = 100
        if not me.view_audit_log:
            health -= 20
        if not me.manage_roles:
            health -= 15
        if not me.ban_members:
            health -= 10
        if role is None:
            health -= 10
        elif role >= g.me.top_role:
            health -= 10
        if untrusted:
            health -= min(20, len(untrusted) * 4)
        health -= min(25, (counts.get("critical", 0) + counts.get("high", 0)) * 5)
        health = max(0, min(100, health))
        verdict = "STRONG" if health >= 85 else "GOOD" if health >= 70 else "NEEDS WORK" if health >= 50 else "AT RISK"
        colour = GREEN if health >= 85 else BLUE if health >= 70 else ORANGE if health >= 50 else RED
        missing = []
        if not me.view_audit_log:
            missing.append("View Audit Log")
        if not me.manage_roles:
            missing.append("Manage Roles")
        if not me.ban_members:
            missing.append("Ban Members")
        if not me.manage_channels:
            missing.append("Manage Channels")
        body = (
            f"**Security posture:** {verdict} ({health}/100)\n"
            f"**Incidents:** {counts.get('total', 0)} total • 🔴 {counts.get('critical', 0)} critical • "
            f"🟠 {counts.get('high', 0)} high • **open:** {self.inc_open}\n"
            f"**Security modules:** {active}/{len(sec_modules)} enabled\n"
            f"**Bots:** {len(bots)} • **untrusted:** {len(untrusted)}\n"
            f"**Quarantined members:** {self.q_active if hasattr(self, 'q_active') else '—'}\n"
            f"**Bot role position:** {g.me.top_role.position}/{len(g.roles) - 1}"
            f"{' ✅' if g.me.top_role.position == max(r.position for r in g.roles) else ' ⚠️ not highest'}\n"
            f"**Missing permissions:** {', '.join(f'`{p}`' for p in missing) if missing else 'none ✅'}")
        self._panel(f"## 🛡️ Security Console — {g.name}", body, colour,
                    extra=[self.button("Run Full Scan", self.on_full_scan, ST.primary),
                           self.button("Export Report", self.on_export, ST.success)],
                    footer=f"-# {len(SECURITY_PAGES)} pages • updated <t:{int(time.time())}:R>")

    async def on_full_scan(self, i):
        """Read-only sweep: configuration + permissions + hierarchy + bot perms."""
        await self.deny(i, "⏳ Scanning configuration, permissions and bot risk…")
        st = self.state
        rep, people = await scanner.analyze_permissions(self.guild, st)
        cfg = await scanner.scan_configuration(self.guild, st, self.cog)
        await self.cog.save_scan(self.guild.id, rep)
        await self.cog.save_scan(self.guild.id, cfg)
        hier = hierarchy.inspect(self.guild, st.quarantine_role_id)
        risk = sum(1 for f in botsecurity.scan_guild_bots(self.guild, st)
                   if f.risk >= botsecurity.HIGH_RISK_THRESHOLD)
        parts = [
            f"**Configuration score:** {cfg.score}/100 ({len(cfg.findings)} findings)",
            f"**Permission score:** {rep.score}/100 • {len(people)} members with elevated perms",
            f"**Hierarchy:** {'✅ correct' if hier.ok else '⚠️ ' + hier.instruction}",
            f"**High-risk bots:** {risk}",
        ]
        await i.followup.send("🧪 **Scan complete** (nothing was changed)\n" + "\n".join(parts), ephemeral=True)

    async def on_export(self, i):
        await i.response.defer(ephemeral=True, thinking=True)
        st = self.state
        inc_rows, total, _ = await self.cog.incidents.search(self.guild.id, page=0, per_page=200)
        report = inc.render_report(self.guild, inc_rows, await self.cog.incidents.counts(self.guild.id),
                                   await self.cog.incidents.by_detector(self.guild.id, 0),
                                   await self.cog.incidents.top_actors(self.guild.id, 0),
                                   days=st.x("incident_retention_days") or 180)
        payload = discord.File(io.BytesIO(report.encode()), filename=f"security-report-{self.guild.id}.md")
        await i.followup.send(f"🧾 {total} incident(s) exported.", file=payload, ephemeral=True)

    # --------------------------------------------------------------- 2 bots
    def build_bots(self) -> None:
        st, g = self.state, self.guild
        findings = self.findings
        if not findings:
            self._panel("## 🤖 Bot Security", "*No bots in this server.*")
            return
        f = findings[self.bot_index]
        member = g.get_member(f.bot_id)
        trusted = botsecurity.BotSecurity.is_trusted(st, g, f.bot_id)
        verified = bool(member and member.public_flags.verified_bot)
        behaviour = getattr(self, "bot_behaviour", None)
        added_by = getattr(self, "bot_added_by", {}).get(f.bot_id)
        body = botsecurity.render_finding(f, trusted, added_by, verified, behaviour).split("\n", 1)[-1]
        high = sum(1 for x in findings if x.risk >= botsecurity.HIGH_RISK_THRESHOLD)
        body = (f"-# {len(findings)} bot(s) • {high} high-risk • viewing {self.bot_index + 1}/{len(findings)}\n"
                + body)
        if behaviour is not None and behaviour.messages:
            body += (f"\n**Rate:** {self.cog.bots.window_count(g.id, f.bot_id)} events in the last minute")
        colour = RED if f.risk >= 70 else ORANGE if f.risk >= 45 else GREEN
        options = [discord.SelectOption(label=f"{x.name[:60]}", value=str(i), default=i == self.bot_index,
                                        description=f"risk {x.risk}/100 • {x.severity}",
                                        emoji="⚠️" if x.risk >= botsecurity.HIGH_RISK_THRESHOLD else "🤖")
                   for i, x in enumerate(findings[:25])]
        buttons = [self.button("Trust / Untrust", self.on_toggle_trust,
                               ST.success if not trusted else ST.danger),
                   self.button("Audit Owner", self.on_bot_owner)]
        self._panel(f"## 🤖 Bot Security — {g.name}", body, colour, extra=buttons,
                    footer=f"-# Select a bot below • scanned <t:{int(time.time())}:R>")
        # dedicated select row (before chrome row ordering does not matter for V2)
        c = discord.ui.Container(accent_colour=colour)
        c.add_item(self.row(self.string_select("Inspect bot", options, self.on_bot_select)))
        self.add_item(c)

    async def on_bot_select(self, i, values):
        try:
            index = int(values[0])
        except (ValueError, IndexError):
            return await self.deny(i, "❌ Invalid selection.")
        if not 0 <= index < len(getattr(self, "findings", [])):
            return await self.deny(i, "ℹ️ That bot is no longer listed — press Refresh.")
        self.bot_index = index
        await self.redraw(i)

    async def on_toggle_trust(self, i):
        if not self.findings:
            return await self.deny(i, "ℹ️ There are no bots to trust in this server.")
        f = self.findings[self.bot_index]
        added = await self.cog.store.toggle_trusted_bot(self.state, f.bot_id, i.user.id)
        await self.redraw(i)
        await self.deny(i, f"✅ **{f.name}** is now {'trusted' if added else 'untrusted'}.")

    async def on_bot_owner(self, i):
        if not self.findings:
            return await self.deny(i, "ℹ️ There are no bots in this server.")
        f = self.findings[self.bot_index]
        member = self.guild.get_member(f.bot_id)
        if member is None:
            return await self.deny(i, "❌ That bot is no longer in the server.")
        owner_id = await self.cog.bots.owner_of(self.guild, member)
        hist = await self.cog.bots.owner_history(self.guild, f.bot_id, limit=5)
        lines = [f"**Bot:** {f.name} (`{f.bot_id}`)",
                 f"**Owner:** {f'<@{owner_id}>' if owner_id else 'unknown (no audit log entry)'}"]
        if hist:
            lines.append("**Owner history**")
            for h in hist:
                lines.append(f"-# • added <t:{int(h.created_at.timestamp())}:R> by <@{h.user_id}>")
        await self.deny(i, "\n".join(lines)[:1900])

    # ----------------------------------------------------------- 3 anti-raid
    def build_antiraid(self) -> None:
        st, g = self.state, self.guild
        sens = st.xint("adaptive_raid_sensitivity")
        adaptive = bool(st.x("adaptive_raid"))
        raid_on = st.on("anti_raid") if "anti_raid" in st.modules else False
        configured = int(st.settings("anti_raid").get("join_threshold", 10)) if raid_on else 10
        effective = self.cog.adaptive.threshold(g.id, configured, sens) if adaptive else configured
        window = int(st.settings("anti_raid").get("interval", 10))
        recent = self._recent_joins(60)
        account_age = int(st.settings("account_age").get("min_age_days", 3)) if st.on("account_age") else 0
        body = (
            f"**Anti-raid module:** {onoff(raid_on)}\n"
            f"**Configured threshold:** {configured} joins / {window}s\n"
            f"**Adaptive thresholds:** {onoff(adaptive)} • sensitivity **{sens}/100**\n"
            f"**Effective threshold now:** **{effective}** joins / {window}s\n"
            f"**Minimum account age:** {account_age} day(s)\n"
            f"**Joins in the last 60s:** {recent}\n"
            f"**Action:** `{st.settings('anti_raid').get('action', 'log') if raid_on else 'log'}`")
        if recent >= effective:
            body += "\n\n🚨 **Raid conditions detected** — the next join burst will trigger lockdown."
        elif recent:
            body += f"\n-# {effective - recent} more join(s) in 60s would reach the trigger point."
        buttons = [self.button("Raise Sensitivity", self.on_sens_up),
                   self.button("Lower Sensitivity", self.on_sens_down),
                   self.button("Adaptive On/Off", self.on_toggle_adaptive)]
        self._panel("## 🚨 Anti-Raid", body, RED if recent >= effective else BLUE, extra=buttons)

    def _recent_joins(self, seconds: int) -> int:
        """Joins observed inside the last ``seconds`` from the adaptive tracker."""
        cutoff = time.time() - seconds
        buckets = self.cog.adaptive.hour_buckets.get(self.guild.id) or ()
        total = 0
        for ts, count in buckets:
            if ts >= cutoff:
                total += count
            elif ts + 300 >= cutoff:
                # bucket spans the cutoff: approximate proportionally
                total += count
        return total

    async def _bump_sens(self, i, delta: int):
        cur = self.state.xint("adaptive_raid_sensitivity")
        new = max(0, min(100, cur + delta))
        if new == cur:
            return await self.deny(i, "ℹ️ Sensitivity is already at its limit.")
        await self.cog.store.set_extra(self.state, "adaptive_raid_sensitivity", new)
        await self.redraw(i)

    async def on_sens_up(self, i): await self._bump_sens(i, 10)
    async def on_sens_down(self, i): await self._bump_sens(i, -10)

    async def on_toggle_adaptive(self, i):
        await self.cog.store.set_extra(self.state, "adaptive_raid", not bool(self.state.x("adaptive_raid")))
        await self.redraw(i)

    # --------------------------------------------------- 4 threat intelligence
    def build_threat(self) -> None:
        st = self.state
        det = self.cog.msg_det
        blocked = len(st.blocked_words)
        link_wl = len(st.settings("anti_link").get("whitelist", [])) if "anti_link" in st.modules else 0
        inv_wl = len(st.settings("anti_invite").get("whitelist", [])) if "anti_invite" in st.modules else 0
        trackers = {
            "Spam": len(det.spam.data),
            "Duplicate": len(det.duplicate.data),
            "Attachment": len(det.attach.data),
            "Webhook": len(det.webhook.data),
        }
        scam_on = st.on("anti_scam") if "anti_scam" in st.modules else False
        phish_on = st.on("anti_phishing") if "anti_phishing" in st.modules else False
        spoof_on = st.on("anti_webhook_spoof") if "anti_webhook_spoof" in st.modules else False
        body = (
            f"**Scam pattern detection:** {onoff(scam_on)}\n"
            f"**Phishing / lookalike domains:** {onoff(phish_on)}\n"
            f"**Webhook impersonation:** {onoff(spoof_on)}\n"
            f"**Blocked words:** {blocked}\n"
            f"**Link allow-list:** {link_wl} domain(s) • **Invite allow-list:** {inv_wl} code(s)\n"
            f"**Active detection windows:** " + " • ".join(f"{k} **{v}**" for k, v in trackers.items()) + "\n"
            f"**Cross-event correlation:** {onoff(bool(st.x('cross_correlation')))}")
        body += ("\n\n-# Threat intelligence runs entirely on deterministic pattern matching: "
                 "no message content leaves the bot process and nothing is sent to third parties.")
        extra = [self.button("Blocked Words", self.on_words, ST.primary),
                 self.button("Allow-lists", self.on_allowlists),
                 self.button("Simulate Attack", self.on_simulate, ST.danger)]
        self._panel("## 🕵️ Threat Intelligence", body, PURPLE, extra=extra)

    async def on_words(self, i):
        await self.go(i, WordsView(*self._clone_args()))

    async def on_allowlists(self, i):
        await self.go(i, AllowlistView(*self._clone_args()))

    async def on_simulate(self, i):
        await self.go(i, SimulationView(*self._clone_args(), scenario=self.sim_scenario))

    # ------------------------------------------------------------- 5 risk
    def build_risk(self) -> None:
        st = self.state
        board = getattr(self, "risk_board", [])
        enabled = bool(st.x("risk_enabled"))
        threshold = int(st.x("risk_alert_threshold") or 60)
        decay = st.xint("risk_decay_per_hour")
        weights = st.x("risk_weights") or {}
        rows = "\n".join(
            f"{'🔴' if s >= threshold else '🟠' if s >= threshold * 0.6 else '🟡'} <@{uid}> — **{s}**"
            for uid, s in board[:8]) or "*No member currently holds a risk score.*"
        body = (
            f"**Risk engine:** {onoff(enabled)}\n"
            f"**Alert threshold:** {threshold} • **Decay:** {decay}/hour\n"
            f"**Weights:** " + " • ".join(f"{k} **{v}**" for k, v in weights.items()) + "\n\n"
            f"**Highest scores (live)**\n{rows}")
        self._panel("## 📊 Risk Analysis", body, ORANGE,
                    extra=[self.button("Look Up Member", self.on_risk_lookup, ST.primary),
                           self.button("Edit Weights", self.on_risk_weights)])

    async def on_risk_lookup(self, i):
        await i.response.send_modal(RiskLookupModal(self))

    async def on_risk_weights(self, i):
        await self.go(i, RiskWeightsView(*self._clone_args()))

    # -------------------------------------------------- 6 permission scanner
    def build_permissions(self) -> None:
        rep = getattr(self, "perm_report", None)
        people = getattr(self, "perm_people", [])
        if rep is None:
            body = "*Not scanned yet. Press **Scan** — this is read-only.*"
        else:
            body = scanner.render_scan(rep, "Permission Risk Analyzer").split("\n", 1)[-1]
            body += "\n\n**Members holding elevated permissions**\n" + scanner.render_member_risks(people, 6)
        self._panel("## 🔑 Permission Scanner", body, BLUE,
                    extra=[self.button("Scan", self.on_perm_scan, ST.primary)])

    async def on_perm_scan(self, i):
        await i.response.defer()
        self.perm_report, self.perm_people = await scanner.analyze_permissions(self.guild, self.state)
        await self.cog.save_scan(self.guild.id, self.perm_report)
        await self.redraw(i)

    # ---------------------------------------------------- 7 config scanner
    def build_config(self) -> None:
        rep = getattr(self, "cfg_report", None)
        if rep is None:
            body = ("*Not scanned yet. Press **Scan** to audit channels, roles, webhooks, invites and "
                    "integration settings. Nothing is modified.*")
        else:
            body = scanner.render_scan(rep, "Security Configuration Scanner").split("\n", 1)[-1]
        self._panel("## 🧩 Security Configuration Scanner", body, BLUE,
                    extra=[self.button("Scan", self.on_cfg_scan, ST.primary)])

    async def on_cfg_scan(self, i):
        await i.response.defer()
        self.cfg_report = await scanner.scan_configuration(self.guild, self.state, self.cog)
        await self.cog.save_scan(self.guild.id, self.cfg_report)
        await self.redraw(i)

    # ------------------------------------------------------- 8 incidents
    def build_incidents(self) -> None:
        if self.incident_id is not None:
            return self.build_incident_detail()
        counts = self.inc_counts
        filt = self.incident_filter
        active = ", ".join(f"{k}={v}" for k, v in filt.items() if v) or "none"
        rows = "\n".join(
            f"{x.emoji} `#{x.id}` **{x.title[:70]}** — {x.severity} • {x.status} • <t:{x.ts}:R>"
            for x in self.inc_rows) or "*No incidents match these filters.*"
        if self.incident_query:
            active += f", search={self.incident_query[:40]}"
        body = (f"**Total:** {counts.get('total', 0)} • 🔴 {counts.get('critical', 0)} • "
                f"🟠 {counts.get('high', 0)} • 🟡 {counts.get('medium', 0)} • 🟢 {counts.get('low', 0)}\n"
                f"**Open:** {self.inc_open} • **Filters:** {active}\n"
                f"**Page:** {self.incident_page + 1}/{self.inc_pages} ({self.inc_total} records)\n\n{rows}")
        sev_opts = [discord.SelectOption(label="All severities", value="all", default=filt["severity"] is None)]
        sev_opts += [discord.SelectOption(label=s.title(), value=s, default=filt["severity"] == s) for s in SEVERITIES]
        cat_opts = [discord.SelectOption(label="All categories", value="all", default=filt["category"] is None)]
        cat_opts += [discord.SelectOption(label=v, value=k, default=filt["category"] == k)
                     for k, v in inc.CATEGORY_LABELS.items()]
        stat_opts = [discord.SelectOption(label="Any status", value="all", default=filt["status"] is None)]
        stat_opts += [discord.SelectOption(label=s.title(), value=s, default=filt["status"] == s)
                      for s in inc.STATUSES]
        self._panel("## 🗂️ Incident History", body, PURPLE,
                    rows=[[self.button("◀ Prev", self.on_inc_prev, disabled=self.incident_page <= 0),
                           self.button("Next ▶", self.on_inc_next, disabled=self.incident_page >= self.inc_pages - 1),
                           self.button("Search", self.on_inc_search, ST.primary),
                           self.button("Clear Search", self.on_inc_clear, disabled=not self.incident_query)]])
        c = discord.ui.Container(accent_colour=PURPLE)
        if self.inc_rows:
            picks = [discord.SelectOption(label=f"#{x.id} {x.title}"[:100], value=str(x.id)) for x in self.inc_rows]
            c.add_item(self.row(self.string_select("Open an incident", picks, self.on_inc_open)))
        c.add_item(self.row(self.string_select("Severity", sev_opts, self.on_inc_sev)))
        c.add_item(self.row(self.string_select("Category", cat_opts, self.on_inc_cat)))
        c.add_item(self.row(self.string_select("Status", stat_opts, self.on_inc_status)))
        self.add_item(c)

    def build_incident_detail(self) -> None:
        record = getattr(self, "inc_detail", None)
        events = getattr(self, "inc_events", [])
        if record is None:
            self.incident_id = None
            return self.build_incidents()
        body = inc.render_incident(record).split("\n", 1)[-1]
        if events:
            body += "\n\n**Timeline**\n" + inc.render_timeline(events).split("\n", 1)[-1]
        status = record.status
        actions = [self.button("Acknowledge", self.on_inc_ack, ST.primary, disabled=status != "open"),
                   self.button("Resolve", self.on_inc_resolve, ST.success, disabled=status == "resolved"),
                   self.button("Reopen", self.on_inc_reopen, ST.secondary, disabled=status == "open")]
        colour = {"critical": RED, "high": ORANGE, "medium": ORANGE}.get(record.severity, BLUE)
        self._panel(f"## 🗂️ Incident #{record.id}", body, colour, extra=actions,
                    rows=[[self.button("Back to list", self.on_inc_back)]], select=False)

    async def _inc_filter(self, i, key: str, values: list[str]):
        self.incident_filter[key] = None if values[0] == "all" else values[0]
        self.incident_page = 0
        await self.redraw(i)

    async def on_inc_sev(self, i, values): await self._inc_filter(i, "severity", values)
    async def on_inc_cat(self, i, values): await self._inc_filter(i, "category", values)
    async def on_inc_status(self, i, values): await self._inc_filter(i, "status", values)

    async def on_inc_prev(self, i):
        self.incident_page = max(0, self.incident_page - 1)
        await self.redraw(i)

    async def on_inc_next(self, i):
        self.incident_page += 1
        await self.redraw(i)

    async def on_inc_open(self, i, values):
        self.incident_id = int(values[0])
        await self.redraw(i)

    async def on_inc_back(self, i):
        self.incident_id = None
        await self.redraw(i)

    async def _set_status(self, i, status: str):
        if self.incident_id is None:
            return await self.deny(i, "ℹ️ No incident selected.")
        await self.cog.incidents.set_status(self.guild.id, self.incident_id, status, actor_id=i.user.id)
        await self.redraw(i)

    async def on_inc_ack(self, i): await self._set_status(i, "acknowledged")
    async def on_inc_resolve(self, i): await self._set_status(i, "resolved")
    async def on_inc_reopen(self, i): await self._set_status(i, "open")

    async def on_inc_search(self, i):
        async def apply(inter: discord.Interaction, value: str) -> None:
            self.incident_query, self.incident_page = value or None, 0
            await self.redraw(inter)
        await i.response.send_modal(ReasonModal(
            self, "Search incidents", "Title, detector, actor ID or detail", on_submit=apply))

    async def on_inc_clear(self, i):
        self.incident_query, self.incident_page = None, 0
        await self.redraw(i)

    # --------------------------------------------------------- 9 reports
    def build_reports(self) -> None:
        report = getattr(self, "report_text", None)
        body = report or "*Press **Generate** to build a report from stored incidents.*"
        days_opts = [discord.SelectOption(label=f"Last {d} day(s)", value=str(d), default=d == self.report_days)
                     for d in (1, 7, 30, 90, 180)]
        self._panel("## 🧾 Security Reports", body, BLUE,
                    extra=[self.button("Generate", self.on_report_gen, ST.primary),
                           self.button("Download", self.on_report_download)])
        c = discord.ui.Container(accent_colour=BLUE)
        c.add_item(self.row(self.string_select("Report window", days_opts, self.on_report_days)))
        self.add_item(c)

    async def on_report_days(self, i, values):
        self.report_days = int(values[0])
        await self.redraw(i)

    async def _report(self) -> str:
        since = int(time.time()) - self.report_days * 86400
        rows, total, _ = await self.cog.incidents.search(self.guild.id, page=0, per_page=200)
        rows = [r for r in rows if r.ts >= since]
        return inc.render_report(
            self.guild, rows, await self.cog.incidents.counts(self.guild.id, since),
            await self.cog.incidents.by_detector(self.guild.id, since),
            await self.cog.incidents.top_actors(self.guild.id, since), days=self.report_days)

    async def on_report_gen(self, i):
        self.report_text = await self._report()
        await self.redraw(i)

    async def on_report_download(self, i):
        await i.response.defer(ephemeral=True, thinking=True)
        text = self.report_text or await self._report()
        payload = discord.File(io.BytesIO(text.encode()), filename=f"report-{self.guild.id}-{self.report_days}d.md")
        await i.followup.send("🧾 Report attached.", file=payload, ephemeral=True)

    # --------------------------------------------------------- 10 trusted
    def build_trusted(self) -> None:
        st = self.state
        bots = sorted(st.trusted_bots)
        body = (f"**Trusted users ({len(st.trusted_users)}):** {mentions(st.trusted_users, '@')}\n"
                f"**Trusted roles ({len(st.trusted_roles)}):** {mentions(st.trusted_roles, '@&')}\n"
                f"**Trusted bots ({len(bots)}):** "
                f"{', '.join(f'<@{b}>' for b in bots[:8]) if bots else 'none'}"
                f"{f' (+{len(bots) - 8})' if len(bots) > 8 else ''}\n"
                f"**Exempt channels:** {len(st.exempt_channels)} • **Exempt roles:** {len(st.exempt_roles)} • "
                f"**Exempt members:** {len(st.exempt_members)}\n"
                f"**Admins exempt from AutoMod:** {'yes' if st.exempt_admins else 'no'}\n\n"
                "-# Trusted users, roles and bots bypass every detector. Exempt entries only bypass "
                "message checks in the listed places.")
        buttons = [self.button("Add Trusted User", self.on_trust_user, ST.success),
                   self.button("Add Trusted Role", self.on_trust_role, ST.success),
                   self.button("Manage Exemptions", self.on_exemptions)]
        self._panel("## ✅ Trusted Users & Bots", body, GREEN, extra=buttons)

    async def on_trust_user(self, i):
        await i.response.send_modal(TrustModal(self, "user"))

    async def on_trust_role(self, i):
        await i.response.send_modal(TrustModal(self, "role"))

    async def on_exemptions(self, i):
        await self.go(i, ExemptionsView(*self._clone_args()))

    # ------------------------------------------------------- 11 detectors
    def build_detectors(self) -> None:
        st = self.state
        cats = list(CATEGORIES)
        cat = cats[self.det_cat % len(cats)]
        mods = MODULES_BY_CATEGORY[cat]
        on = sum(1 for m in mods if st.modules[m.key].enabled)
        lines = [f"**{CATEGORIES[cat]}** — {on}/{len(mods)} enabled • page {self.det_cat % len(cats) + 1}/{len(cats)}"]
        for md in mods:
            state = st.modules[md.key]
            lines.append(f"-# {'🟢' if state.enabled else '🔴'} `{md.key}` — {md.name} • "
                         f"`{state.settings.get('action', md.default_action)}` • {MODULE_SEVERITY.get(md.key, 'medium')}")
        if self.det_confirm is not None:
            word = "Enable" if self.det_confirm else "Disable"
            lines.append(f"\n⚠️ **{word} all {len(MODULES)} detectors?**")
            row = [self.button(f"Confirm {word} All", self.on_det_confirm, ST.danger),
                   self.button("Cancel", self.on_det_cancel)]
        else:
            row = [self.button("◀ Category", self.on_det_prev), self.button("Category ▶", self.on_det_next),
                   self.button("Enable All", self.on_det_all_on, ST.success),
                   self.button("Disable All", self.on_det_all_off, ST.danger)]
        self._panel("## 🎛️ Detector Configuration", "\n".join(lines), PURPLE,
                    extra=[self.button("Toggle By Name", self.on_det_toggle, ST.primary)], rows=[row])
        options = [discord.SelectOption(label=m.name[:100], value=m.key) for m in mods[:25]]
        c = discord.ui.Container(accent_colour=PURPLE)
        c.add_item(self.row(self.string_select("Configure a detector", options, self.on_det_open)))
        self.add_item(c)

    async def on_det_prev(self, i):
        self.det_cat -= 1
        await self.redraw(i)

    async def on_det_next(self, i):
        self.det_cat += 1
        await self.redraw(i)

    async def on_det_all_on(self, i):
        self.det_confirm = True
        await self.redraw(i)

    async def on_det_all_off(self, i):
        self.det_confirm = False
        await self.redraw(i)

    async def on_det_cancel(self, i):
        self.det_confirm = None
        await self.redraw(i)

    async def on_det_confirm(self, i):
        value, self.det_confirm = self.det_confirm, None
        if value is not None:
            await self.cog.store.set_all(self.state, value)
        await self.redraw(i)

    async def on_det_toggle(self, i):
        await i.response.send_modal(DetectorToggleModal(self))

    async def on_det_open(self, i, values):
        page = next((n for n, (_, mods) in enumerate(PAGES) if any(m.key == values[0] for m in mods)), 0)
        await self.go(i, ModuleView(*self._clone_args(), key=values[0], page=page))

    # ----------------------------------------------------------- 12 setup
    def build_setup(self) -> None:
        status = self.status_obj
        body = setup_wizard.render(status).split("\n", 1)[-1]
        res = status.resources or {}
        if res:
            extras = []
            for key, label in (("log_channel_id", "Log channel"), ("quarantine_role_id", "Quarantine role"),
                               ("jail_channel_id", "Quarantine channel"), ("category_id", "Category")):
                if res.get(key):
                    extras.append(f"{label}: `{res[key]}`")
            if extras:
                body += "\n\n**Created resources**\n-# " + " • ".join(extras)
        cur = self.step_cursor
        busy = self.cog.setup.busy(self.guild.id)
        body += (f"\n\n**Selected step:** {cur + 1}/{setup_wizard.TOTAL_STEPS} "
                 f"{setup_wizard.STEP_LABELS[cur]} ({status.step_state(cur)})")
        cancel = discord.ui.Button(label="Cancel", style=ST.danger)
        cancel.callback = self.on_setup_cancel  # not wrapped: must work while a run is in progress
        rows = [
            [self.button("Start", self.on_setup_run, ST.success),
             self.button("◀ Previous", self.on_step_prev, disabled=cur <= 0),
             self.button("Next ▶", self.on_step_next, disabled=cur >= setup_wizard.TOTAL_STEPS - 1),
             self.button("Retry Step", self.on_step_retry, ST.primary, disabled=busy),
             self.button("Skip Optional Step", self.on_step_skip,
                         disabled=busy or cur not in setup_wizard.OPTIONAL_STEPS)],
            [self.button("Validate Only", self.on_setup_validate)],
        ]
        self._panel("## 🧙 Automatic Setup", body, GREEN if status.done else ORANGE, rows=rows,
                    extra=[self.button("Resume", self.on_setup_resume),
                           self.button("Repair", self.on_setup_repair, ST.primary), cancel])

    async def _setup_call(self, i, call) -> None:
        if self.cog.setup.busy(self.guild.id):
            return await self.deny(i, "⏳ A setup session is already running for this server.")
        await i.response.defer()
        await call(self.guild)
        await self.redraw(i)

    async def on_setup_run(self, i): await self._setup_call(i, self.cog.setup.run)
    async def on_setup_repair(self, i): await self._setup_call(i, self.cog.setup.repair)
    async def on_setup_resume(self, i): await self._setup_call(i, self.cog.setup.resume)

    async def on_setup_cancel(self, i):
        await self.cog.setup.cancel(self.guild)
        await self.deny(i, "🛑 Setup will stop after the current step. Completed steps are kept.")

    async def on_step_prev(self, i):
        self.step_cursor = max(0, self.step_cursor - 1)
        await self.redraw(i)

    async def on_step_next(self, i):
        self.step_cursor = min(setup_wizard.TOTAL_STEPS - 1, self.step_cursor + 1)
        await self.redraw(i)

    async def on_step_retry(self, i):
        async def call(guild):
            await self.cog.setup.run_step(guild, self.step_cursor)
        await self._setup_call(i, call)

    async def on_step_skip(self, i):
        result = await self.cog.setup.skip_optional(self.guild, self.step_cursor)
        if not result.ok:
            return await self.deny(i, f"❌ {result.detail}")
        await self.redraw(i)

    async def on_setup_validate(self, i):
        await i.response.defer(ephemeral=True, thinking=True)
        result = await self.cog.setup.run_step(self.guild, setup_wizard.TOTAL_STEPS - 1)
        await i.followup.send(("✅ " if result.ok else "❌ ") + result.detail[:1900], ephemeral=True)

    # -------------------------------------------------------- 13 hierarchy
    def build_hierarchy(self) -> None:
        rep = hierarchy.inspect(self.guild, self.state.quarantine_role_id)
        body = hierarchy.render(rep).split("\n", 1)[-1]
        extra = [self.button("Re-check", self.on_refresh, ST.primary)]
        if rep.quarantine is None:
            extra.append(self.button("Create Quarantine Role", self.on_create_qrole, ST.success))
        self._panel("## 🪜 Bot Role Hierarchy", body, GREEN if rep.ok else ORANGE, extra=extra)

    async def on_create_qrole(self, i):
        if True and not await self.cog.jail.can_manage(self.guild, i.user):
            return await self.deny(i, "❌ You need quarantine access to change quarantine settings. Ask the server owner.")
        role = await self.cog.quarantine.ensure(self.guild, self.state)
        if role is None:
            return await self.deny(i, "❌ Could not create the quarantine role — check **Manage Roles**.")
        await self.cog.store.set_quarantine_role(self.state, role.id)
        await self.redraw(i)
        await self.deny(i, f"✅ Quarantine role {role.mention} is ready.")

    # -------------------------------------------------------- 14 quarantine
    def build_quarantine(self) -> None:
        if self.q_user is not None:
            return self.build_quarantine_member()
        body = quarantine.render_overview(self.guild, self.q_role, self.q_active,
                                          self.q_recent, bool(self.state.x("quarantine_recovery"))).split("\n", 1)[-1]
        if self.q_diag:
            body += "\n\n**Role diagnostics**\n" + "\n".join(self.q_diag)
        entries = self.q_entries[self.q_page * 5:(self.q_page + 1) * 5]
        body += "\n\n" + quarantine.render_list(entries, self.q_page, self.q_pages, len(self.q_entries)).split("\n", 1)[-1]
        nav = [self.button("◀ Prev", self.on_q_prev, disabled=self.q_page <= 0),
               self.button("Next ▶", self.on_q_next, disabled=self.q_page >= self.q_pages - 1),
               self.button("List", self.on_q_list),
               self.button("Role Diagnostics", self.on_q_diag, ST.primary)]
        actions = [self.button("Quarantine Member", self.on_q_add, ST.danger)]
        if not self.state.x("quarantine_enabled"):
            actions.append(self.button("Enable Quarantine", self.on_q_enable, ST.success))
        if not self.q_manage:  # view the list only
            return self._panel("## 🔒 Quarantine Management", body, RED if self.q_active else GREY,
                               extra=nav[:2])
        self._panel("## 🔒 Quarantine Management", body, RED if self.q_active else GREY,
                    extra=actions, rows=[nav])
        c = discord.ui.Container(accent_colour=GREY)
        c.add_item(self.row(self.entity_select(
            discord.ui.UserSelect(placeholder="Select a member to quarantine, release or inspect"), self.on_q_select)))
        self.add_item(c)

    def build_quarantine_member(self) -> None:
        entry = getattr(self, "q_entry", None)
        history = getattr(self, "q_history", [])
        member = self.guild.get_member(self.q_user or 0)
        if entry is None:
            body = f"**<@{self.q_user}>** is not currently quarantined."
            extra = [self.button("Back", self.on_q_back), self.button("History", self.on_q_history)]
            if member is not None:
                extra.insert(0, self.button("Quarantine", self.on_q_apply, ST.danger))
            return self._panel("## 🔒 Quarantine", body, GREY, extra=extra, select=False)
        body = quarantine.render_entry(self.guild, entry, history).split("\n", 1)[-1]
        if self.q_confirm:
            body += "\n\n⚠️ **Release this member from quarantine?**"
            extra = [self.button("Confirm Release", self.on_q_release_confirm, ST.danger),
                     self.button("Cancel", self.on_q_release_cancel)]
        else:
            extra = [self.button("Remove Quarantine", self.on_q_release, ST.success),
                     self.button("History", self.on_q_history),
                     self.button("Back", self.on_q_back)]
        self._panel("## 🔒 Quarantined Member", body, RED, extra=extra, select=False)

    async def on_q_select(self, i, values):
        if not await self.cog.jail.can_manage(self.guild, i.user):
            return await self.deny(i, "❌ You need quarantine access to inspect or manage a member. Ask the server owner.")
        self.q_user, self.q_confirm = values[0].id, False
        await self.redraw(i)

    async def on_q_list(self, i):
        self.q_page, self.q_diag = 0, None
        await self.redraw(i)

    async def on_q_diag(self, i):
        if not await self.cog.jail.can_manage(self.guild, i.user):
            return await self.deny(i, "❌ You need quarantine access to run role diagnostics. Ask the server owner.")
        self.q_diag = await self.cog.quarantine.diagnostics(self.guild, self.state)
        await self.redraw(i)

    async def on_q_release(self, i):
        if True and not await self.cog.jail.can_manage(self.guild, i.user):
            return await self.deny(i, "❌ You need quarantine access to release a quarantine. Ask the server owner.")
        self.q_confirm = True
        await self.redraw(i)

    async def on_q_release_cancel(self, i):
        self.q_confirm = False
        await self.redraw(i)

    async def on_q_prev(self, i):
        self.q_page = max(0, self.q_page - 1)
        await self.redraw(i)

    async def on_q_next(self, i):
        self.q_page += 1
        await self.redraw(i)

    async def on_q_add(self, i):
        if not await self.cog.jail.can_manage(self.guild, i.user):
            return await self.deny(i, "❌ You need quarantine access to quarantine members. Ask the server owner.")
        await i.response.send_modal(QuarantinePickModal(self))

    async def on_q_apply(self, i):
        if not await self.cog.jail.can_manage(self.guild, i.user):
            return await self.deny(i, "❌ You need quarantine access to quarantine members. Ask the server owner.")
        member = self.guild.get_member(self.q_user or 0)
        if member is None:
            return await self.deny(i, "❌ That member is no longer in the server.")
        await i.response.send_modal(DurationModal(self, member))

    async def on_q_release_confirm(self, i):
        user_id, self.q_confirm = self.q_user, False
        await i.response.send_modal(ReasonModal(
            self, "Release from quarantine", "Reason", placeholder="e.g. false positive",
            on_submit=lambda inter, reason: self._release(inter, user_id, reason)))

    async def _release(self, i, user_id: int | None, reason: str):
        member = self.guild.get_member(user_id or 0)
        target = member or discord.Object(id=user_id or 0)
        ok, msg = await self.cog.quarantine.remove(
            target, self.state, guild=self.guild, reason=reason or "Released from dashboard",
            moderator=i.user, source="dashboard")
        await self.load()
        if not ok:
            return await self.deny(i, f"❌ {msg}")
        await self.redraw(i)

    async def on_q_history(self, i):
        if not await self.cog.jail.can_manage(self.guild, i.user):
            return await self.deny(i, "❌ You need quarantine access to view quarantine records. Ask the server owner.")
        rows = await self.cog.quarantine.history_of(self.guild.id, self.q_user or 0, limit=15)
        lines = [f"**History for <@{self.q_user}>**"]
        lines += [f"-# <t:{r['ts']}:R> **{r['event']}**"
                  + (f" by <@{r['actor_id']}>" if r["actor_id"] else "")
                  + (f" — {r['detail'][:90]}" if r["detail"] else "") for r in rows] or ["*No history.*"]
        await self.deny(i, "\n".join(lines)[:1900])

    async def on_q_back(self, i):
        self.q_user, self.q_confirm = None, False
        await self.redraw(i)

    async def on_q_enable(self, i):
        if not await self.cog.jail.can_manage(self.guild, i.user):
            return await self.deny(i, "❌ You need quarantine access to change quarantine settings. Ask the server owner.")
        await self.cog.store.set_extra(self.state, "quarantine_enabled", True)
        await self.redraw(i)

    # ---------------------------------------------------------- 15 settings
    def build_settings(self) -> None:
        st = self.state
        rows = [
            ("Quarantine enabled", st.x("quarantine_enabled")),
            ("Restore roles on release", st.x("quarantine_restore_roles")),
            ("Automatic recovery", st.x("quarantine_recovery")),
            ("Risk engine", st.x("risk_enabled")),
            ("Adaptive anti-raid", st.x("adaptive_raid")),
            ("Cross-event correlation", st.x("cross_correlation")),
            ("Bot monitor", st.x("bot_monitor_enabled")),
            ("Automatic setup", st.x("setup_auto")),
            ("Setup verification", st.x("setup_verification")),
        ]
        body = "\n".join(f"{'🟢' if v else '🔴'} **{label}**" for label, v in rows)
        body += (f"\n\n**Quarantine expiry:** {st.x('quarantine_expiration_hours') or 'never'} hour(s)\n"
                 f"**Risk alert threshold:** {st.x('risk_alert_threshold')}\n"
                 f"**Risk decay:** {st.x('risk_decay_per_hour')}/hour\n"
                 f"**Raid sensitivity:** {st.x('adaptive_raid_sensitivity')}/100\n"
                 f"**Incident retention:** {st.x('incident_retention_days')} day(s)")
        options = [discord.SelectOption(label=label, value=key, description="currently " + ("on" if st.x(key) else "off"))
                   for key, label in (
                       ("quarantine_enabled", "Quarantine enabled"),
                       ("quarantine_restore_roles", "Restore roles on release"),
                       ("quarantine_recovery", "Automatic recovery"),
                       ("risk_enabled", "Risk engine"),
                       ("adaptive_raid", "Adaptive anti-raid"),
                       ("cross_correlation", "Cross-event correlation"),
                       ("bot_monitor_enabled", "Bot monitor"),
                       ("setup_auto", "Automatic setup"),
                       ("setup_verification", "Setup verification"))]
        self._panel("## ⚙️ System Settings", body, GREY,
                    extra=[self.button("Numbers…", self.on_settings_numbers, ST.primary),
                           self.button("Data Retention", self.on_retention)])
        c = discord.ui.Container(accent_colour=GREY)
        c.add_item(self.row(self.string_select("Toggle a system setting", options, self.on_toggle_extra)))
        self.add_item(c)

    async def on_toggle_extra(self, i, values):
        if values[0].startswith("quarantine_") and not await self.cog.jail.can_manage(self.guild, i.user):
            return await self.deny(i, "❌ You need quarantine access to change quarantine settings. Ask the server owner.")
        key = values[0]
        await self.cog.store.set_extra(self.state, key, not bool(self.state.x(key)))
        await self.redraw(i)

    async def on_settings_numbers(self, i):
        await i.response.send_modal(SecurityNumbersModal(self))

    async def on_retention(self, i):
        await i.response.send_modal(ReasonModal(
            self, "Incident retention", "Keep incidents for N days",
            default=str(self.state.x("incident_retention_days") or 180),
            on_submit=lambda inter, value: self._set_retention(inter, value)))

    async def _set_retention(self, i, value: str):
        try:
            days = max(7, min(int(value), 3650))
        except ValueError:
            return await self.deny(i, "❌ Enter a whole number of days (7–3650).")
        await self.cog.store.set_extra(self.state, "incident_retention_days", days)
        await self.redraw(i)

    # ------------------------------------------------------- navigation
    async def on_page(self, i, values):
        self.page = values[0]
        self.incident_id = None
        self.q_user = None
        await self.redraw(i)

    async def on_refresh(self, i): await self.redraw(i)
    async def on_back(self, i): await self.go(i, self.dashboard())


# ---------------------------------------------------------------------------
# Security console — helper modals
# ---------------------------------------------------------------------------
def _parse_ids(raw: str) -> list[int]:
    """Extract snowflakes from a mention/id list."""
    out: list[int] = []
    for part in raw.replace("<", " ").replace(">", " ").replace("@", " ").replace("&", " ") \
            .replace("#", " ").replace(",", " ").split():
        if part.isdigit() and len(part) >= 15:
            out.append(int(part))
    return out


class RiskLookupModal(discord.ui.Modal):
    def __init__(self, view: SecurityView) -> None:
        super().__init__(title="Risk lookup", timeout=300)
        self.parent = view
        self.who = discord.ui.TextInput(label="Member mention or ID", max_length=40, required=True)
        self.add_item(self.who)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        ids = _parse_ids(self.who.value)
        if not ids:
            return await interaction.response.send_message("❌ Give a member mention or ID.", ephemeral=True)
        uid = ids[0]
        score = self.parent.cog.risk.score_of(self.parent.guild.id, uid)
        reasons = self.parent.cog.risk.reasons_of(self.parent.guild.id, uid)
        hist = await self.parent.cog.risk.history(self.parent.guild.id, uid, limit=8)
        threshold = int(self.parent.state.x("risk_alert_threshold") or 60)
        lines = [f"**<@{uid}>** — risk **{score}** (threshold {threshold})"]
        if reasons:
            lines.append("**Active reasons:** " + ", ".join(reasons[:6]))
        if hist:
            lines.append("**Recent deltas**")
            lines += [f"-# <t:{r['ts']}:R> {r['delta']:+d} → {r['score']} • {r['reason'][:70]}" for r in hist]
        else:
            lines.append("*No recorded risk events.*")
        await interaction.response.send_message("\n".join(lines)[:1900], ephemeral=True)


class SecurityNumbersModal(discord.ui.Modal):
    """Edit the numeric system settings in one place."""

    FIELDS = (
        ("quarantine_expiration_hours", "Quarantine expiry (hours, 0 = never)", 0, 8760),
        ("risk_alert_threshold", "Risk alert threshold", 1, 100),
        ("risk_decay_per_hour", "Risk decay per hour", 0, 100),
        ("adaptive_raid_sensitivity", "Raid sensitivity (0-100)", 0, 100),
        ("incident_retention_days", "Incident retention (days)", 7, 3650),
    )

    def __init__(self, view: SecurityView) -> None:
        super().__init__(title="System numbers", timeout=300)
        self.parent = view
        self.inputs: dict[str, discord.ui.TextInput] = {}
        for key, label, lo, hi in self.FIELDS:
            ti = discord.ui.TextInput(label=label[:45], default=str(view.state.x(key) or 0),
                                      placeholder=f"{lo}-{hi}", max_length=6)
            self.inputs[key] = ti
            self.add_item(ti)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        errors, values = [], {}
        for key, label, lo, hi in self.FIELDS:
            try:
                v = int(self.inputs[key].value)
            except ValueError:
                errors.append(f"**{label}** must be a whole number")
                continue
            if not lo <= v <= hi:
                errors.append(f"**{label}** must be between {lo} and {hi}")
                continue
            values[key] = v
        if errors:
            return await interaction.response.send_message("❌ " + "\n".join(errors), ephemeral=True)
        expiry = "quarantine_expiration_hours"
        if (expiry in values and values[expiry] != int(self.parent.state.x(expiry) or 0)
                and not await self.parent.cog.jail.can_manage(self.parent.guild, interaction.user)):
            return await self.parent.deny(interaction, "❌ You need quarantine access to change the quarantine expiry. Ask the server owner.")
        for key, v in values.items():
            await self.parent.cog.store.set_extra(self.parent.state, key, v)
        await self.parent.redraw(interaction)


class TrustModal(discord.ui.Modal):
    def __init__(self, view: SecurityView, kind: str) -> None:
        super().__init__(title=f"Trust a {'user' if kind == 'user' else 'role'}"[:45], timeout=300)
        self.parent, self.kind = view, kind
        self.targets = discord.ui.TextInput(
            label="Mention(s) or ID(s)", placeholder="Separate several with spaces or commas",
            max_length=400, required=True, style=discord.TextStyle.paragraph)
        self.add_item(self.targets)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        ids = _parse_ids(self.targets.value)
        if not ids:
            return await interaction.response.send_message("❌ No valid mention or ID found.", ephemeral=True)
        attr = "trusted_users" if self.kind == "user" else "trusted_roles"
        st = self.parent.state
        added, removed = [], []
        for target in ids:
            (added if await self.parent.cog.store.toggle_id(st, attr, target) else removed).append(target)
        await self.parent.redraw(interaction)
        bits = []
        if added:
            bits.append(f"✅ Now trusted: {', '.join(f'<@{x}>' if self.kind == 'user' else f'<@&{x}>' for x in added)}")
        if removed:
            bits.append(f"➖ No longer trusted: {', '.join(str(x) for x in removed)}")
        await interaction.followup.send("\n".join(bits)[:1900], ephemeral=True)


class QuarantinePickModal(discord.ui.Modal):
    def __init__(self, view: SecurityView) -> None:
        super().__init__(title="Quarantine a member", timeout=300)
        self.parent = view
        self.who = discord.ui.TextInput(label="Member mention or ID", max_length=40, required=True)
        self.reason = discord.ui.TextInput(label="Reason", max_length=200, required=True,
                                           placeholder="e.g. raid participation")
        self.hours = discord.ui.TextInput(
            label="Duration in hours (0 = never)", required=False,
            default=str(int(view.state.x("quarantine_expiration_hours") or 0)), max_length=5)
        self.add_item(self.who)
        self.add_item(self.reason)
        self.add_item(self.hours)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        ids = _parse_ids(self.who.value)
        if not ids:
            return await interaction.response.send_message("❌ Give a member mention or ID.", ephemeral=True)
        member = self.parent.guild.get_member(ids[0])
        if member is None:
            return await interaction.response.send_message("❌ That member is not in this server.", ephemeral=True)
        try:
            hours = int(self.hours.value or 0)
        except ValueError:
            return await interaction.response.send_message("❌ Duration must be whole hours.", ephemeral=True)
        ok, msg = await self.parent.cog.quarantine.apply(
            member, self.parent.state, reason=self.reason.value[:200], moderator=interaction.user,
            source="dashboard", expires_in_hours=(max(0, min(hours, 8760)) or None))
        await self.parent.load()
        if not ok:
            return await interaction.response.send_message(f"❌ {msg}", ephemeral=True)
        self.parent.q_user = member.id
        await self.parent.load()
        await self.parent.redraw(interaction)


class DetectorToggleModal(discord.ui.Modal):
    def __init__(self, view: SecurityView) -> None:
        super().__init__(title="Toggle detectors", timeout=300)
        self.parent = view
        self.names = discord.ui.TextInput(
            label="Detector keys", placeholder="anti_spam, anti_link, anti_raid",
            style=discord.TextStyle.paragraph, max_length=400, required=True)
        self.add_item(self.names)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        raw = [p.strip() for p in self.names.value.replace(",", " ").split() if p.strip()]
        st = self.parent.state
        unknown = [k for k in raw if k not in st.modules]
        known = [k for k in raw if k in st.modules]
        if not known:
            return await interaction.response.send_message(
                f"❌ Unknown detector key(s): {', '.join(unknown[:8]) or '—'}", ephemeral=True)
        flip_on = [k for k in known if not st.modules[k].enabled]
        flip_off = [k for k in known if st.modules[k].enabled]
        if flip_on:
            await self.parent.cog.store.set_modules_enabled(st, flip_on, True)
        if flip_off:
            await self.parent.cog.store.set_modules_enabled(st, flip_off, False)
        await self.parent.redraw(interaction)
        msg = []
        if flip_on:
            msg.append("🟢 Enabled: " + ", ".join(f"`{k}`" for k in flip_on))
        if flip_off:
            msg.append("🔴 Disabled: " + ", ".join(f"`{k}`" for k in flip_off))
        if unknown:
            msg.append("⚠️ Skipped unknown: " + ", ".join(unknown[:8]))
        await interaction.followup.send("\n".join(msg)[:1900], ephemeral=True)


# ---------------------------------------------------------------------------
# Security console — sub-views
# ---------------------------------------------------------------------------
class _SubView(BaseView):
    """Base for second-level security pages: same chrome, always has a Back button."""

    TITLE = "Security"
    COLOUR = PURPLE

    def _shell(self, body: str, *rows: Any, footer: str | None = None) -> None:
        c = discord.ui.Container(accent_colour=self.COLOUR)
        c.add_item(discord.ui.TextDisplay(f"{self.TITLE}\n{body}" + (f"\n{footer}" if footer else "")))
        c.add_item(discord.ui.Separator())
        for row in rows:
            c.add_item(row)  # type: ignore[arg-type]
        self.add_item(c)

    async def on_back(self, i): await self.go(i, SecurityView(*self._clone_args(), page="overview"))


class WordsView(_SubView):
    TITLE = "## 🚫 Blocked Words"
    COLOUR = ORANGE

    def build(self) -> None:
        words = sorted(self.state.blocked_words)
        preview = ", ".join(f"`{w}`" for w in words[:60]) or "*none*"
        body = (f"**Count:** {len(words)}\n\n{preview}"
                f"{f' … and {len(words) - 60} more' if len(words) > 60 else ''}\n\n"
                "-# Matched case-insensitively. The Anti-Blocked Words module chooses whole-word or "
                "substring matching.")
        self._shell(body, self.row(self.button("Edit List", self.on_edit, ST.primary),
                                   self.button("Back", self.on_back)))

    async def on_edit(self, i):
        await i.response.send_modal(WordsModal(self))


class AllowlistView(_SubView):
    TITLE = "## 🌐 Allow-lists"
    COLOUR = GREEN

    def build(self) -> None:
        st = self.state
        links = st.settings("anti_link").get("whitelist", []) if "anti_link" in st.modules else []
        invites = st.settings("anti_invite").get("whitelist", []) if "anti_invite" in st.modules else []
        body = (f"**Allowed link domains ({len(links)}):** "
                f"{', '.join(f'`{d}`' for d in links[:20]) or 'none'}\n"
                f"**Allowed invite codes ({len(invites)}):** "
                f"{', '.join(f'`{c}`' for c in invites[:20]) or 'none'}\n\n"
                f"**Global whitelist entries:** {len(st.whitelist)}\n"
                f"-# The global whitelist accepts users, roles, channels, categories, webhook URLs, "
                "domains and invite links. Domains only affect the link filter.")
        self._shell(body, self.row(self.button("Edit Domains", self.on_domains, ST.primary),
                                   self.button("Edit Invites", self.on_invites),
                                   self.button("Back", self.on_back)))

    async def on_domains(self, i):
        await i.response.send_modal(AllowlistModal(self, "anti_link", "Allowed link domains"))

    async def on_invites(self, i):
        await i.response.send_modal(AllowlistModal(self, "anti_invite", "Allowed invite codes"))


class AllowlistModal(discord.ui.Modal):
    def __init__(self, view: BaseView, module: str, title: str) -> None:
        super().__init__(title=title[:45], timeout=300)
        self.parent, self.module = view, module
        current = view.state.settings(module).get("whitelist", [])
        self.entries = discord.ui.TextInput(
            label="One entry per line", default="\n".join(str(c) for c in current)[:3800],
            style=discord.TextStyle.paragraph, required=False, max_length=3800)
        self.add_item(self.entries)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        items = [line.strip() for line in self.entries.value.splitlines() if line.strip()]
        dedup = list(dict.fromkeys(x.lower() for x in items))[:200]
        await self.parent.cog.store.update_settings(self.parent.state, self.module, {"whitelist": dedup})
        await self.parent.redraw(interaction)


class RiskWeightsView(_SubView):
    TITLE = "## ⚖️ Risk Weights"
    COLOUR = ORANGE

    def build(self) -> None:
        st = self.state
        weights = st.x("risk_weights") or {}
        rows = "\n".join(f"{'🔴' if s in ('critical', 'high') else '🟡'} **{s}** — {weights.get(s, 0)} point(s)"
                         for s in SEVERITIES)
        body = (f"**Alert threshold:** {st.x('risk_alert_threshold')} • "
                f"**Decay:** {st.x('risk_decay_per_hour')}/hour\n\n{rows}\n\n"
                "-# Every incident adds the weight of its severity to the actor's score (max 100). "
                "Scores decay hourly. Reaching the threshold only sends an alert.")
        self._shell(body, self.row(self.button("Edit Weights", self.on_edit, ST.primary),
                                   self.button("Back", self.on_back)))

    async def on_edit(self, i):
        await i.response.send_modal(RiskWeightsModal(self))


class RiskWeightsModal(discord.ui.Modal):
    def __init__(self, view: BaseView) -> None:
        super().__init__(title="Risk weights", timeout=300)
        self.parent = view
        current = view.state.x("risk_weights") or {}
        self.inputs: dict[str, discord.ui.TextInput] = {}
        for s in SEVERITIES:
            ti = discord.ui.TextInput(label=f"{s.title()} weight", default=str(current.get(s, 10)),
                                      placeholder="1-200", max_length=3)
            self.inputs[s] = ti
            self.add_item(ti)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        values = {}
        for s, field in self.inputs.items():
            try:
                v = int(field.value)
            except ValueError:
                return await interaction.response.send_message(f"❌ **{s}** must be a number.", ephemeral=True)
            if not 1 <= v <= 200:
                return await interaction.response.send_message(f"❌ **{s}** must be between 1 and 200.",
                                                               ephemeral=True)
            values[s] = v
        await self.parent.cog.store.set_extra(self.parent.state, "risk_weights", values)
        await self.parent.redraw(interaction)


class ExemptionsView(_SubView):
    TITLE = "## 🚪 Exemptions"
    COLOUR = GREEN

    def build(self) -> None:
        st = self.state
        body = (f"**Exempt channels ({len(st.exempt_channels)}):** {mentions(st.exempt_channels, '#')}\n"
                f"**Exempt roles ({len(st.exempt_roles)}):** {mentions(st.exempt_roles, '@&')}\n"
                f"**Exempt members ({len(st.exempt_members)}):** {mentions(st.exempt_members, '@')}\n"
                f"**Global whitelist ({len(st.whitelist)}):** "
                f"{', '.join(f'`{x}`' for x in list(st.whitelist)[:8]) or 'none'}\n\n"
                "-# Exempt channels and roles skip message detection only. The global whitelist also "
                "covers join filters and moderation immunity.")
        self._shell(body,
                    self.row(self.button("Channels", self.on_channels, ST.primary),
                             self.button("Roles", self.on_roles),
                             self.button("Members", self.on_members)),
                    self.row(self.button("Admins Exempt: toggle", self.on_admins),
                             self.button("Back", self.on_back)))

    async def _toggle(self, i, attr: str, modal_title: str):
        await i.response.send_modal(ToggleIdsModal(self, attr, modal_title))

    async def on_channels(self, i): await self._toggle(i, "exempt_channels", "Exempt channels")
    async def on_roles(self, i): await self._toggle(i, "exempt_roles", "Exempt roles")
    async def on_members(self, i): await self._toggle(i, "exempt_members", "Exempt members")

    async def on_admins(self, i):
        await self.cog.store.set_exempt_admins(self.state, not self.state.exempt_admins)
        await self.redraw(i)


class ToggleIdsModal(discord.ui.Modal):
    def __init__(self, view: BaseView, attr: str, title: str) -> None:
        super().__init__(title=title[:45], timeout=300)
        self.parent, self.attr = view, attr
        self.raw = discord.ui.TextInput(
            label="Mentions or IDs (adds, or removes if present)",
            style=discord.TextStyle.paragraph, max_length=400, required=True)
        self.add_item(self.raw)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        ids = _parse_ids(self.raw.value)
        if not ids:
            return await interaction.response.send_message("❌ No valid mention or ID found.", ephemeral=True)
        added, removed = [], []
        for target in ids:
            (added if await self.parent.cog.store.toggle_id(self.parent.state, self.attr, target) else removed).append(target)
        await self.parent.redraw(interaction)
        parts = []
        if added:
            parts.append(f"✅ Added **{len(added)}** entr{'y' if len(added) == 1 else 'ies'}")
        if removed:
            parts.append(f"➖ Removed **{len(removed)}** entr{'y' if len(removed) == 1 else 'ies'}")
        await interaction.followup.send("\n".join(parts) or "ℹ️ Nothing changed.", ephemeral=True)


class SimulationView(_SubView):
    """Non-destructive attack simulation (configuration evaluation only)."""

    TITLE = "## 🧪 Attack Simulation"
    COLOUR = RED

    def __init__(self, *args, scenario: str = "raid") -> None:
        super().__init__(*args)
        self.scenario = scenario if scenario in simulation.SCENARIOS else "raid"
        self.result: dict[str, Any] | None = None

    async def load(self) -> None:
        self.result = await simulation.simulate(self.guild, self.state, self.scenario, self.cog)

    def build(self) -> None:
        result = self.result or {}
        body = inc.render_simulation(result).split("\n", 1)[-1] if result else "*No result.*"
        options = [discord.SelectOption(label=v[:95], value=k, default=k == self.scenario)
                   for k, v in simulation.SCENARIOS.items()]
        self._shell(body,
                    self.row(self.string_select("Scenario", options, self.on_scenario)),
                    self.row(self.button("Run Again", self.on_run, ST.danger),
                             self.button("Back", self.on_back)),
                    footer="-# Every scenario is evaluated in memory against synthetic events.")

    async def on_scenario(self, i, values):
        self.scenario = values[0]
        await self.redraw(i)

    async def on_run(self, i):
        await self.redraw(i)

    async def on_back(self, i):
        await self.go(i, SecurityView(*self._clone_args(), page="threat"))
