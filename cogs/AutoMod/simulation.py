"""Non-destructive attack simulation.

Each scenario answers the question "if this happened now, would we detect it and
what would we do?" by evaluating the *configuration* and the *detector logic*
against synthetic events. Nothing is created, deleted, punished or persisted.
"""
from __future__ import annotations

import time
from typing import Any, Callable

import discord

from .config import ACTION_LABELS, MODULE_MAP, GuildState


def _settings(st: GuildState, key: str) -> dict[str, Any]:
    return st.settings(key) if key in st.modules else {}


def _action_text(st: GuildState, key: str) -> str:
    if key not in st.modules:
        return "not available"
    action = st.settings(key).get("action", "log")
    label = ACTION_LABELS.get(action, action)
    if action == "escalate":
        steps = st.escalation.get("steps", [])
        path = " → ".join(s["action"] + (f"({s['minutes']}m)" if s.get("minutes") else "") for s in steps[:6])
        return f"escalation: {path}"
    return label


def _check(ok: bool, name: str, note: str) -> tuple[str, bool, str]:
    return (name, ok, note)


SCENARIOS: dict[str, str] = {
    "raid": "Mass join raid (20 accounts in 10 seconds)",
    "nuke": "Nuke attempt (channels + roles deleted in bulk)",
    "spam": "Message spam burst (12 messages in 5 seconds)",
    "scam": "Scam link posted by a new account",
    "botadd": "Malicious bot added by a compromised moderator",
    "perm": "Permission escalation (Administrator granted to a role)",
    "webhook": "Webhook created and used to spoof staff messages",
    "quarantine_escape": "Quarantined member removes their quarantine role",
}


