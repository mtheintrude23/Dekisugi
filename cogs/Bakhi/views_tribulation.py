"""V2 — Giao diện Thiên Kiếp (Components V2): bảng setup, trận lôi kiếp theo sóng và kết quả."""
from __future__ import annotations

import discord

from . import config, cultivation, items, tribulation
from .database import GameError
from .ui import GameView, bar, register

B = discord.ButtonStyle
MAX_LOG_LINES = 7


@register("tribulation")
class TribulationView(GameView):
    """Bảng Cửu Cửu Thiên Kiếp: đột phá qua kiếp + luyện kiếp + vật phẩm hỗ trợ."""

    def __init__(self, bot, owner, notice: str = "", tier: int | None = None):
        super().__init__(bot, owner, notice=notice)
        self.tier = tier
        self.info: dict | None = None

    async def load(self) -> None:
        self.info = await tribulation.setup_info(self.owner.id)
        if self.tier is None:
            self.tier = self.info["base"]
        self.tier = max(1, min(9, self.tier))
        self.build()

    def build(self) -> None:
        info = self.info
        prof = info["prof"]
        c = self.begin()
        self.text(c, "## ⚡ Cửu Cửu Thiên Kiếp\n"
                     f"{config.REALM_EMOJI[prof.realm]} **{prof.label}** • Tầng kiếp chuẩn: **{info['base']}** "
                     f"• Chọn được: **tầng {info['lo']}–{info['hi']}**")
        self.sep(c)
        self.notice_block(c)

        # ----- trạng thái đột phá
        if info["ready"]:
            tier = self.tier
            tier_bonus = max(0, tier - info["base"]) * config.TRI_TIER_BONUS_CHANCE
            chance = min(config.BREAK_MAX, info["chance"] + tier_bonus)
            body = (f"✅ **Đủ điều kiện Đột Phá!** Vượt kiếp để bước vào **{config.REALM_NAMES[prof.realm + 1]}**.\n"
                    f"📊 Tỉ lệ đột phá (tầng {tier}): **{chance:.0%}**"
                    + (f" (gồm +{tier_bonus:.0%} thưởng mạo hiểm)" if tier_bonus else "") + "\n"
                    f"❤️ HP vào kiếp: **{max(prof.hp, int(prof.stats.hp * 0.3)):,}/{prof.stats.hp:,}** "
                    f"(tối thiểu 30% — hãy hồi phục trước khi vượt kiếp)")
            lines = []
            if info["shield"]:
                lines.append(f"🪭 Pháp bảo: **{items.CATALOG[info['shield']].name}** (giảm {info['shield_pct']:.0%} sát thương)")
            else:
                lines.append("▫️ Pháp bảo: chưa có — mua ở **Chợ Thiên Kiếp** để giảm sát thương")
            lines.append(f"{'✅' if info['dan']['hoi_nguyen_dan'] else '▫️'} Hồi Nguyên Đan: **x{info['dan']['hoi_nguyen_dan']}** (hồi 35% HP giữa kiếp)")
            lines.append(f"{'✅' if info['dan']['cuu_chuyen_ho_kiep_dan'] else '▫️'} Cửu Chuyển Hộ Kiếp Đan: **x{info['dan']['cuu_chuyen_ho_kiep_dan']}** (hồi 75% HP)")
            lines.append(f"{'✅' if info['bua'] else '▫️'} Bùa Hộ Mệnh: **x{info['bua']}** (tự cứu khi HP về 0)")
            lines.append(f"{'🛡️' if info['guardian'] else '▫️'} NPC Hộ Pháp: "
                         + ("**đang theo hộ** (giảm 15% sát thương, cứu 1 lần)" if info["guardian"] else "chưa thuê"))
            lines.append(f"{'📜' if info['protect'] else '▫️'} Hộ Đạo Phù: "
                         + ("**có hiệu lực** (vỡ kiếp không mất EXP)" if info["protect"] else "chưa có"))
            if info["pet"] and info["pet_heal"]:
                lines.append(f"🐾 {info['pet']['emoji']} {info['pet']['name']}: hồi **{info['pet_heal']:.0%} HP** mỗi 2 đòn")
            body += "\n" + "\n".join(lines)
        else:
            req = config.exp_req(prof.level)
            body = (f"⛔ **Chưa đủ điều kiện đột phá.**\n"
                    f"📈 EXP {bar(prof.exp, req)} {prof.exp:,}/{req:,}\n"
                    f"-# Vượt kiếp chỉ mở khi đầy EXP ở **tầng cuối cảnh giới**. Tiếp tục tu luyện nhé!")
        self.text(c, body, 1800)
        self.sep(c)

        # ----- luyện kiếp
        pr = (f"🎯 **Luyện Kiếp** — tập vượt kiếp lấy tài nguyên, không đổi cảnh giới.\n"
              f"Kỷ lục vượt: **tầng {info['best_clear']}** • Mở khóa tới: **tầng {info['practice_unlocked']}** "
              f"• Lượt còn hôm nay: **{info['turns_left']}/4**")
        if info["practice_cd"]:
            pr += f" • ⏳ Hồi chiêu: **{info['practice_cd']}s**"
        self.text(c, pr, 900)
        self.sep(c)

        # ----- chọn tầng + nút
        async def pick(i, v):
            self.tier = int(v)
            self.build()
            await i.response.edit_message(view=self)

        async def break_start(i):
            if tribulation.active_battle(self.owner.id):
                raise GameError("Bạn đang trong một lôi kiếp — hãy vượt cho xong đã!")
            b = tribulation.start_battle(self.info, "break", self.tier)
            v = TribBattleView(self.bot, self.owner, b)
            await v.load()
            self.stop()
            await v.run(i)

        async def practice_start(i):
            if tribulation.active_battle(self.owner.id):
                raise GameError("Bạn đang trong một lôi kiếp — hãy vượt cho xong đã!")
            b = tribulation.start_battle(self.info, "practice", self.tier)
            v = TribBattleView(self.bot, self.owner, b)
            await v.load()
            self.stop()
            await v.run(i)

        async def guardian(i):
            from .cultivation import hire_guardian
            await self.act(i, lambda: hire_guardian(self.owner.id))

        opts = []
        for t, name, emoji, waves, dmg, *_ in config.TRIBULATION_TIERS:
            avail = info["ready"] and info["lo"] <= t <= info["hi"]
            opts.append(discord.SelectOption(label=f"Tầng {t} • {name}", value=str(t),
                                             description=f"{min(tribulation.MAX_WAVES, waves)} đòn • ~{dmg:.0%} HP/đòn"
                                                         + ("" if avail else " • ngoài dải cho phép")[:100],
                                             default=t == self.tier))
        c.add_item(discord.ui.ActionRow(self.select("Chọn tầng kiếp…", opts, pick)))
        c.add_item(discord.ui.ActionRow(
            self.button("⚡ Vượt Kiếp (Đột phá)", break_start, style=B.success, emoji="⚡",
                        disabled=not info["ready"] or info["break_cd"] > 0),
            self.button("🎯 Luyện Kiếp", practice_start, style=B.primary, emoji="🎯",
                        disabled=info["turns_left"] <= 0 or info["practice_cd"] > 0),
            self.button("🏪 Chợ Thiên Kiếp", lambda i: self.goto(i, "shop", cat="tribulation"), emoji="🏪"),
            self.button("🛡️ Thuê Hộ Pháp", guardian, emoji="🛡️"),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)


class TribBattleView(GameView):
    """Lôi kiếp tự động: bấm Đột phá/Luyện Kiếp là lôi giáng xuống (tối đa 3 đòn), xong hiện kết quả + nút Quay lại."""

    def __init__(self, bot, owner, battle: tribulation.Battle):
        super().__init__(bot, owner, timeout=300)
        self.b = battle
        self.result: dict | None = None

    async def load(self) -> None:
        self.build()

    def build(self) -> None:
        b = self.b
        c = self.begin()
        if self.result is not None:
            self._build_result(c)
        else:
            trow = config.TRIB_BY_TIER[b.tier]
            self.text(c, f"### {trow[2]} {trow[1]}\n"
                         f"{'⚡ Vượt Kiếp' if b.mode == 'break' else '🎯 Luyện Kiếp'} • Tầng **{b.tier}** • {b.waves_total} đòn\n"
                         f"❤️ {bar(b.hp, b.max_hp, 10, '🟥')} **{max(0, b.hp):,}/{b.max_hp:,}**\n"
                         f"⏳ Lôi kiếp đang giáng xuống…")
        self.finish(c)

    def _build_result(self, c: discord.ui.Container) -> None:
        b, r = self.b, self.result
        trow = config.TRIB_BY_TIER[b.tier]
        if "error" in r:
            txt = f"## ⚠️ Lôi kiếp gián đoạn\n{r['error']}"
        elif b.mode == "practice":
            if r["won"]:
                txt = (f"## 🌈 Luyện Kiếp tầng {b.tier} — THÀNH CÔNG!\n"
                       f"💰 +**{r['money']:,}** {config.MONEY} • 📈 +**{r['exp']:,}** EXP")
                if r.get("drops"):
                    txt += "\n🎁 Rơi: " + ", ".join(r["drops"])
            else:
                txt = (f"## ☠️ Luyện Kiếp tầng {b.tier} — THẤT BẠI\n"
                       f"Mất **{config.TRI_PRACTICE_HP_LOSS:.0%}** HP. Không sao, luyện tiếp cho cứng cáp!")
        elif r.get("ok"):
            txt = (f"## 🌠 ĐỘT PHÁ THÀNH CÔNG! ({r['chance']:.0%})\n"
                   f"⚡ Vượt **{trow[1]}** ({b.wave}/{b.waves_total} đòn) — bạn bước vào **{r['label']}**!\n"
                   f"💰 +**{r['money']:,}** {config.MONEY}")
            if r.get("drops"):
                txt += "\n🎁 Rơi: " + ", ".join(r["drops"])
            if r.get("tier_bonus"):
                txt += f"\n🎯 Thưởng mạo hiểm: +{r['tier_bonus']:.0%} tỉ lệ đột phá"
        else:
            reason = "Vượt kiếp thành công nhưng đột phá vẫn thất bại!" if b.won else "Gục ngã dưới lôi kiếp!"
            txt = (f"## 💥 ĐỘT PHÁ THẤT BẠI ({r['chance']:.0%})\n{reason}\n{r['loss_txt']}\n"
                   f"-# Mỗi lần thất bại cộng điểm thương — lần sau tỉ lệ sẽ cao hơn.")
        self.text(c, txt, 1700)
        self.sep(c)
        self.text(c, "\n".join(b.log[-MAX_LOG_LINES:]), 1200)
        self.sep(c)
        c.add_item(discord.ui.ActionRow(
            self.button("Quay lại", lambda i: self.goto(i, "tribulation"), style=B.primary, emoji="⬅️")))

    async def run(self, i: discord.Interaction) -> None:
        """Giáng toàn bộ lôi kiếp, kết toán một lần rồi hiện kết quả."""
        b = self.b
        self.busy = True
        self.build()
        await i.response.edit_message(view=self)
        self.message = i.message
        tribulation.run_all(b)
        try:
            self.result = await tribulation.finish(b)
        except GameError as e:
            self.result = {"error": str(e)}
        except Exception:
            self.result = {"error": "Có lỗi khi kết kiếp, liên hệ admin nếu bị mất vật phẩm."}
        finally:
            tribulation.ACTIVE.pop(b.uid, None)
        self.busy = False
        self.build()
        await i.edit_original_response(view=self)

    async def on_timeout(self) -> None:
        self.expired = True
        tribulation.ACTIVE.pop(self.b.uid, None)
        try:
            self.build()
            if self.message:
                await self.message.edit(view=self)
        except Exception:
            pass
