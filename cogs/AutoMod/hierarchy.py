"""Bot role hierarchy validation.

Discord only lets a bot manage roles strictly *below* its own highest role, and a
bot can never move its own managed role above roles that already sit higher. This
module reports the exact state so the setup wizard and dashboard can tell an admin
what to fix, instead of failing silently.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import discord

QUARANTINE_ROLE_NAME = "🔒 Quarantined"
VERIFIED_ROLE_NAME = "✅ Verified"


@dataclass
class HierarchyReport:
    ok: bool
    bot_role: discord.Role | None
    position: int
    total_roles: int
    above: list[discord.Role] = field(default_factory=list)
    quarantine: discord.Role | None = None
    quarantine_ok: bool = True
    notes: list[str] = field(default_factory=list)

    @property
    def instruction(self) -> str:
        return ("Please move the bot's managed role to the highest position in "
                "Server Settings > Roles.")


def inspect(guild: discord.Guild, quarantine_role_id: int | None = None) -> HierarchyReport:
    me = guild.me
    if me is None:
        return HierarchyReport(False, None, 0, len(guild.roles), notes=["Bot member is not cached."])
    # Use the managed role: an extra manually assigned higher role must not hide a low managed role.
    bot_role = getattr(guild, "self_role", None) or me.top_role
    above = [r for r in guild.roles if r.position > bot_role.position and not r.is_default()]
    # Discord's @everyone role sits at position 0 and is not "above".
    above.sort(key=lambda r: r.position)
    quarantine = guild.get_role(quarantine_role_id or 0) or discord.utils.get(guild.roles, name=QUARANTINE_ROLE_NAME)
    quarantine_ok = True
    notes: list[str] = []
    if quarantine is not None:
        if quarantine.managed:
            quarantine_ok = False
            notes.append("The quarantine role is managed by an integration and cannot be assigned manually.")
        elif quarantine >= me.top_role:
            quarantine_ok = False
            notes.append("The quarantine role is above the bot's role, so it cannot be assigned.")
        else:
            lower = [r for r in guild.roles if r.position < quarantine.position and not r.is_default()]
            if lower:
                notes.append(f"{len(lower)} role(s) sit below the quarantine role and can be restored to "
                             "released members.")
    else:
        quarantine_ok = False
        notes.append("The quarantine role does not exist yet; automatic setup will create it.")
    ok = not above and quarantine_ok
    if above:
        notes.insert(0, "Roles above the bot: " + ", ".join(f"{r.name} ({r.position})" for r in above[:6]))
    return HierarchyReport(ok, bot_role, bot_role.position, len(guild.roles), above, quarantine, quarantine_ok, notes)


def render(rep: HierarchyReport) -> str:
    lines = [
        "## 🪜 Bot Role Hierarchy",
        f"**Status:** {'✅ correct' if rep.ok else '⚠️ needs attention'}",
        f"**Bot managed role:** {rep.bot_role.mention if rep.bot_role else 'not found'} "
        f"(position {rep.position} of {rep.total_roles})",
        f"**Roles above it:** {len(rep.above)}",
    ]
    for r in rep.above[:8]:
        lines.append(f"-# • {r.name} — position {r.position}")
    if rep.quarantine:
        lines.append(f"**Quarantine role:** {rep.quarantine.mention} (position {rep.quarantine.position}) "
                     f"— {'✅ assignable' if rep.quarantine_ok else '❌ not assignable'}")
    else:
        lines.append("**Quarantine role:** not created yet")
    for note in rep.notes[:5]:
        lines.append(f"-# {note}")
    if not rep.ok:
        lines += ["", f"**Action required:** {rep.instruction}",
                  "-# The bot cannot move its own managed role: Discord blocks a bot from raising its own "
                  "position above roles it does not control. Only a server administrator can do this."]
    else:
        lines.append("\n-# Hierarchy is correct. All moderation actions can execute.")
    return "\n".join(lines)[:3600]


def can_manage(rep: HierarchyReport, role: discord.Role | None) -> bool:
    if role is None or rep.bot_role is None:
        return False
    return role < rep.bot_role and not role.managed
