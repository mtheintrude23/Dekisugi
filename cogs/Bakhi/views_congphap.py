"""Giao diện Công Pháp (Components V2): điểm chiến đấu, roll, trang bị."""
from __future__ import annotations

import discord

from . import congphap
from .database import GameError
from .ui import GameView, register

B = discord.ButtonStyle


@register("congphap")
class CongPhapView(GameView):
    async def load(self) -> None:
        self.st = await congphap.get_state(self.owner.id)
        self.build()

    def build(self) -> None:
        st = self.st
        c = self.begin()
        eq = st["equipped"]
        pity_left = max(0, congphap.PITY_T4 - st["pity"])
        self.text(c, f"## 📖 Công Pháp\n⚔️ Điểm chiến đấu: **{st['points']:,}** • 🎲 Đã roll: **{st['rolls']:,}** "
                     f"• Bảo đảm Thiên Phẩm sau: **{pity_left}** lần\n"
                     f"-# Giết quái để nhận điểm (Thường +3, Hiếm +8, Tinh Anh +20, Thủ Lĩnh +50, cộng thêm theo khu vực). "
                     f"Mỗi lần roll tốn **{congphap.ROLL_COST}** điểm.")
        self.sep(c)
        self.notice_block(c)
        if eq and eq in st["owned"]:
            self.text(c, "**Đang trang bị:**\n" + congphap.art_text(eq, st["owned"][eq]), 700)
        else:
            self.text(c, "Bạn chưa có công pháp nào. Hãy giết quái tích điểm rồi **Roll**!")
        self.sep(c)
        rates = " • ".join(f"{congphap.TIER_EMOJI[t]} {congphap.TIER_NAMES[t]} {w:g}%" for t, w in congphap.TIER_RATES)
        owned = [f"{congphap.art_label(a, st['owned'][a])}" for a in st["order"]]
        self.text(c, f"**Kho công pháp ({len(owned)}/{len(congphap.ARTS)}):**\n" + ("\n".join(owned) if owned else "—")
                  + f"\n-# Tỉ lệ: {rates}\n-# Roll trùng = tăng cấp (tối đa {congphap.MAX_ART_LEVEL}, +12%/cấp).", 1500)
        self.sep(c)
        uid = self.owner.id

        async def do_roll(i, n):
            await self.act(i, lambda: self._roll(uid, n))

        async def pick(i, v):
            await self.act(i, lambda: congphap.equip(uid, v))

        if st["order"]:
            opts = [discord.SelectOption(label=f"{congphap.ARTS[a][0]} (Cấp {st['owned'][a]})"[:100], value=a,
                                         description=f"{congphap.TIER_NAMES[congphap.ARTS[a][2]]} • hồi chiêu {congphap.ARTS[a][3]} lượt",
                                         default=a == eq) for a in st["order"][:25]]
            c.add_item(discord.ui.ActionRow(self.select("Chọn công pháp để trang bị…", opts, pick)))
        c.add_item(discord.ui.ActionRow(
            self.button(f"Roll x1 ({congphap.ROLL_COST})", lambda i: do_roll(i, 1), style=B.primary, emoji="🎲",
                        disabled=st["points"] < congphap.ROLL_COST),
            self.button(f"Roll x10 ({congphap.ROLL_COST * 10})", lambda i: do_roll(i, 10), style=B.success, emoji="🎰",
                        disabled=st["points"] < congphap.ROLL_COST * 10),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)

    async def _roll(self, uid: int, n: int) -> str:
        return congphap.roll_text(await congphap.roll(uid, n))
