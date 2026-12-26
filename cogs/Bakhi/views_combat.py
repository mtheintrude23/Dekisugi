"""Giao diện chiến đấu PvE, PvP và boss."""
from __future__ import annotations

import discord

from . import boss, config, pve, pvp
from .database import GameError
from .players import require_profile
from .ui import ACCENT, GameView, bar, economy_balance, make, register, vn_time

B = discord.ButtonStyle
LOG_TAIL = 9


def log_tail(log: list, n: int = LOG_TAIL) -> str:
    return "\n".join(log[-n:])


def skills_text(skills: list) -> str:
    return ", ".join(s["name"] for s in skills) or "—"


@register("combat")
class CombatView(GameView):
    accent = discord.Colour.red()

    def __init__(self, bot, owner, zone_key: str | None = None, idx: int = 0, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.zone_key, self.idx, self.result = zone_key, idx, None

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        if not self.zone_key:
            avail = [z for z in config.ZONES if z["req"] <= self.prof.level]
            self.zone_key = avail[-1]["key"]
        z = pve.get_zone(self.zone_key)
        self.mon = pve.monster_view(z, self.idx)
        self.win = pve.estimate_win(self.prof.stats, self.prof.hp, z, self.idx) if self.prof.level >= z["req"] else 0.0
        self.build()

    def build(self) -> None:
        p, z, m = self.prof, pve.get_zone(self.zone_key), self.mon
        locked = p.level < z["req"]
        c = self.begin()
        self.text(c, f"## ⚔️ Chiến đấu — {z['emoji']} {z['name']}\n❤️ HP {bar(p.hp, p.stats.hp, 10, '🟥')} **{p.hp:,}/{p.stats.hp:,}**"
                     f" • ⚔️ {p.stats.atk:,} • 🛡️ {p.stats.df:,}")
        self.sep(c)
        self.notice_block(c)
        if self.result:
            r = self.result
            head = "🏆 **CHIẾN THẮNG**" if r["won"] else "💀 **THẤT BẠI**"
            tail = f"{head} sau {r['rounds']} hiệp\n```\n{log_tail([self._plain(x) for x in r['log']])}\n```\n"
            if r["won"]:
                tail += f"🎁 **+{r['exp']:,}** EXP • **+{r['money']:,}** {config.MONEY}" + (f" • {', '.join(r['drops'])}" if r["drops"] else "") \
                    + (f" • ⚔️ **+{r['cp']:,}** điểm chiến đấu" if r.get("cp") else "")
            else:
                tail += "Bạn bị thương nặng — hãy nghỉ ngơi hoặc dùng đan hồi HP."
            tail += f"\n❤️ HP còn **{r['hp']:,}/{r['max_hp']:,}**"
            self.text(c, tail, 1500)
            self.sep(c)
        info = (f"### {m['emoji']} {m['name']} • {config.MON_RARITY[m['rarity']]}\n"
                f"❤️ {m['stats']['hp']:,} • ⚔️ {m['stats']['atk']:,} • 🛡️ {m['stats']['df']:,} • ⚡ {m['stats']['spd']:,}\n"
                f"🎯 Kỹ năng: {skills_text(m['skills'])}\n"
                f"🎁 Thưởng: **{m['exp']:,}** EXP • **{m['money']:,}** {config.MONEY} • rơi "
                f"{self._drop_name(m)} ({m['drop_chance']:.0%})\n")
        info += (f"🔒 Cần đạt **cấp {z['req']}** ({config.realm_label(z['req'])})" if locked
                 else f"📈 Dự đoán thắng: **{self.win:.0%}**")
        self.text(c, info, 900)
        self.sep(c)

        async def pick_zone(i, v):
            self.zone_key, self.idx, self.result = v, 0, None
            await self.load()
            await i.response.edit_message(view=self)

        async def pick_mon(i, v):
            self.idx, self.result = int(v), None
            await self.load()
            await i.response.edit_message(view=self)

        async def fight(i):
            async def work():
                self.result = None
                self.result = await pve.fight(self.owner.id, self.zone_key, self.idx)
                return ""
            await self.act(i, work)

        zopts = [discord.SelectOption(label=zz["name"], value=zz["key"], emoji=zz["emoji"],
                                      description=("✅" if p.level >= zz["req"] else "🔒") + f" Yêu cầu cấp {zz['req']}",
                                      default=zz["key"] == self.zone_key) for zz in config.ZONES]
        mopts = [discord.SelectOption(label=mm[0], value=str(k), emoji=mm[1], description=config.MON_RARITY[mm[3]],
                                      default=k == self.idx) for k, mm in enumerate(z["monsters"])]
        c.add_item(discord.ui.ActionRow(self.select("Chọn khu vực…", zopts, pick_zone)))
        c.add_item(discord.ui.ActionRow(self.select("Chọn mục tiêu…", mopts, pick_mon)))
        c.add_item(discord.ui.ActionRow(
            self.button("Chiến đấu", fight, style=B.danger, emoji="⚔️", disabled=locked),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)

    @staticmethod
    def _plain(s: str) -> str:
        return s.replace("**", "")

    @staticmethod
    def _drop_name(m) -> str:
        from . import items
        return items.CATALOG[m["drop"]].label


# ----------------------------------------------------------------------------------------------
# PvP
# ----------------------------------------------------------------------------------------------
PENDING: set[int] = set()


class ChallengeView(discord.ui.LayoutView):
    """Lời thách đấu: chỉ người được thách mới chấp nhận được; có hạn 60 giây."""

    def __init__(self, bot, challenger, target):
        super().__init__(timeout=config.PVP_ACCEPT_SECS)
        self.bot, self.challenger, self.target = bot, challenger, target
        self.message = None
        self.done = False
        self.state = "pending"
        self.result = None
        self.note = ""
        PENDING.update({challenger.id, target.id})
        self.build()

    def _release(self) -> None:
        PENDING.discard(self.challenger.id)
        PENDING.discard(self.target.id)

    def build(self) -> None:
        self.clear_items()
        c = discord.ui.Container(accent_colour=discord.Colour.red())
        if self.state == "pending":
            c.add_item(discord.ui.TextDisplay(
                f"## 🥊 Lời thách đấu PvP\n<@{self.challenger.id}> thách đấu <@{self.target.id}>!\n"
                f"⏳ Hết hạn <t:{self._deadline}:R>. Trận đấu **không** đặt cược tiền.\n"
                f"-# Chỉ {self.target.display_name} mới có thể chấp nhận; {self.challenger.display_name} có thể hủy."))
            c.add_item(discord.ui.Separator())
            a = discord.ui.Button(label="Chấp nhận", style=B.success, emoji="✅")
            d = discord.ui.Button(label="Từ chối", style=B.danger, emoji="❌")
            x = discord.ui.Button(label="Hủy", style=B.secondary, emoji="🚫")
            a.callback, d.callback, x.callback = self.accept, self.decline, self.cancel
            c.add_item(discord.ui.ActionRow(a, d, x))
        elif self.state == "result" and self.result:
            r = self.result
            body = (f"## 🥊 Kết quả PvP\n🏆 **{r['winner']}** đánh bại **{r['loser']}** sau {r['rounds']} hiệp\n"
                    f"```\n{log_tail([x.replace('**', '') for x in r['log']], 8)}\n```\n")
            if r["rewarded"]:
                body += (f"📊 Elo: {r['winner']} **+{r['elo'][0]}**, {r['loser']} **-{r['elo'][1]}**\n"
                         f"📈 EXP: {r['winner']} +{r['exp'][0]:,} • {r['loser']} +{r['exp'][1]:,}")
            else:
                body += "ℹ️ Trận này không tính Elo/thưởng (đã đánh quá nhiều lần với cùng đối thủ hôm nay hoặc chênh lệch cấp quá lớn)."
            c.add_item(discord.ui.TextDisplay(body[:1900]))
        else:
            c.add_item(discord.ui.TextDisplay(self.note or "Lời thách đấu đã kết thúc."))
        self.add_item(c)

    @property
    def _deadline(self) -> int:
        import time
        if not hasattr(self, "_dl"):
            self._dl = int(time.time()) + config.PVP_ACCEPT_SECS
        return self._dl

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id not in (self.challenger.id, self.target.id):
            await interaction.response.send_message("🚫 Đây là trận đấu của người khác.", ephemeral=True)
            return False
        return True

    async def _end(self, interaction, state: str, note: str = "") -> None:
        self.state, self.note, self.done = state, note, True
        self._release()
        self.stop()
        self.build()
        await interaction.response.edit_message(view=self)

    async def accept(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.target.id:
            return await interaction.response.send_message("⚠️ Chỉ người được thách đấu mới có thể chấp nhận.", ephemeral=True)
        if self.done:
            return await interaction.response.send_message("⚠️ Lời thách đấu đã kết thúc.", ephemeral=True)
        self.done = True                                  # chặn bấm 2 lần
        self.stop()
        try:
            self.result = await pvp.duel(self.challenger.id, self.target.id)
            self.state = "result"
        except GameError as e:
            self.state, self.note = "end", f"⚠️ Không thể bắt đầu trận đấu: {e}"
        except Exception:
            self.state, self.note = "end", "❌ Có lỗi khi tính trận đấu."
        self._release()
        self.build()
        await interaction.response.edit_message(view=self)

    async def decline(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.target.id:
            return await interaction.response.send_message("⚠️ Chỉ người được thách đấu mới có thể từ chối.", ephemeral=True)
        await self._end(interaction, "end", f"❌ <@{self.target.id}> đã từ chối lời thách đấu.")

    async def cancel(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.challenger.id:
            return await interaction.response.send_message("⚠️ Chỉ người thách đấu mới có thể hủy.", ephemeral=True)
        await self._end(interaction, "end", "🚫 Lời thách đấu đã bị hủy.")

    async def on_timeout(self) -> None:
        if self.done:
            return
        self.state, self.note, self.done = "end", "⌛ Lời thách đấu đã hết hạn.", True
        self._release()
        self.build()
        if self.message:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass


async def send_challenge(bot, me, target, send) -> None:
    """Kiểm tra và gửi lời thách đấu. `send(view)` gửi view và trả về Message (slash, nút hoặc prefix đều dùng được)."""
    if getattr(target, "bot", False):
        raise GameError("Bạn không thể thách đấu bot.")
    if me.id in PENDING or target.id in PENDING:
        raise GameError("Một trong hai người đang có lời thách đấu chưa kết thúc.")
    await pvp.can_challenge(me.id, target.id)
    view = ChallengeView(bot, me, target)
    try:
        view.message = await send(view)
    except Exception:
        view._release()
        raise


@register("pvp")
class PvPView(GameView):
    accent = discord.Colour.red()

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        self.st = await pvp.pvp_stats(self.owner.id)
        self.build()

    def build(self) -> None:
        s = self.st
        c = self.begin()
        self.text(c, f"## 🥊 PvP\n🏅 Elo **{s['rating']}** • Thắng/Thua **{s['wins']}/{s['losses']}** ({s['rate']:.0%})"
                     + (f"\n⏳ Hồi chiêu: **{s['cd']}s**" if s["cd"] else ""))
        self.sep(c)
        self.notice_block(c)
        self.text(c, "Chọn đối thủ bên dưới để gửi lời thách đấu. Đối thủ phải **chấp nhận** trong 60 giây.\n"
                     f"• Cần đạt Luyện Khí và HP ≥ 30%\n• Không cược tiền, chỉ nhận EXP/Elo\n"
                     f"• Mỗi cặp chỉ tính thưởng tối đa {config.PVP_PAIR_LIMIT} trận/24h")
        self.sep(c)

        async def pick(i: discord.Interaction):
            async def send(v):
                await i.response.send_message(view=v)
                return await i.original_response()
            await send_challenge(self.bot, i.user, sel.values[0], send)

        sel = discord.ui.UserSelect(placeholder="Chọn đối thủ…", min_values=1, max_values=1, disabled=self.off)
        sel.callback = pick
        c.add_item(discord.ui.ActionRow(sel))
        c.add_item(discord.ui.ActionRow(self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)


# ----------------------------------------------------------------------------------------------
# Boss
# ----------------------------------------------------------------------------------------------
@register("boss")
class BossView(GameView):
    accent = discord.Colour.dark_red()

    def __init__(self, bot, owner, selected: str | None = None, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.selected = selected or config.WORLD_BOSSES[0]["key"]
        self.result = None

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        self.world = {w["cfg"]["key"]: w for w in await boss.world_status(self.owner.id)}
        self.cds = await boss.normal_cooldowns(self.owner.id)
        self.build()

    def build(self) -> None:
        c = self.begin()
        self.text(c, f"## 👹 Boss\n❤️ **{self.prof.hp:,}/{self.prof.stats.hp:,}** • Lv.{self.prof.level}")
        self.sep(c)
        self.notice_block(c)
        if self.result:
            r = self.result
            if "damage" in r:
                t = (f"💥 Bạn gây **{r['damage']:,}** sát thương!" + (" 🏆 **Bạn đã kết liễu boss!**" if r["killed"] else "")
                     + f"\nTổng đóng góp: **{r['mine']['damage']:,}** ({r['mine']['hits']}/{config.WORLD_BOSS_MAX_HITS} đòn)"
                     + (f"\n🎁 Thưởng: **{r['mine']['reward_money']:,}** {config.MONEY} • **{r['mine']['reward_exp']:,}** EXP" if r["killed"] else ""))
            else:
                t = (("🏆 **Hạ boss thành công!**" if r["won"] else "💀 **Thất bại trước boss.**")
                     + f"\n```\n{log_tail([x.replace('**', '') for x in r['log']], 7)}\n```"
                     + (f"\n🎁 **+{r['exp']:,}** EXP • **+{r['money']:,}** {config.MONEY}" if r["won"] else ""))
            self.text(c, t + f"\n❤️ HP còn **{r['hp']:,}/{r['max_hp']:,}**", 1300)
            self.sep(c)
        wl = []
        for w in self.world.values():
            cfg, b = w["cfg"], w["boss"]
            if b:
                wl.append(f"{cfg['emoji']} **{cfg['name']}** (Lv.{cfg['req']}+) 🌍\n{bar(b['hp_cur'], b['hp_max'], 10, '🟥')} "
                          f"{b['hp_cur']:,}/{b['hp_max']:,} • hết giờ <t:{b['ends_ts']}:R>")
            else:
                wl.append(f"{cfg['emoji']} **{cfg['name']}** 🌍 — hồi sinh <t:{w['respawn']}:R>")
        self.text(c, "### 🌍 Boss thế giới\n" + "\n".join(wl), 1100)
        nl = []
        for b in config.NORMAL_BOSSES:
            cd = self.cds.get(b["key"], 0)
            nl.append(f"{b['emoji']} **{b['name']}** (Lv.{b['req']}+)" + (f" ⏳{cd // 60}p{cd % 60:02d}s" if cd else " ✅"))
        self.text(c, "### 🗡️ Boss thường\n" + "\n".join(nl), 700)
        self.sep(c)
        sel = config.BOSS_BY_KEY[self.selected]
        is_world = sel in config.WORLD_BOSSES
        det = f"### {sel['emoji']} {sel['name']}\n🎯 Kỹ năng: {skills_text(sel['skills'])}\n"
        can = self.prof.level >= sel["req"]
        w = self.world.get(sel["key"]) if is_world else None
        if is_world:
            mn, ex = config.world_boss_pool(sel)
            det += f"🎁 Quỹ thưởng: {mn:,} {config.MONEY} + {ex:,} EXP chia theo đóng góp (tối đa 40%/người)\n"
            if w and w["boss"]:
                det += "🏅 Top sát thương: " + (" • ".join(f"{n}: {d:,}" for n, d in w["top"]) or "chưa có") + "\n"
                if w["me"]:
                    det += f"Bạn: **{w['me'][0]:,}** sát thương • {w['me'][1]}/{config.WORLD_BOSS_MAX_HITS} đòn" + (f" • ⏳{w['cd']}s" if w.get("cd") else "")
        else:
            mn, ex = boss.normal_rewards(sel)
            det += f"🎁 Thưởng: **{mn:,}** {config.MONEY} • **{ex:,}** EXP • hồi chiêu {config.CD['boss'] // 60} phút"
        if not can:
            det += f"\n🔒 Cần đạt **cấp {sel['req']}**"
        self.text(c, det, 900)
        self.sep(c)

        async def pick(i, v):
            self.selected, self.result = v, None
            self.build()
            await i.response.edit_message(view=self)

        async def attack(i):
            async def work():
                self.result = None
                if is_world:
                    if not (w and w["boss"]):
                        raise GameError("Boss này hiện chưa xuất hiện.")
                    self.result = await boss.attack_world(self.owner.id, w["boss"]["id"])
                else:
                    self.result = await boss.fight_normal(self.owner.id, sel["key"])
                return ""
            await self.act(i, work)

        async def refresh(i):
            await self.act(i, self._noop)

        opts = [discord.SelectOption(label=b["name"], value=b["key"], emoji=b["emoji"],
                                     description=("Boss thế giới" if b in config.WORLD_BOSSES else "Boss thường") + f" • Lv.{b['req']}+",
                                     default=b["key"] == self.selected) for b in config.WORLD_BOSSES + config.NORMAL_BOSSES]
        c.add_item(discord.ui.ActionRow(self.select("Chọn boss…", opts, pick)))
        c.add_item(discord.ui.ActionRow(
            self.button("Tấn công" if is_world else "Khiêu chiến", attack, style=B.danger, emoji="⚔️",
                        disabled=not can or (is_world and not (w and w["boss"]))),
            self.button("Làm mới", refresh, emoji="🔄"),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)

    async def _noop(self) -> str:
        return ""