async def simulate(guild: discord.Guild, st: GuildState, scenario: str, cog=None) -> dict[str, Any]:
    checks: list[tuple[str, bool, str]] = []
    gaps: list[str] = []
    fired: list[str] = []
    path_bits: list[str] = []

    def need(key: str, label: str) -> bool:
        on = st.on(key)
        if on:
            fired.append(MODULE_MAP[key].name)
            path_bits.append(f"{MODULE_MAP[key].name} → {_action_text(st, key)}")
        else:
            gaps.append(f"{MODULE_MAP[key].name} is disabled")
        checks.append(_check(on, label, "enabled" if on else "disabled"))
        return on

    if scenario == "raid":
        need("anti_raid", "Anti-Raid detector")
        need("join_flood", "Join flood detector")
        need("account_age", "Account age gate")
        s = _settings(st, "anti_raid")
        if s:
            adaptive = bool(st.x("adaptive_raid"))
            eff = s.get("join_threshold", 10)
            if adaptive and cog is not None:
                eff = cog.adaptive.threshold(guild.id, eff, int(st.x("adaptive_raid_sensitivity") or 50))
            checks.append(_check(True, "Effective join threshold",
                                 f"{eff} joins / {s.get('interval', 10)}s"
                                 + (" (adaptive)" if adaptive else " (static)")))
            checks.append(_check(bool(s.get("lockdown_seconds")), "Raid lockdown",
                                 f"{s.get('lockdown_seconds', 0)}s after a trigger"))
        checks.append(_check(bool(st.trusted_roles or st.trusted_users), "Staff exemption",
                             "configured" if (st.trusted_roles or st.trusted_users) else
                             "no trusted roles — staff joins may be punished"))
        if not (st.trusted_roles or st.trusted_users):
            gaps.append("No trusted roles: legitimate staff joins could be caught in a raid response")

    elif scenario == "nuke":
        for key, label in (("anti_channel_delete", "Anti-Channel Delete"), ("anti_role_delete", "Anti-Role Delete"),
                           ("anti_mass_ban", "Anti-Mass Ban"), ("anti_mass_kick", "Anti-Mass Kick"),
                           ("anti_perm_changes", "Anti-Permission Change")):
            need(key, label)
        checks.append(_check(guild.me.guild_permissions.view_audit_log, "Audit log access",
                             "available" if guild.me.guild_permissions.view_audit_log else
                             "missing — executors cannot be identified"))
        if not guild.me.guild_permissions.view_audit_log:
            gaps.append("View Audit Log is missing, so a nuke attempt cannot be attributed")

    elif scenario == "spam":
        need("anti_spam", "Anti-Spam detector")
        need("anti_duplicate", "Anti-Duplicate detector")
        need("anti_char_flood", "Character flood detector")
        s = _settings(st, "anti_spam")
        if s:
            checks.append(_check(True, "Spam window",
                                 f"{s.get('max_messages', 5)} messages / {s.get('interval', 5)}s"))

    elif scenario == "scam":
        need("anti_scam", "Anti-Scam detector")
        need("anti_link", "Anti-Link detector")
        need("anti_phishing", "Anti-Phishing detector")
        s = _settings(st, "anti_scam")
        if s:
            checks.append(_check(True, "Scam score threshold", str(s.get("threshold", 2))))

    elif scenario == "botadd":
        need("anti_bot_add", "Anti-Bot Add detector")
        need("anti_bot_join", "Bot join allow-list")
        trusted = len(st.trusted_bots)
        checks.append(_check(True, "Trusted bot registry", f"{trusted} bot(s) trusted"))
        if not guild.me.guild_permissions.view_audit_log:
            gaps.append("Without View Audit Log the bot cannot see who added the bot")

    elif scenario == "perm":
        need("anti_perm_changes", "Anti-Permission Change")
        need("anti_mass_perm_change", "Anti-Mass Permission Change")
        dangerous_admins = sum(1 for r in guild.roles if r.permissions.administrator and not r.managed)
        checks.append(_check(dangerous_admins <= 3, "Administrator roles",
                             f"{dangerous_admins} role(s) hold Administrator"))
        if dangerous_admins > 3:
            gaps.append("Too many Administrator roles: a single compromised role is enough to take over")

    elif scenario == "webhook":
        need("anti_webhook_create", "Anti-Webhook Create")
        need("anti_webhook_spoof", "Anti-Webhook Spoof")
        need("anti_webhook_spam", "Anti-Webhook Spam")
        checks.append(_check(guild.me.guild_permissions.manage_webhooks, "Manage Webhooks",
                             "available" if guild.me.guild_permissions.manage_webhooks else
                             "missing — malicious webhooks cannot be deleted"))

    elif scenario == "quarantine_escape":
        enabled = bool(st.x("quarantine_enabled"))
        recovery = bool(st.x("quarantine_recovery"))
        checks.append(_check(enabled, "Quarantine enabled", "yes" if enabled else "no"))
        checks.append(_check(recovery, "Automatic re-apply", "yes" if recovery else "no"))
        checks.append(_check(bool(st.log_channels.get("security", [None])[0]), "Security log channel",
                             "configured" if st.log_channels.get("security", [None])[0] else "missing"))
        if not recovery:
            gaps.append("Quarantine recovery is off: a member who removes the role stays free")
        if enabled:
            fired.append("Quarantine tamper detection")

    else:
        return {"scenario": scenario, "verdict": "unknown scenario", "coverage": 0, "fired": "none",
                "path": "—", "checks": [], "gaps": ["Unknown scenario"], "ts": int(time.time())}

    total = max(1, len(checks))
    coverage = int(sum(1 for _, ok, _ in checks if ok) * 100 / total)
    if coverage >= 90:
        verdict = "Strong — this attack would be detected and answered"
    elif coverage >= 65:
        verdict = "Moderate — detected, but the response has holes"
    elif coverage >= 40:
        verdict = "Weak — partial detection only"
    else:
        verdict = "Exposed — this attack would very likely succeed"
    return {
        "scenario": SCENARIOS.get(scenario, scenario),
        "verdict": verdict,
        "coverage": coverage,
        "fired": ", ".join(dict.fromkeys(fired)) or "none",
        "path": path_bits[0] if len(path_bits) == 1 else (" | ".join(path_bits[:3]) or "log only"),
        "checks": checks,
        "gaps": list(dict.fromkeys(gaps)),
        "ts": int(time.time()),
    }
