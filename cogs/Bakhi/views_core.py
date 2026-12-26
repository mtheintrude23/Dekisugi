"""Giao diện chính và hồ sơ nhân vật."""
from __future__ import annotations

import discord

from . import config, cultivation, items, progression
from .database import GameError, connect, one
from .players import get_profile, require_profile
from .ui import GameView, bar, economy_balance, money, register, vn_time

B = discord.ButtonStyle


def buffs_text(prof) -> str:
    parts = []
    names = {"exp": "🌀 EXP", "atk": "🔥 ATK", "def": "🪨 DEF", "break": "⚗️ Đột phá", "protect": "📜 Hộ Đạo Phù", "guardian": "🛡️ NPC Hộ Pháp"}
    for k, label in names.items():
        e = prof.effect(k)
        if e:
            val = "" if k == "protect" else f" +{int(e['value'] * 100)}%"
            parts.append(f"{label}{val} (Đến lần đột phá tiếp theo)")
    for k in prof.effects:
        if k.startswith("perm:") and k[5:] in items.CATALOG:
            parts.append(f"💎 {items.CATALOG[k[5:]].name}")
    return " • ".join(parts)


def stats_line(prof) -> str:
    s = prof.stats
    return (f"⚔️ **{s.atk:,}** ATK  🛡️ **{s.df:,}** DEF  ⚡ **{s.spd:,}** SPD\n"
            f"💥 Bạo kích **{s.crit:.0%}**  💨 Né **{s.dodge:.0%}**  🩸 Hút máu **{s.lifesteal:.0%}**")


