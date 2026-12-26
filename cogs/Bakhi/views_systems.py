"""V2 — Panels Components V2 cho các hệ thống: Linh Thú, Bế Quan, Bí Cảnh, Tháp Vô Tận,
Tông Môn, Truyền Thừa, Động Phủ, Ma Tôn."""
from __future__ import annotations

import discord

from . import config, items, systems
from .database import GameError
from .players import require_profile
from .ui import GameView, QtyModal, economy_balance, register

B = discord.ButtonStyle


# ----------------------------------------------------------------------------------------------
# Linh Thú
# ----------------------------------------------------------------------------------------------
@register("pet")
class PetView(GameView):
    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        self.balance = await economy_balance(self.owner.id)
        from .database import connect, one
        async with connect() as db:
            self.pet = await systems.pet_row(db, self.owner.id)
            self.inv = {r["item_id"]: r["qty"] for r in await (await db.execute(
                "SELECT item_id, qty FROM game_inventory WHERE user_id=?", (self.owner.id,))).fetchall()}
        self.build()

    def build(self) -> None:
        c = self.begin()
        self.text(c, f"## 🐉 Linh Thú\n{config.MONEY} Số dư: **{self.balance:,}** • 🍎 Linh Quả: "
                     f"**{self.inv.get('linh_qua', 0)}** • 🍀 Tiên Lộ: **{self.inv.get('tien_lo', 0)}**")
        self.sep(c)
        self.notice_block(c)
        if self.pet:
            self.text(c, systems.pet_text(self.pet), 1200)
        else:
            self.text(c, "🐾 Bạn chưa có Linh Thú. **Thu phục** lần đầu **miễn phí**!\n"
                         "Linh Thú có kỹ năng: Trợ Tu (+EXP), Sát Thú (+thưởng hạ quái), "
                         "Trợ Đạo (+tỉ lệ đột phá), Hộ Mệnh (hồi HP trong lôi kiếp).")
        self.sep(c)
        uid = self.owner.id

        async def tame(i):
            await self.act(i, lambda: systems.pet_tame(uid))

        async def feed(i):
            have = self.inv.get("linh_qua", 0)
            if have <= 0:
                raise GameError("Bạn không có Linh Quả — mua ở Shop (mục Chợ Thiên Kiếp).")

            async def after(inter, qty):
                self.notice = "⏳ Đang bồi dưỡng…"
                self.build()
                await inter.response.edit_message(view=self)
                try:
                    self.notice = await systems.pet_feed(uid, qty)
                except GameError as e:
                    self.notice = f"⚠️ {e}"
                await self.load()
                await inter.edit_original_response(view=self)
            await i.response.send_modal(QtyModal("Bồi dưỡng Linh Thú", "Số Linh Quả", after, have))

        async def evolve(i):
            await self.act(i, lambda: systems.pet_evolve(uid))

        c.add_item(discord.ui.ActionRow(
            self.button("🐉 Thu phục", tame, style=B.primary, emoji="🐉"),
            self.button("🍎 Bồi dưỡng", feed, style=B.success, emoji="🍎", disabled=not self.pet),
            self.button("✨ Tiến hóa", evolve, style=B.primary, emoji="✨",
                        disabled=not (self.pet and self.pet["level"] >= config.PET_EVOLVE_LEVEL
                                      and self.pet["stars"] < config.PET_MAX_STARS)),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)


# ----------------------------------------------------------------------------------------------
# Bế Quan
# ----------------------------------------------------------------------------------------------
@register("seclusion")
class SeclusionView(GameView):
    def __init__(self, bot, owner, seconds: int = 3600, incense: bool = False, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.seconds = seconds
        self.incense = incense

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        from .database import connect, one
        async with connect() as db:
            self.row = await one(db, "SELECT * FROM bk_meditation WHERE uid=?", (self.owner.id,))
            self.inv = {r["item_id"]: r["qty"] for r in await (await db.execute(
                "SELECT item_id, qty FROM game_inventory WHERE user_id=?", (self.owner.id,))).fetchall()}
        self.active = bool(self.row and not self.row["claimed"])
        self.build()

    def build(self) -> None:
        import time as _t
        c = self.begin()
        incense_n = self.inv.get("ngung_than_huong", 0)
        head = "## 🧘 Bế Quan\nGửi thân tu luyện — nhận EXP + linh thạch khi xuất quan."
        if self.active:
            left = max(0, self.row["start_ts"] + self.row["seconds"] - int(_t.time()))
            head += (f"\n⏳ **Đang bế quan** — còn **{left // 3600}h{(left % 3600) // 60:02d}p**"
                     f"{' (đủ giờ, có thể xuất quan!)' if left <= 0 else ''}"
                     + (f" • 🕯️ Hương x{self.row['boost']:.0f}" if self.row["boost"] > 1 else ""))
        self.text(c, head)
        self.sep(c)
        self.notice_block(c)
        rate_exp = config.SECLUSION_EXP_PER_HOUR * (self.incense and config.SECLUSION_INCENSE_MULT or 1.0)
        self.text(c, f"📈 Suất EXP: **{rate_exp:.1%}** EXP tầng/giờ • {config.MONEY} "
                     f"**{config.SECLUSION_MONEY_BASE + self.prof.level * config.SECLUSION_MONEY_PER_LEVEL:,}/giờ**\n"
                     f"🕯️ Ngưng Thần Hương: **{incense_n}** nén (x2 EXP) • Rời sớm chỉ nhận **60%**", 900)
        self.sep(c)
        uid = self.owner.id

        async def dur(i, secs):
            self.seconds = secs
            self.build()
            await i.response.edit_message(view=self)

        async def tog_incense(i):
            self.incense = not self.incense
            self.build()
            await i.response.edit_message(view=self)

        async def start(i):
            await self.act(i, lambda: systems.seclusion_start(uid, self.seconds, self.incense))

        async def claim(i):
            await self.act(i, lambda: systems.seclusion_claim(uid))

        row1 = []
        for secs, name, emoji in config.SECLUSION_DURATIONS:
            row1.append(self.button(f"{emoji} {name}", lambda i, s=secs: dur(i, s), emoji=emoji,
                                    style=B.primary if self.seconds == secs else B.secondary, disabled=self.active))
        c.add_item(discord.ui.ActionRow(*row1))
        c.add_item(discord.ui.ActionRow(
            self.button("🧘 Bắt đầu bế quan", start, style=B.success, emoji="🧘", disabled=self.active),
            self.button(f"🕯️ Hương {'bật' if self.incense else 'tắt'} ({incense_n})",
                        tog_incense, emoji="🕯️", disabled=self.active or incense_n <= 0),
            self.button("🚪 Nhận thành quả", claim, style=B.primary, emoji="🚪", disabled=not self.active),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)


# ----------------------------------------------------------------------------------------------
# Bí Cảnh
# ----------------------------------------------------------------------------------------------
@register("realm")
class RealmView(GameView):
    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        from .database import connect
        from .players import daily_count
        import time as _t
        async with connect() as db:
            self.used = await daily_count(db, self.owner.id, "realm", int(_t.time()))
        self.build()

    def build(self) -> None:
        c = self.begin()
        self.text(c, "## 🌀 Bí Cảnh Ngẫu Nhiên\nKhám phá các dị không gian: kho báu, yêu thú, bẫy, "
                     "tiền bối, truyền thừa, dược viên...\n"
                     f"Lượt còn hôm nay: **{max(0, config.REALM_DAILY_TURNS - self.used)}/{config.REALM_DAILY_TURNS}** "
                     f"• Hồi chiêu **{config.REALM_CD}s** giữa 2 lượt")
        self.sep(c)
        self.notice_block(c)
        self.text(c, "🎁 Sự kiện có thể gặp:\n"
                     "• 💰 **Kho báu** — linh thạch + EXP, may mắn rơi Rương Bạc\n"
                     "• 👹 **Yêu thú canh giữ** — chiến đấu thật, thắng được thưởng lớn\n"
                     "• 🪤 **Cấm chế cổ** — mất chút HP\n"
                     "• 📜 **Tàn hồn tiền bối** — +50% EXP tu luyện trong 1 giờ\n"
                     "• 🌠 **Truyền thừa** — EXP khổng lồ, có thể nhận Kiếp Vân Tinh\n"
                     "• 🌿 **Dược viên** — hồi 50% HP", 1300)
        self.sep(c)
        uid = self.owner.id

        async def explore(i):
            async def work():
                out = await systems.realm_explore(uid)
                txt = "\n".join(out["lines"])
                if out["drops"]:
                    txt += "\n🎁 Nhận thêm: " + ", ".join(out["drops"])
                if out["buff"]:
                    txt += f"\n✨ {out['buff']}"
                txt += f"\n-# Lượt còn hôm nay: {out['turns_left']}/{config.REALM_DAILY_TURNS}"
                return txt
            await self.act(i, work)

        c.add_item(discord.ui.ActionRow(
            self.button("🌀 Khám phá", explore, style=B.success, emoji="🌀",
                        disabled=self.used >= config.REALM_DAILY_TURNS),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)


# ----------------------------------------------------------------------------------------------
# Tháp Vô Tận
# ----------------------------------------------------------------------------------------------
@register("tower")
class TowerView(GameView):
    async def load(self) -> None:
        self.info = await systems.tower_info(self.owner.id)
        self.build()

    def build(self) -> None:
        info = self.info
        c = self.begin()
        nxt = info["floor"] + 1
        boss = nxt % config.TOWER_BOSS_EVERY == 0
        self.text(c, f"## 🗼 Tháp Vô Tận\nBạn đang ở tầng **{info['floor']}** • Kỷ lục: **tầng {info['best']}**\n"
                     f"Tuần này: **{info['week']}** • Thưởng tuần: "
                     + ("✅ đã nhận" if info["claimed_week"] == info["week"] else
                        ("🎁 có thể nhận!" if info["can_claim"] else f"cần đạt tầng 5 (hiện {info['best']})")))
        self.sep(c)
        self.notice_block(c)
        self.text(c, (f"⚔️ Tầng kế tiếp: **{nxt}**" + (" — 👹 **BOSS TẦNG!** Thưởng x2.5, có rơi bảo vật" if boss else "")
                      + f"\n💰 Thưởng dự kiến: **{config.tower_money(nxt, boss):,}** {config.MONEY} • "
                        f"📈 +{config.tower_exp(info['prof'].level, nxt, boss):,} EXP\n"
                      f"-# Quái tháp mạnh dần theo tầng ({config.tower_ref_level(nxt)}) — mỗi 10 tầng có Boss.") if info["floor"] < 999 else "Bạn đã chạm đỉnh tháp!", 900)
        if info["top"]:
            medals = ["🥇", "🥈", "🥉"]
            tops = "\n".join(f"{medals[i] if i < 3 else f'`#{i + 1}`'} {r['name'] or r['uid']} — tầng **{r['floor']}**"
                             for i, r in enumerate(info["top"]))
            self.text(c, f"🏆 **Top 10 Tháp**\n{tops}", 1000)
        self.sep(c)
        uid = self.owner.id

        async def climb(i):
            async def work():
                out = await systems.tower_climb(uid)
                icon = "🏆" if out["won"] else "💀"
                txt = f"{icon} Tầng **{out['floor']}** — {out['emoji']} {out['name']}: " + \
                      ("**VƯỢT QUA!**" if out["won"] else "**THẤT BẠI** (nghỉ 10 phút)")
                if out["won"]:
                    txt += f"\n💰 +{out['money']:,} {config.MONEY} • 📈 +{out['exp']:,} EXP"
                    if out["drops"]:
                        txt += "\n🎁 Rơi: " + ", ".join(out["drops"])
                txt += "\n-# " + " | ".join(x.replace("*", "") for x in out["log"][-2:])
                return txt
            await self.act(i, work)

        async def weekly(i):
            await self.act(i, lambda: systems.tower_weekly(uid))

        c.add_item(discord.ui.ActionRow(
            self.button(f"⚔️ Leo tầng {nxt}", climb, style=B.danger, emoji="⚔️", disabled=info["cd"] > 0),
            self.button("🎁 Thưởng tuần", weekly, style=B.success, emoji="🎁", disabled=not info["can_claim"]),
            self.button("Làm mới", lambda i: self.act(i, self._noop), emoji="🔄"),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)

    async def _noop(self) -> str:
        return ""


# ----------------------------------------------------------------------------------------------
# Tông Môn
# ----------------------------------------------------------------------------------------------
class SectNameModal(discord.ui.Modal):
    def __init__(self, callback):
        super().__init__(title="Lập Tông Môn", timeout=120)
        self.cb = callback
        self.name = discord.ui.TextInput(label="Tên Tông Môn", placeholder="Ví dụ: Tông Bá Khí", max_length=40, required=True)
        self.add_item(self.name)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cb(interaction, str(self.name.value))

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        msg = f"⚠️ {error}" if isinstance(error, GameError) else "❌ Có lỗi xảy ra."
        await interaction.response.send_message(msg, ephemeral=True)


@register("sect")
class SectView(GameView):
    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        self.text_info = await systems.sect_info(self.owner.id)
        self.balance = await economy_balance(self.owner.id)
        self.build()

    def build(self) -> None:
        c = self.begin()
        self.text(c, self.text_info, 1500)
        self.sep(c)
        self.notice_block(c)
        uid = self.owner.id
        in_sect = "Bạn chưa thuộc" not in self.text_info

        async def create(i):
            async def cb(inter, name):
                self.notice = "⏳ Đang lập tông…"
                self.build()
                await inter.response.edit_message(view=self)
                try:
                    self.notice = await systems.sect_create(uid, name)
                except GameError as e:
                    self.notice = f"⚠️ {e}"
                await self.load()
                await inter.edit_original_response(view=self)
            await i.response.send_modal(SectNameModal(cb))

        async def contribute(i):
            async def after(inter, amount):
                self.notice = "⏳ Đang góp quỹ…"
                self.build()
                await inter.response.edit_message(view=self)
                try:
                    self.notice = await systems.sect_contribute(uid, amount)
                except GameError as e:
                    self.notice = f"⚠️ {e}"
                await self.load()
                await inter.edit_original_response(view=self)
            await i.response.send_modal(QtyModal("Góp quỹ Tông Môn", f"Số tiền (≥{config.SECT_CONTRIB_MIN:,})",
                                                 after, max(self.balance, config.SECT_CONTRIB_MIN)))

        c.add_item(discord.ui.ActionRow(
            self.button("🏯 Lập Tông Môn", create, style=B.success, emoji="🏯", disabled=in_sect),
            self.button("💰 Góp quỹ", contribute, style=B.primary, emoji="💰", disabled=not in_sect),
            self.button("Làm mới", lambda i: self.act(i, self._noop), emoji="🔄"),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)

    async def _noop(self) -> str:
        return ""


# ----------------------------------------------------------------------------------------------
# Truyền Thừa
# ----------------------------------------------------------------------------------------------
@register("inherit")
class InheritView(GameView):
    async def load(self) -> None:
        self.cur = await systems.inheritance_row(self.owner.id)
        await require_profile(self.owner.id)
        self.build()

    def build(self) -> None:
        c = self.begin()
        cur_name = systems.INHERITANCES[self.cur[0]][0] if self.cur else None
        self.text(c, "## 📜 Truyền Thừa\nChọn một con đường đạo — **không thể đổi** sau khi chọn.\n"
                     f"Mỗi đường: +**{config.INHERITANCE_EXP:.0%}** EXP tu luyện, +**{config.INHERITANCE_BREAK:.0%}** tỉ lệ đột phá.\n"
                     + (f"✅ Bạn đang theo: **{cur_name}**" if cur_name else "❓ Bạn chưa chọn đường nào."))
        self.sep(c)
        self.notice_block(c)
        uid = self.owner.id
        descs = {"kiem": "Kiếm xuất như long, nhất kiếm phá vạn pháp.",
                 "the": "Luyện thể thành thánh, kim cương bất hoại.",
                 "ma": "Đạo tâm chủ sát, mạnh nhanh nhưng hiểm.",
                 "khonggian": "Di chuyển hư không, khó lường.",
                 "dan": "Trăm đan thành đạo, trường sinh bất tử."}
        row = []
        for key, (name, _p) in systems.INHERITANCES.items():
            emoji = {"kiem": "⚔️", "the": "🥊", "ma": "😈", "khonggian": "🌀", "dan": "⚗️"}[key]

            async def pick(i, k=key):
                await self.act(i, lambda: systems.inherit_pick(uid, k))
            row.append(self.button(name, pick, emoji=emoji, style=B.primary if self.cur and self.cur[0] == key else B.secondary,
                                   disabled=bool(self.cur)))
        c.add_item(discord.ui.ActionRow(*row))
        c.add_item(discord.ui.ActionRow(
            self.button("Làm mới", lambda i: self.act(i, self._noop), emoji="🔄"),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)

    async def _noop(self) -> str:
        return ""


# ----------------------------------------------------------------------------------------------
# Động Phủ
# ----------------------------------------------------------------------------------------------
@register("cave")
class CaveView(GameView):
    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        from .database import connect, one
        async with connect() as db:
            self.row = await one(db, "SELECT * FROM bk_caves WHERE uid=?", (self.owner.id,))
            self.balance = await economy_balance(self.owner.id)
        self.build()

    def build(self) -> None:
        c = self.begin()
        if self.row:
            import time as _t
            hours = max(0.0, (_t.time() - self.row["last_claim"]) / 3600)
            ready = hours >= config.CAVE_CLAIM_CD / 3600
            upgrade_cost = config.CAVE_UPGRADE_BASE * self.row["level"]
            self.text(c, f"## 🏡 Động Phủ\n**Cấp {self.row['level']}** • Sản lượng "
                         f"**{config.CAVE_MONEY_PER_HOUR * self.row['level']:,}** {config.MONEY}/giờ\n"
                         f"⏳ Linh khí tích được: **{min(config.CAVE_MAX_HOURS, hours):.1f}h** "
                         + ("— đã có thể thu hoạch!" if ready else f"— cần đủ {config.CAVE_CLAIM_CD // 3600}h")
                         + f"\n🔨 Nâng cấp lên cấp {self.row['level'] + 1}: **{upgrade_cost:,}** {config.MONEY}")
        else:
            self.text(c, "## 🏡 Động Phủ\nBạn chưa khai phá động phủ. Khai phá miễn phí để bắt đầu "
                         "tự sinh linh thạch theo thời gian!")
        self.sep(c)
        self.notice_block(c)
        uid = self.owner.id
        has = self.row is not None

        async def open_cave(i):
            await self.act(i, lambda: systems.cave_open(uid))

        async def upgrade(i):
            await self.act(i, lambda: systems.cave_upgrade(uid))

        async def claim(i):
            await self.act(i, lambda: systems.cave_claim(uid))

        c.add_item(discord.ui.ActionRow(
            self.button("🏡 Khai phá", open_cave, style=B.success, emoji="🏡", disabled=has),
            self.button("🔨 Nâng cấp", upgrade, style=B.primary, emoji="🔨",
                        disabled=not has or self.balance < (config.CAVE_UPGRADE_BASE * self.row["level"] if self.row else 0)
                        or (self.row and self.row["level"] >= 20)),
            self.button("🌿 Thu hoạch", claim, style=B.success, emoji="🌿", disabled=not has),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)


# ----------------------------------------------------------------------------------------------
# Ma Tôn
# ----------------------------------------------------------------------------------------------
@register("demon")
class DemonView(GameView):
    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        from .database import connect, one
        from .players import daily_count
        import time as _t
        now = int(_t.time())
        async with connect() as db:
            self.row = await one(db, "SELECT * FROM bk_demon_damage WHERE uid=?", (self.owner.id,))
            self.used = await daily_count(db, self.owner.id, "demon", now)
            top = await (await db.execute(
                "SELECT d.uid, d.damage, p.name FROM bk_demon_damage d LEFT JOIN game_players p ON p.user_id=d.uid "
                "WHERE d.season=? ORDER BY d.damage DESC LIMIT 5",
                (_t.strftime("%Y-%m-%d", _t.gmtime(now)),))).fetchall()
        self.today_hits = max(0, config.DEMON_DAILY_HITS - self.used)
        self.top = [dict(r) for r in top]
        self.build()

    def build(self) -> None:
        import time as _t
        c = self.begin()
        dmg = self.row["damage"] if self.row and self.row["season"] == _t.strftime("%Y-%m-%d", _t.gmtime()) else 0
        self.text(c, "## 👑 Ma Tôn Giáng Thế\nMa Tôn xuất hiện mỗi ngày — cả server cùng góp sát thương!\n"
                     f"Hôm nay bạn gây: **{dmg:,}** sát thương • Đòn còn lại: **{self.today_hits}/{config.DEMON_DAILY_HITS}**\n"
                     f"💥 Mỗi đòn: ~ATK x5–12, nhận **ATK x{config.DEMON_MONEY_PER_ATK}** {config.MONEY}")
        self.sep(c)
        self.notice_block(c)
        if self.top:
            medals = ["🥇", "🥈", "🥉"]
            lines = "\n".join(f"{medals[i] if i < 3 else f'`#{i + 1}`'} {r['name'] or r['uid']} — {r['damage']:,} sát thương"
                              for i, r in enumerate(self.top))
            self.text(c, f"🏆 **Top sát thương hôm nay**\n{lines}", 800)
        self.sep(c)
        uid = self.owner.id

        async def hit(i):
            await self.act(i, lambda: systems.demon_hit(uid))

        c.add_item(discord.ui.ActionRow(
            self.button("👑 Chém Ma Tôn", hit, style=B.danger, emoji="👑", disabled=self.today_hits <= 0),
            self.button("Làm mới", lambda i: self.act(i, self._noop), emoji="🔄"),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)

    async def _noop(self) -> str:
        return ""
