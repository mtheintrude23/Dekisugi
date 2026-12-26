"""DM sent to a member whenever AutoMod punishes them."""
from __future__ import annotations

import discord

TITLES = {
    "warn": "You received a warning",
    "timeout": "You have been muted",
    "kick": "You are being kicked",
    "ban": "You are being banned",
    "quarantine": "You have been quarantined",
}


def clip(text: str, limit: int) -> str:
    text = text.replace("```", "ˋˋˋ")
    return text if len(text) <= limit else text[:limit - 1] + "…"


async def send_dm(target: discord.abc.User, guild: discord.Guild, *, action: str, rule: str, reason: str,
                  minutes: int, count: int, content: str | None, **_) -> str:
    lines = [
        f"## ⛔ {TITLES.get(action, 'AutoMod action')}",
        f"**Server:** {guild.name}",
        f"**Rule broken:** {rule}",
        f"**Violation #:** {count}",
    ]
    if action == "timeout":
        lines.append(f"**Mute duration:** {minutes * 60}s ({minutes} min)")
    lines.append(f"**Reason:** {clip(reason, 1000)}")

    box = discord.ui.Container(accent_colour=discord.Colour(0xE74C3C))
    box.add_item(discord.ui.TextDisplay("\n".join(lines)))
    if content:
        box.add_item(discord.ui.Separator())
        box.add_item(discord.ui.TextDisplay(f"**Your message:**\n```\n{clip(content, 1500)}\n```"))
    box.add_item(discord.ui.Separator())
    if action == "quarantine":
        note = "You can only see the Jail channel until staff releases you."
    elif action != "ban":
        note = "Repeat violations lead to harsher punishment."
    else:
        note = ""
    stamp = f"<t:{int(discord.utils.utcnow().timestamp())}:F>"
    box.add_item(discord.ui.TextDisplay(f"-# {note} {stamp}"))

    view = discord.ui.LayoutView(timeout=None)
    view.add_item(box)
    if not isinstance(target, (discord.User, discord.Member)):
        return "DM unavailable"
    try:
        await target.send(view=view, allowed_mentions=discord.AllowedMentions.none())
        return "DM sent"
    except discord.HTTPException:
        return "DM closed"
