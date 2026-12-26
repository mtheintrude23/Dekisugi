"""Nhiệm vụ / thành tựu, bảng xếp hạng, lịch sử."""
from __future__ import annotations

import discord

from . import config, progression, quests
from .database import GameError
from .players import require_profile
from .ui import GameView, bar, paginate, register, vn_time

B = discord.ButtonStyle
TABS = {"daily": ("📜 Nhiệm vụ hằng ngày", "📜"), "long": ("🎯 Nhiệm vụ dài hạn", "🎯"), "ach": ("🏅 Thành tựu", "🏅")}


@register("quests")
class QuestView(GameView):
    PER_PAGE = 6

    def __init__(self, bot, owner, tab: str = "daily", page: int = 0, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.tab, self.page = tab, page

    async def load(self) -> None:
        self.prof = await require_profile(self.owner.id)
        uid = self.owner.id
        if self.tab == "ach":
            self.rows = await quests.list_achievements(uid)
        else:
            self.rows = await quests.list_quests(uid, self.tab)
        self.build()

    def build(self) -> None:
        rows, self.page, pages = paginate(self.rows, self.page, self.PER_PAGE)
        c = self.begin()
        self.text(c, f"## {TABS[self.tab][0]}\nTrang {self.page + 1}/{pages}"
                     + (" • làm mới lúc 0h (giờ VN)" if self.tab == "daily" else ""))
        self.sep(c)
        self.notice_block(c)
        lines = []
        for r in rows:
            mark = "✅" if r["claimed"] else ("🎁" if r["done"] else "⬜")
            reward = f"+{r['money']:,} {config.MONEY}" + (f" • +{r['exp']:,} EXP" if r.get("exp") else "")
            lines.append(f"{mark} **{r['title']}**" + (f" — {r['desc']}" if r.get("desc") else "")
                         + f"\n{bar(r['progress'], r['goal'], 8)} {r['progress']:,}/{r['goal']:,} • {reward}")
        self.text(c, "\n".join(lines) or "Không có dữ liệu.")
        self.sep(c)
        claimable = [r for r in self.rows if r["done"] and not r["claimed"]]
        uid = self.owner.id

        async def claim(i, v):
            await self.act(i, lambda: quests.claim(uid, [v]))

        async def claim_all(i):
            await self.act(i, lambda: quests.claim(uid, [r["id"] for r in claimable]))

        async def tab(i, v):
            await self.goto(i, "quests", tab=v)

        async def prev(i):
            self.page -= 1
            self.build()
            await i.response.edit_message(view=self)

        async def nxt(i):
            self.page += 1
            self.build()
            await i.response.edit_message(view=self)

        topts = [discord.SelectOption(label=v[0][2:].strip(), value=k, emoji=v[1], default=k == self.tab) for k, v in TABS.items()]
        c.add_item(discord.ui.ActionRow(self.select("Chọn loại…", topts, tab)))
        if claimable:
            copts = [discord.SelectOption(label=r["title"][:100], value=r["id"], emoji="🎁",
                                          description=f"+{r['money']:,} tiền"[:100]) for r in claimable[:25]]
            c.add_item(discord.ui.ActionRow(self.select("🎁 Nhận thưởng…", copts, claim)))
        c.add_item(discord.ui.ActionRow(
            self.button("Trước", prev, emoji="◀️", disabled=self.page <= 0),
            self.button("Sau", nxt, emoji="▶️", disabled=self.page >= pages - 1),
            self.button(f"Nhận tất cả ({len(claimable)})", claim_all, style=B.success, emoji="🎁", disabled=not claimable),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)


@register("top")
class TopView(GameView):
    def __init__(self, bot, owner, kind: str = "level", notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.kind = kind

    async def load(self) -> None:
        self.rows, self.foot = await progression.leaderboard(self.kind, self.owner.id)
        self.build()

    def build(self) -> None:
        c = self.begin()
        self.text(c, f"## 🏆 Bảng xếp hạng — {progression.BOARDS[self.kind][0]}")
        self.sep(c)
        medals = ["🥇", "🥈", "🥉"]
        lines = [f"{medals[i] if i < 3 else f'`#{i + 1}`'} **{discord.utils.escape_markdown(n)[:32]}** — {v}"
                 for i, (_u, n, v) in enumerate(self.rows)]
        self.text(c, "\n".join(lines) or "Chưa có ai trên bảng xếp hạng.")
        if self.foot:
            self.text(c, f"-# {self.foot}")
        self.sep(c)

        async def pick(i, v):
            await self.goto(i, "top", kind=v)

        async def refresh(i):
            await self.act(i, self._noop)

        opts = [discord.SelectOption(label=v[0][2:].strip(), value=k, emoji=v[0][0], default=k == self.kind)
                for k, v in progression.BOARDS.items()]
        c.add_item(discord.ui.ActionRow(self.select("Chọn bảng…", opts, pick)))
        c.add_item(discord.ui.ActionRow(self.button("Làm mới", refresh, emoji="🔄"),
                                        self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)

    async def _noop(self) -> str:
        return ""


@register("history")
class HistoryView(GameView):
    PER_PAGE = 8

    def __init__(self, bot, owner, tab: str = "wallet", page: int = 0, notice: str = ""):
        super().__init__(bot, owner, notice=notice)
        self.tab, self.page = tab, max(0, page)

    async def load(self) -> None:
        uid = self.owner.id
        await require_profile(uid)
        fn = progression.wallet_history if self.tab == "wallet" else progression.battle_history
        self.pages = 1
        rows, total = await fn(uid, self.PER_PAGE, self.page * self.PER_PAGE)
        self.pages = max(1, -(-total // self.PER_PAGE))
        if self.page >= self.pages:
            self.page = self.pages - 1
            rows, total = await fn(uid, self.PER_PAGE, self.page * self.PER_PAGE)
        self.rows, self.total = rows, total
        self.build()

    def build(self) -> None:
        c = self.begin()
        title = "💰 Giao dịch ví" if self.tab == "wallet" else "⚔️ Lịch sử trận đấu"
        self.text(c, f"## 🧾 Lịch sử — {title}\n{self.total:,} mục • Trang {self.page + 1}/{self.pages}")
        self.sep(c)
        lines = []
        if self.tab == "wallet":
            for d, b, reason, ts in self.rows:
                lines.append(f"`{vn_time(ts)}` {'🟢' if d > 0 else '🔴'} **{d:+,}** → {b:,} • {reason[:70]}")
        else:
            icon = {"pve": "🐺", "pvp": "🥊", "boss": "👹", "wboss": "🌍", "tribulation": "⚡", "tower": "🗼"}
            res = {"win": "🏆 Thắng", "lose": "💀 Thua", "hit": "💥 Đánh"}
            for r in self.rows:
                gain = (f" +{r['exp']:,} EXP" if r["exp"] else "") + (f" +{r['money']:,}{config.MONEY}" if r["money"] else "")
                lines.append(f"`{vn_time(r['ts'])}` {icon.get(r['kind'], '⚔️')} {discord.utils.escape_markdown(r['target'])[:40]} • "
                             f"{res.get(r['result'], r['result'])}{gain}")
        self.text(c, "\n".join(lines) or "Chưa có dữ liệu.")
        self.sep(c)

        async def tab(i, v):
            await self.goto(i, "history", tab=v)

        async def prev(i):
            self.page -= 1
            await self.act(i, self._noop)

        async def nxt(i):
            self.page += 1
            await self.act(i, self._noop)

        opts = [discord.SelectOption(label="Giao dịch ví", value="wallet", emoji="💰", default=self.tab == "wallet"),
                discord.SelectOption(label="Trận đấu", value="battle", emoji="⚔️", default=self.tab == "battle")]
        c.add_item(discord.ui.ActionRow(self.select("Chọn loại lịch sử…", opts, tab)))
        c.add_item(discord.ui.ActionRow(
            self.button("Trước", prev, emoji="◀️", disabled=self.page <= 0),
            self.button("Sau", nxt, emoji="▶️", disabled=self.page >= self.pages - 1),
            self.button("Quay lại", lambda i: self.goto(i, "main"), emoji="⬅️")))
        self.finish(c)

    async def _noop(self) -> str:
        return ""
