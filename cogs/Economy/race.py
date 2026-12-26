import asyncio
import json
import os
import random
import time
import traceback

import discord
from discord.ext import commands

from wallet import Wallet

# ================= CẤU HÌNH =================
MAX_BET = 1000                 # cược tối đa ở chế độ solo (/race)
MIN_BET = 1
STAKES = (200, 500, 1000)      # các mức cược ghép trận (/races)
TRACK_LENGTH = 40              # số ô phải chạy để về đích
WIN_MULT = 3                   # thắng nhận về cược x3
TICK_SECONDS = 2.5             # mỗi vòng đua cách nhau bao lâu
MATCH_SIZE = 3                 # số người mỗi trận ghép
MATCH_TIMEOUT = 300            # chờ ghép trận tối đa (giây) rồi hoàn tiền
PICK_SECONDS = 10              # thời gian chọn thú ở chế độ ghép trận

PENDING_RACE_FILE = "/home/container/pending_race_bets.json"  # cược đang treo -> hoàn nếu bot sập

BLUE = 0x3498DB
GREEN = 0x2ECC71
GOLD = 0xF1C40F
RED = 0xE74C3C
PINK = 0xFF00FF
CYAN = 0x00B0F4

ANIMALS = {
    "Rùa": "🐢", "Thỏ": "🐇", "Đại bàng": "🦅", "Chó": "🐕", "Mèo": "🐈",
    "Gà": "🐓", "Cáo": "🦊", "Khỉ": "🐒", "Heo": "🐖", "Ngựa": "🐎",
    "Sói": "🐺", "Gấu": "🐻", "Chim cánh cụt": "🐧", "Ếch": "🐸", "Chuột": "🐁",
    "Hổ": "🐅", "Rồng": "🐉",
}

RACE_EVENTS = [
    ("Tăng tốc 🚀", 2),
    ("Trượt chân 😵", -1),
    ("Vấp ngã 💥", -2),
    ("Ngủ gật 😴", 0),
    ("Khựng lag 📶", 0),
    ("Bật tốc lực ⚡", 3),
    ("Đi bộ chill 😎", 1),
    ("Bị fan chặn đường 📸", -1),
    ("Hack map 💻", 4),
]


# ================= TIỆN ÍCH =================
def parse_amount(text: str) -> int | None:
    t = text.strip().lower().replace(",", "").replace(" ", "")
    mult = 1
    if t.endswith("k"):
        mult, t = 1_000, t[:-1]
    elif t.endswith("m"):
        mult, t = 1_000_000, t[:-1]
    return int(t) * mult if t.isdigit() else None


