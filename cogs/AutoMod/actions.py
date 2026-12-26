from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

import discord

from .config import GuildState

log = logging.getLogger("automod.actions")
MAX_TIMEOUT_MINUTES = 40320  # Discord limit: 28 days


@dataclass
class ActionResult:
    action: str          # action that was really executed (may differ from requested)
    ok: bool
    note: str = ""


def can_act_on(guild: discord.Guild, target: discord.abc.User) -> tuple[bool, str]:
    """Hierarchy + safety checks shared by every moderation action."""
    me = guild.me
    if me is None:
        return False, "bot member not cached"
    if target.id == guild.owner_id:
        return False, "target is the server owner"
    if target.id == me.id:
        return False, "target is the bot itself"
    if isinstance(target, discord.Member):
        if target.top_role >= me.top_role:
            return False, "target's top role is higher than or equal to the bot's"
    return True, ""


def _perm_missing(guild: discord.Guild, perm: str) -> bool:
    return not getattr(guild.me.guild_permissions, perm, False)


async def apply_action(
    guild: discord.Guild,
    target: discord.abc.User,
    action: str,
    *,
    reason: str,
    minutes: int,
    state: GuildState,
    channel: discord.abc.Messageable | None = None,
    jail=None,
) -> ActionResult:
    """Executes one moderation action safely. Never raises."""
    audit_reason = f"[AutoMod] {reason}"[:512]

    if action in ("log", "delete", "notify"):
        return ActionResult(action, True)

    ok, why = can_act_on(guild, target)
    if not ok:
        return ActionResult("log", False, f"Skipped {action}: {why}")

    try:
        if action == "warn":
            if channel is not None:
                try:
                    await channel.send(f"{target.mention} ⚠️ {reason}", delete_after=8,
                                       allowed_mentions=discord.AllowedMentions(users=[target]))
                except (discord.Forbidden, discord.HTTPException, AttributeError):
                    pass
            return ActionResult("warn", True)

        if action == "timeout":
            if not isinstance(target, discord.Member):
                return ActionResult("log", False, "Skipped timeout: member not in server")
            if _perm_missing(guild, "moderate_members"):
                return ActionResult("log", False, "Skipped timeout: bot lacks Moderate Members")
            minutes = max(1, min(int(minutes), MAX_TIMEOUT_MINUTES))
            await target.timeout(timedelta(minutes=minutes), reason=audit_reason)
            return ActionResult("timeout", True, f"{minutes} minute(s)")

        if action == "kick":
            if not isinstance(target, discord.Member):
                return ActionResult("log", False, "Skipped kick: member not in server")
            if _perm_missing(guild, "kick_members"):
                return ActionResult("log", False, "Skipped kick: bot lacks Kick Members")
            await guild.kick(target, reason=audit_reason)
            return ActionResult("kick", True)

        if action == "ban":
            if _perm_missing(guild, "ban_members"):
                return ActionResult("log", False, "Skipped ban: bot lacks Ban Members")
            await guild.ban(target, reason=audit_reason, delete_message_seconds=0)
            return ActionResult("ban", True)

        if action == "quarantine":
            if not isinstance(target, discord.Member):
                return ActionResult("log", False, "Skipped quarantine: member not in server")
            ok, note = await jail.apply(target, state, reason=reason, source="automod")
            return ActionResult("quarantine" if ok else "log", ok, note)
    except discord.Forbidden:
        return ActionResult("log", False, f"{action} failed: missing permission/hierarchy")
    except discord.NotFound:
        return ActionResult("log", False, f"{action} failed: target no longer exists")
    except discord.HTTPException as exc:
        log.warning("Action %s failed in %s: %s", action, guild.id, exc)
        return ActionResult("log", False, f"{action} failed: HTTP {exc.status}")
    return ActionResult("log", False, f"Unknown action {action}")