@register("main")
class MainView(GameView):
    def __init__(self, bot, owner, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.prof = None
        self.balance = 0

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        self.balance = await economy_balance(self.owner.id)
        self.build()

    def build(self) -> None:
        p = self.prof
        c = self.begin()
        r = p.realm
        req = config.exp_req(p.level)
        self.text(c, f"## 🌌 Luyện Bá Khí — {p.name}\n{config.REALM_EMOJI[r]} **{p.label}** • Lv.**{p.level}**")
        self.sep(c)
        self.notice_block(c)
        body = (f"📈 EXP {bar(p.exp, req)} {cultivation.progress_text(p)}\n"
                f"❤️ HP {bar(p.hp, p.stats.hp, 10, '🟥')} **{p.hp:,}/{p.stats.hp:,}**\n"
                f"🔹 Linh lực {bar(p.qi, p.max_qi, 10, '🟦')} **{p.qi:,}/{p.max_qi:,}**\n\n"
                f"{stats_line(p)}\n")
        w = items.CATALOG.get(p.equipment.get("weapon", ""))
        body += f"🗡️ Vũ khí: **{w.label if w else 'Tay không'}**\n{config.MONEY} Số dư: **{self.balance:,}**"
        if cultivation.ready_to_break(p.level, p.exp):
            body += f"\n⚡ Tỉ lệ đột phá: **{cultivation.current_break_chance(p):.0%}**"
        b = buffs_text(p)
        if b:
            body += f"\n✨ {b}"
        self.text(c, body)
        self.sep(c)
        uid = self.owner.id
        from .cultivation import cultivate

        async def cult(i):
            await self.act(i, lambda: cultivate(uid))

        async def guardian(i):
            from .cultivation import hire_guardian
            await self.act(i, lambda: hire_guardian(uid))

        async def daily(i):
            await self.act(i, lambda: progression.daily_checkin(uid))

        async def refresh(i):
            await self.act(i, self._noop)

        c.add_item(discord.ui.ActionRow(
            self.button("Tu luyện", cult, style=B.primary, emoji="🧘"),
            self.button("Đột phá", lambda i: self.goto(i, "tribulation"), style=B.success, emoji="⚡"),
            self.button("Chiến đấu", lambda i: self.goto(i, "combat"), style=B.danger, emoji="⚔️"),
            self.button("Boss", lambda i: self.goto(i, "boss"), style=B.danger, emoji="👹"),
            self.button("PvP", lambda i: self.goto(i, "pvp"), style=B.danger, emoji="🥊")))
        c.add_item(discord.ui.ActionRow(
            self.button("Shop", lambda i: self.goto(i, "shop"), emoji="🏪"),
            self.button("Túi đồ", lambda i: self.goto(i, "inventory"), emoji="🎒"),
            self.button("Nhiệm vụ", lambda i: self.goto(i, "quests", tab="daily"), emoji="📜"),
            self.button("Thành tựu", lambda i: self.goto(i, "quests", tab="ach"), emoji="🏅"),
            self.button("Hồ sơ", lambda i: self.goto(i, "profile"), emoji="🪪")))
        c.add_item(discord.ui.ActionRow(
            self.button("Thiên Kiếp", lambda i: self.goto(i, "tribulation"), style=B.primary, emoji="⚡"),
            self.button("Linh Thú", lambda i: self.goto(i, "pet"), emoji="🐉"),
            self.button("Bí Cảnh", lambda i: self.goto(i, "realm"), emoji="🌀"),
            self.button("Tháp Vô Tận", lambda i: self.goto(i, "tower"), style=B.danger, emoji="🗼"),
            self.button("Bế Quan", lambda i: self.goto(i, "seclusion"), emoji="🧘")))
        c.add_item(discord.ui.ActionRow(
            self.button("Chợ Dân", lambda i: self.goto(i, "market"), style=B.primary, emoji="🛒"),
            self.button("Tông Môn", lambda i: self.goto(i, "sect"), emoji="🏯"),
            self.button("Truyền Thừa", lambda i: self.goto(i, "inherit"), emoji="📜"),
            self.button("Động Phủ", lambda i: self.goto(i, "cave"), emoji="🏡"),
            self.button("Ma Tôn", lambda i: self.goto(i, "demon"), style=B.danger, emoji="👑")))
        c.add_item(discord.ui.ActionRow(
            self.button("Công Pháp", lambda i: self.goto(i, "congphap"), style=B.primary, emoji="📖")))
        c.add_item(discord.ui.ActionRow(
            self.button("Điểm danh", daily, emoji="📅"),
            self.button("Xếp hạng", lambda i: self.goto(i, "top"), emoji="🏆"),
            self.button("Lịch sử", lambda i: self.goto(i, "history"), emoji="🧾"),
            self.button("NPC Hộ Pháp", guardian, emoji="🛡️"),
            self.button("Làm mới", refresh, emoji="🔄")))
        self.finish(c)

    async def _noop(self) -> str:
        return ""


@register("profile")
class ProfileView(GameView):
    def __init__(self, bot, owner, target=None, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.target = target or owner
        self.prof = None
        self.balance = 0

    async def interaction_check(self, interaction) -> bool:
        return await super().interaction_check(interaction)

    async def load(self) -> None:
        self.prof = await get_profile(self.target.id)
        if not self.prof:
            raise GameError("Người chơi này chưa có nhân vật." if self.target.id != self.owner.id
                            else "Bạn chưa có nhân vật. Hãy dùng `/luyenbakhi khi`.")
        self.balance = await economy_balance(self.target.id)
        async with connect() as db:
            self.rank = (await one(db, "SELECT COUNT(*) c FROM game_players WHERE level > ? OR (level=? AND exp>?)",
                                   (self.prof.level, self.prof.level, self.prof.exp)))["c"] + 1
        self.build()

    def build(self) -> None:
        p, r = self.prof, self.prof.row
        c = self.begin()
        self.text(c, f"## 🪪 Hồ sơ — {p.name}\n{config.REALM_EMOJI[p.realm]} **{p.label}** • Lv.**{p.level}** • Hạng #{self.rank}")
        self.sep(c)
        self.notice_block(c)
        eq = []
        for slot, label in items.SLOT_NAME.items():
            it = items.CATALOG.get(p.equipment.get(slot, ""))
            eq.append(f"• {label}: **{it.label if it else '—'}**")
        total = r["wins"] + r["losses"]
        pt = r["pvp_wins"] + r["pvp_losses"]
        body = (f"📈 {cultivation.progress_text(p)}\n"
                f"❤️ **{p.hp:,}/{p.stats.hp:,}** • 🔹 **{p.qi:,}/{p.max_qi:,}**\n{stats_line(p)}\n\n"
                + "\n".join(eq) + f"\n\n{config.MONEY} Số dư: **{self.balance:,}**\n"
                f"🏆 Thắng/Thua: **{r['wins']}/{r['losses']}**" + (f" ({r['wins'] / total:.0%})" if total else "")
                + f"\n🥊 PvP: **{r['pvp_wins']}/{r['pvp_losses']}** • Elo **{r['pvp_rating']}**"
                + (f" ({r['pvp_wins'] / pt:.0%})" if pt else "")
                + f"\n👹 Boss đã hạ: **{r['boss_kills']}** • 🐺 Quái đã hạ: **{r['monster_kills']}**\n"
                f"🧘 Tu luyện: **{r['cult_count']}** lần • 💊 Dùng vật phẩm: **{r['items_used']}** • 📅 Điểm danh: **{r['checkins']}**\n"
                f"-# Tham gia từ {vn_time(r['created_ts'], '%d/%m/%Y')}")
        b = buffs_text(p)
        if b:
            body += f"\n✨ {b}"
        self.text(c, body)
        self.sep(c)
        row = [self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")]
        if self.target.id == self.owner.id:
            row.append(self.button("Túi đồ", lambda i: self.goto(i, "inventory"), emoji="🎒"))
        c.add_item(discord.ui.ActionRow(*row))
        self.finish(c)