def _load_pending() -> dict[str, int]:
    if not os.path.exists(PENDING_RACE_FILE):
        return {}
    try:
        with open(PENDING_RACE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        traceback.print_exc()
        return {}


def _save_pending(data: dict[str, int]) -> None:
    try:
        with open(PENDING_RACE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        print("Lỗi lưu file pending_race_bets.json:")
        traceback.print_exc()


def pending_add(uid: int, bet: int) -> None:
    data = _load_pending()
    data[str(uid)] = bet
    _save_pending(data)


def pending_pop(uid: int) -> int:
    """Lấy & xoá cược treo của user (0 nếu không có). Dùng để hoàn/tất toán đúng 1 lần."""
    data = _load_pending()
    bet = int(data.pop(str(uid), 0))
    _save_pending(data)
    return bet


async def refund(uid: int, reason: str) -> int:
    """Hoàn cược đang treo (idempotent - gọi nhiều lần cũng chỉ hoàn 1 lần)."""
    bet = pending_pop(uid)
    if bet > 0:
        try:
            await Wallet.give(uid, bet, reason)
        except Exception:
            traceback.print_exc()
            pending_add(uid, bet)  # hoàn lỗi -> giữ lại để lần khởi động sau hoàn tiếp
            return 0
    return bet


def bar(pos: int) -> str:
    pos = max(0, min(pos, TRACK_LENGTH))
    return "█" * pos + "░" * (TRACK_LENGTH - pos)


# ================= ĐỘNG CƠ CUỘC ĐUA =================
def new_racer(name: str, tag: str = "", user: discord.abc.User | None = None) -> dict:
    return {"name": name, "icon": ANIMALS[name], "pos": 0, "tag": tag, "user": user}


def play_round(racers: list[dict]) -> tuple[list[str], dict | None]:
    """Chạy 1 vòng: mỗi thú nhận 2/2/1 sự kiện (xáo ngẫu nhiên). Trả về (log, thú về nhất hoặc None)."""
    counts = [2, 2, 1]
    random.shuffle(counts)
    actions = []
    for racer, count in zip(racers, counts):
        for _ in range(count):
            name, step = random.choice(RACE_EVENTS)
            actions.append((racer, name, step))
    random.shuffle(actions)

    log: list[str] = []
    winner = None
    for racer, name, step in actions:
        racer["pos"] += step
        change = f" (+{step})" if step > 0 else f" ({step})" if step < 0 else ""
        log.append(f"{racer['icon']} **{racer['name']}**: {name}{change}")
        if racer["pos"] >= TRACK_LENGTH:
            racer["pos"] = TRACK_LENGTH
            winner = racer
            break
    return log, winner


# ================= UI (COMPONENTS V2) =================
def simple_view(text: str, color: int = BLUE) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.Container(discord.ui.TextDisplay(text), accent_colour=discord.Colour(color)))
    return view


def race_view(title: str, racers: list[dict], log: list[str], footer: str,
              color: int, result: str | None = None) -> discord.ui.LayoutView:
    c = discord.ui.Container(accent_colour=discord.Colour(color))
    c.add_item(discord.ui.TextDisplay(f"### {title}"))
    if result:
        c.add_item(discord.ui.TextDisplay(result))
    c.add_item(discord.ui.Separator())
    lanes = []
    for r in racers:
        flag = " 🚩" if r["pos"] >= TRACK_LENGTH else ""
        lanes.append(f"{r['icon']} `{bar(r['pos'])}`{flag}\n└ **{r['name']}**{r['tag']}")
    c.add_item(discord.ui.TextDisplay("\n\n".join(lanes)))
    c.add_item(discord.ui.Separator())
    c.add_item(discord.ui.TextDisplay("**📜 Diễn biến gần đây**\n" + ("\n".join(log) or "Đang xuất phát...")))
    c.add_item(discord.ui.TextDisplay(f"-# {footer}"))
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(c)
    return view


class ExpiringView(discord.ui.LayoutView):
    """LayoutView hết hạn thì tự thay bằng dòng thông báo (khỏi để nút chết)."""

    expired_text = "⏳ Đã hết thời gian."

    def __init__(self, timeout: float | None = 60):
        super().__init__(timeout=timeout)
        self.message: discord.Message | None = None

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.edit(view=simple_view(self.expired_text, RED))
            except discord.HTTPException:
                pass


class Sink:
    """Cập nhật 1 tin nhắn ván solo. Nếu tin bị xoá giữa chừng thì kết quả cuối được gửi vào kênh."""

    def __init__(self, itr: discord.Interaction):
        self.itr = itr
        self.dead = False

    async def edit(self, view: discord.ui.LayoutView) -> None:
        if self.dead:
            return
        try:
            await self.itr.edit_original_response(view=view)
        except discord.NotFound:
            self.dead = True
        except discord.HTTPException:
            pass

    async def final(self, view: discord.ui.LayoutView) -> None:
        await self.edit(view)
        if self.dead and self.itr.channel:
            try:
                await self.itr.channel.send(view=view)
            except discord.HTTPException:
                traceback.print_exc()


# ---------------- SOLO (/race) ----------------
class BetModal(discord.ui.Modal, title="Đặt cược đua thú"):
    bet_input = discord.ui.TextInput(
        label=f"Số ZenCash cược (tối đa {MAX_BET:,})",
        placeholder="Ví dụ: 500",
        min_length=1,
        max_length=12,
    )

    def __init__(self, cog: "RaceCog", animal: str, pick_view: "SoloPickView"):
        super().__init__()
        self.cog = cog
        self.animal = animal
        self.pick_view = pick_view

    async def on_submit(self, itr: discord.Interaction) -> None:
        amount = parse_amount(self.bet_input.value)
        if amount is None:
            return await itr.response.send_message("Số tiền không hợp lệ!", ephemeral=True)
        if not (MIN_BET <= amount <= MAX_BET):
            return await itr.response.send_message(
                f"Cược tối thiểu {MIN_BET:,} và tối đa {MAX_BET:,} ZenCash!", ephemeral=True)

        uid = itr.user.id
        if uid in self.cog.busy:
            return await itr.response.send_message("Bạn đang đua ở một nơi khác rồi!", ephemeral=True)

        self.cog.busy.add(uid)
        if not await Wallet.take(uid, amount, "Cược Đua Thú"):
            self.cog.busy.discard(uid)
            return await itr.response.send_message("Bạn không đủ ZenCash để cược!", ephemeral=True)
        pending_add(uid, amount)

        self.pick_view.stop()
        await itr.response.edit_message(view=simple_view("⏳ **Cuộc đua đang được chuẩn bị...**"))
        self.cog.spawn(self.cog.run_solo(itr, self.animal, amount))


class AnimalSelect(discord.ui.Select):
    def __init__(self, user_id: int):
        self.user_id = user_id
        picks = random.sample(list(ANIMALS.items()), min(20, len(ANIMALS)))
        super().__init__(
            placeholder="Chọn chiến mã của bạn...",
            options=[discord.SelectOption(label=n, emoji=i, value=n) for n, i in picks],
        )

    async def callback(self, itr: discord.Interaction) -> None:
        if itr.user.id != self.user_id:
            return await itr.response.send_message("Đây không phải lượt chơi của bạn!", ephemeral=True)
        view: SoloPickView = self.view
        await itr.response.send_modal(BetModal(view.cog, self.values[0], view))


class SoloPickView(ExpiringView):
    expired_text = "⏳ Hết thời gian chọn thú. Gõ lại lệnh để chơi tiếp!"

    def __init__(self, cog: "RaceCog", user_id: int):
        super().__init__(timeout=60)
        self.cog = cog
        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay(
                "### 🐢 ĐẠI HỘI THỂ THAO THÚ 🐇\n"
                "Vui lòng chọn con vật bạn muốn đặt cược từ menu bên dưới!\n\n"
                f"*Tỉ lệ thắng: x{WIN_MULT}*\n"
                f"*Luật chơi: Về đích ({TRACK_LENGTH} ô) trước là thắng.*"
            ),
            discord.ui.ActionRow(AnimalSelect(user_id)),
            accent_colour=discord.Colour(BLUE),
        ))


# ---------------- GHÉP TRẬN (/races) ----------------
class StakeSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(
            placeholder="Chọn mức cược để tìm trận...",
            options=[discord.SelectOption(label=f"Ghép trận {s:,} ZenCash", value=str(s), emoji="🔄") for s in STAKES],
        )

    async def callback(self, itr: discord.Interaction) -> None:
        view: StakeView = self.view
        cog = view.cog
        bet = int(self.values[0])
        uid = itr.user.id

        if uid in cog.busy:
            return await itr.response.send_message("❌ Bạn đang tìm trận hoặc đang đua rồi!", ephemeral=True)

        cog.busy.add(uid)
        if not await Wallet.take(uid, bet, "Cược Đua Thú (ghép trận)"):
            cog.busy.discard(uid)
            return await itr.response.send_message("❌ Bạn không đủ ZenCash!", ephemeral=True)
        pending_add(uid, bet)

        item = {"user": itr.user, "channel": itr.channel, "msg": None}
        cog.queues[bet].append(item)
        await itr.response.send_message("✅ Đã tham gia hàng chờ!", ephemeral=True)
        cog.spawn(cog.matchmaking_loop(bet, item))


class StakeView(ExpiringView):
    expired_text = "⏳ Bảng ghép trận đã hết hạn. Gõ lại lệnh để mở lại!"

    def __init__(self, cog: "RaceCog", header: str | None = None):
        super().__init__(timeout=180)
        self.cog = cog
        c = discord.ui.Container(accent_colour=discord.Colour(CYAN))
        if header:
            c.add_item(discord.ui.TextDisplay(header))
            c.add_item(discord.ui.Separator())
        c.add_item(discord.ui.TextDisplay(
            "### 🌐 ĐUA THÚ ONLINE (MULTIPLAYER)\n"
            f"Hệ thống ghép trận ngẫu nhiên ({MATCH_SIZE} người).\n"
            "Chọn mức cược để bắt đầu tìm đối thủ!"
        ))
        c.add_item(discord.ui.ActionRow(StakeSelect()))
        self.add_item(c)


class CancelButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Hủy tìm trận", emoji="✖️", style=discord.ButtonStyle.danger)

    async def callback(self, itr: discord.Interaction) -> None:
        view: WaitingView = self.view
        if itr.user.id != view.item["user"].id:
            return await itr.response.send_message("Không phải trận của bạn!", ephemeral=True)

        queue = view.cog.queues[view.bet]
        if view.item not in queue:
            return await itr.response.send_message(
                "Bạn không còn trong hàng chờ (hoặc trận đã bắt đầu).", ephemeral=True)

        queue.remove(view.item)
        await refund(itr.user.id, "Hoàn cược Đua Thú (huỷ tìm trận)")
        view.cog.busy.discard(itr.user.id)
        view.stop()
        await itr.response.edit_message(
            view=StakeView(view.cog, header=f"🚫 {itr.user.mention} đã hủy tìm trận và được hoàn tiền cược."))


class WaitingView(discord.ui.LayoutView):
    def __init__(self, cog: "RaceCog", bet: int, item: dict):
        super().__init__(timeout=None)
        self.cog = cog
        self.bet = bet
        self.item = item
        self.status = discord.ui.TextDisplay("")
        self.add_item(discord.ui.Container(
            self.status,
            discord.ui.ActionRow(CancelButton()),
            accent_colour=discord.Colour(CYAN),
        ))

    def set_count(self, n: int) -> None:
        self.status.content = (
            f"⏳ {self.item['user'].mention} đang tìm trận... **[{min(n, MATCH_SIZE)}/{MATCH_SIZE}]**\n"
            f"-# Mức cược: {self.bet:,} ZenCash"
        )


class AnimalPickSelect(discord.ui.Select):
    def __init__(self):
        picks = random.sample(list(ANIMALS.items()), min(20, len(ANIMALS)))
        super().__init__(
            placeholder=f"Chọn chiến mã trong {PICK_SECONDS}s!",
            options=[discord.SelectOption(label=n, emoji=i, value=n) for n, i in picks],
        )

    async def callback(self, itr: discord.Interaction) -> None:
        view: PickView = self.view
        if itr.user.id not in view.selections:
            return await itr.response.send_message("Không phải trận của bạn!", ephemeral=True)

        animal = self.values[0]
        for uid, chosen in view.selections.items():
            if chosen and chosen == animal and uid != itr.user.id:
                return await itr.response.send_message(
                    f"Con {animal} đã bị {view.names[uid]} chọn mất rồi! Chọn con khác đi.", ephemeral=True)

        view.selections[itr.user.id] = animal
        await itr.response.send_message(f"Bạn đã chọn {ANIMALS[animal]} **{animal}**!", ephemeral=True)


class PickView(discord.ui.LayoutView):
    """1 view dùng chung cho tin nhắn ở mọi kênh của trận (mỗi giây sửa text đếm ngược)."""

    def __init__(self, players: list[dict]):
        super().__init__(timeout=PICK_SECONDS + 5)
        self.selections: dict[int, str | None] = {p["user"].id: None for p in players}
        self.names = {p["user"].id: p["user"].display_name for p in players}
        self.countdown = discord.ui.TextDisplay("")
        self.add_item(discord.ui.Container(
            self.countdown,
            discord.ui.ActionRow(AnimalPickSelect()),
            accent_colour=discord.Colour(GOLD),
        ))


# ================= COG =================
class RaceCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.busy: set[int] = set()  # đang trong hàng chờ / đang đua (dùng chung solo + ghép trận)
        self.queues: dict[int, list[dict]] = {s: [] for s in STAKES}
        self._tasks: set[asyncio.Task] = set()

    def spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def cog_load(self) -> None:
        # Bot sập/restart giữa chừng: hoàn mọi cược còn treo
        for uid, bet in _load_pending().items():
            try:
                await refund(int(uid), "Hoàn tiền Đua Thú (bot restart gián đoạn)")
            except Exception:
                traceback.print_exc()

    async def cog_unload(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for uid in list(_load_pending().keys()):
            await refund(int(uid), "Hoàn tiền Đua Thú (tắt cog)")
        self.busy.clear()
        for q in self.queues.values():
            q.clear()

    # ---------- lệnh ----------
    @commands.hybrid_command(
        name="race", aliases=["srace", "duathu"],
        description=f"Đua thú: chọn con vật, cược ZenCash, về nhất nhận x{WIN_MULT}"
    )
    async def race(self, ctx: commands.Context) -> None:
        if ctx.author.id in self.busy:
            return await ctx.send(
                f"{ctx.author.mention}, bạn đang trong một cuộc đua khác! Hãy hoàn thành nó trước.",
                ephemeral=True)
        view = SoloPickView(self, ctx.author.id)
        view.message = await ctx.send(view=view)

    @commands.hybrid_command(
        name="races", aliases=["sraces", "duathuonline"],
        description="Đua thú online: ghép trận 3 người, về nhất ăn hết"
    )
    async def races(self, ctx: commands.Context) -> None:
        view = StakeView(self)
        view.message = await ctx.send(view=view)

    # ---------- SOLO ----------
    async def run_solo(self, itr: discord.Interaction, animal: str, bet: int) -> None:
        uid = itr.user.id
        sink = Sink(itr)
        try:
            opponents = random.sample([k for k in ANIMALS if k != animal], 2)
            racers = [new_racer(animal, tag=" (BẠN)"), new_racer(opponents[0]), new_racer(opponents[1])]
            random.shuffle(racers)
            player = next(r for r in racers if r["tag"])

            await sink.edit(simple_view("🚦 **CHUẨN BỊ... 3... 2... 1... XUẤT PHÁT!**", GREEN))
            await asyncio.sleep(1.5)

            log: list[str] = []
            winner = None
            while winner is None:
                await asyncio.sleep(TICK_SECONDS)
                entries, winner = play_round(racers)
                log = (entries[::-1] + log)[:5]
                if winner is None:
                    await sink.edit(race_view(
                        "🏁 TRƯỜNG ĐUA THÚ KHỐC LIỆT 🏁", racers, log,
                        f"Cược: {bet:,} ZenCash | Đang diễn ra...", GREEN))

            pending_pop(uid)  # tất toán: từ đây không hoàn nữa
            if winner is player:
                reward = bet * WIN_MULT
                await Wallet.give(uid, reward, "Thắng Đua Thú")
                result = (f"🎉 **CHÚC MỪNG!** {player['icon']} **{player['name']}** đã về nhất!\n"
                          f"Bạn nhận được **{reward:,}** ZenCash!")
                color = GOLD
            else:
                result = (f"💸 **THUA RỒI!** {winner['icon']} **{winner['name']}** đã về nhất.\n"
                          f"Bạn mất **{bet:,}** ZenCash. Chúc may mắn lần sau!")
                color = RED

            await sink.final(race_view(
                "🏁 KẾT QUẢ CUỘC ĐUA 🏁", racers, log,
                f"Cược: {bet:,} ZenCash | Cuộc đua đã kết thúc.", color, result=result))
        except asyncio.CancelledError:
            await refund(uid, "Hoàn tiền Đua Thú (cuộc đua bị huỷ)")
            raise
        except Exception:
            traceback.print_exc()
            if await refund(uid, "Hoàn tiền Đua Thú (lỗi hệ thống)"):
                await sink.final(simple_view("⚠️ Có lỗi xảy ra, đã hoàn lại tiền cược cho bạn.", RED))
        finally:
            self.busy.discard(uid)

    # ---------- GHÉP TRẬN ----------
    async def matchmaking_loop(self, bet: int, me: dict) -> None:
        queue = self.queues[bet]
        uid = me["user"].id
        view = WaitingView(self, bet, me)
        view.set_count(len(queue))
        try:
            me["msg"] = await me["channel"].send(view=view)
        except discord.HTTPException:
            traceback.print_exc()
            if me in queue:
                queue.remove(me)
            await refund(uid, "Hoàn cược Đua Thú (không gửi được tin nhắn)")
            self.busy.discard(uid)
            return

        started = time.time()
        last = len(queue)
        try:
            while True:
                if me not in queue:
                    return  # đã huỷ, hoặc đã được xếp vào trận (loop của người đầu hàng lo)

                if time.time() - started > MATCH_TIMEOUT:
                    queue.remove(me)
                    await refund(uid, "Hoàn cược Đua Thú (hết thời gian chờ)")
                    self.busy.discard(uid)
                    view.stop()
                    try:
                        await me["msg"].edit(view=StakeView(
                            self, header=f"💤 {me['user'].mention} đã quá 5 phút không tìm được trận. Đã hoàn tiền."))
                    except discord.HTTPException:
                        pass
                    return

                if len(queue) != last:
                    last = len(queue)
                    view.set_count(last)
                    try:
                        await me["msg"].edit(view=view)
                    except discord.HTTPException:
                        pass

                if len(queue) >= MATCH_SIZE and me is queue[0]:
                    players = queue[:MATCH_SIZE]
                    del queue[:MATCH_SIZE]
                    await self.start_game(players, bet)
                    return

                await asyncio.sleep(5)
        except asyncio.CancelledError:
            if me in queue:
                queue.remove(me)
            await refund(uid, "Hoàn cược Đua Thú (cog bị tắt)")
            self.busy.discard(uid)
            raise

    async def start_game(self, players: list[dict], bet: int) -> None:
        racers: list[dict] = []
        try:
            channels: dict[int, discord.abc.Messageable] = {}
            for p in players:
                channels.setdefault(p["channel"].id, p["channel"])
                if p["msg"]:
                    try:
                        await p["msg"].delete()
                    except discord.HTTPException:
                        pass

            mentions = " ".join(p["user"].mention for p in players)
            pick = PickView(players)
            pick.countdown.content = f"📢 **TÌM THẤY TRẬN!** {mentions}\nCác bạn có **{PICK_SECONDS} giây** để chọn chiến mã!"

            msgs: list[discord.Message] = []
            for ch in channels.values():
                try:
                    msgs.append(await ch.send(view=pick))
                except discord.HTTPException:
                    continue

            for i in range(PICK_SECONDS, 0, -1):
                pick.countdown.content = f"📢 **TÌM THẤY TRẬN!** {mentions}\n⏳ Còn lại: **{i}s** để chọn!"
                await asyncio.gather(*(m.edit(view=pick) for m in msgs), return_exceptions=True)
                await asyncio.sleep(1)
            pick.stop()

            used = [a for a in pick.selections.values() if a]
            for p in players:
                animal = pick.selections[p["user"].id]
                if animal is None:
                    animal = random.choice([k for k in ANIMALS if k not in used])
                    used.append(animal)
                racers.append(new_racer(animal, tag=f" ({p['user'].display_name})", user=p["user"]))

            for i in range(3, 0, -1):
                lock = simple_view(f"🔒 **CHỐT ĐỘI HÌNH!**\nCuộc đua bắt đầu sau **{i}...**", GOLD)
                await asyncio.gather(*(m.edit(view=lock) for m in msgs), return_exceptions=True)
                await asyncio.sleep(1)

            await self.run_multiplayer(list(channels.values()), racers, bet)
        except asyncio.CancelledError:
            raise
        except Exception:
            traceback.print_exc()
        finally:
            for p in players:
                if await refund(p["user"].id, "Hoàn tiền Đua Thú (trận bị lỗi)"):
                    try:
                        await p["channel"].send(view=simple_view(
                            f"⚠️ {p['user'].mention} trận đua bị lỗi, đã hoàn lại tiền cược.", RED))
                    except discord.HTTPException:
                        pass
                self.busy.discard(p["user"].id)

    async def run_multiplayer(self, channels: list, racers: list[dict], bet: int) -> None:
        msgs: list[tuple[discord.abc.Messageable, discord.Message | None]] = []
        for ch in channels:
            try:
                msgs.append((ch, await ch.send(view=simple_view("🚦 **CHUẨN BỊ XUẤT PHÁT!!**", PINK))))
            except discord.HTTPException:
                msgs.append((ch, None))

        async def push(view: discord.ui.LayoutView, final: bool = False) -> None:
            async def one(ch, m):
                try:
                    if m is None:
                        raise discord.NotFound(None, "no message")  # type: ignore[arg-type]
                    await m.edit(view=view)
                except discord.NotFound:
                    if final:
                        await ch.send(view=view)  # tin bị xoá -> gửi kết quả mới
                except discord.HTTPException:
                    pass
            await asyncio.gather(*(one(ch, m) for ch, m in msgs), return_exceptions=True)

        log: list[str] = []
        winner = None
        title = f"🏁 GIẢI ĐUA MỞ RỘNG ({bet:,} ZenCash)"
        while winner is None:
            await asyncio.sleep(TICK_SECONDS)
            entries, winner = play_round(racers)
            log = (entries[::-1] + log)[:5]
            if winner is None:
                await push(race_view(title, racers, log, f"Tổng cược: {bet * len(racers):,} ZenCash | Đang diễn ra...", PINK))

        for r in racers:
            pending_pop(r["user"].id)  # tất toán: từ đây không hoàn nữa
        reward = bet * WIN_MULT
        await Wallet.give(winner["user"].id, reward, "Thắng Đua Thú (ghép trận)")
        result = (f"🎉 **CHIẾN THẮNG!** {winner['icon']} **{winner['name']}** ({winner['user'].mention}) đã về nhất!\n"
                  f"Thu về **{reward:,}** ZenCash!")
        await push(race_view("🏆 KẾT QUẢ CHUNG CUỘC", racers, log,
                             f"Cược: {bet:,} ZenCash | Cuộc đua đã kết thúc.", GOLD, result=result), final=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(RaceCog(bot))
