import asyncio
import secrets
import time
from collections import deque
from dataclasses import dataclass, field

import discord
from discord import app_commands
from discord.ext import commands
from discord.ui import ActionRow, Button, Container, LayoutView, Modal, Separator, TextDisplay, TextInput
import utils
from wallet import Wallet

# ================= CẤU HÌNH =================
BET_SECONDS = 45          # thời gian đặt cược
MAX_BET = 50_000_000         # cược tối đa mỗi lần
MAX_PICKS = 2             # mỗi người chỉ được cược tối đa bao nhiêu cửa khác nhau trong 1 ván
PAYOUT_SIDE = 2           # Tài/Xỉu/Chẵn/Lẻ nhận lại x2 tiền cược
PAYOUT_NUMBER = {         # cược số cụ thể: nhân theo độ khó
    10: 6, 11: 6,
    9: 7, 12: 7,
    8: 8, 13: 8,
    7: 12, 14: 12,
    6: 15, 15: 15,
    5: 20, 16: 20,
    4: 50, 17: 50,
    3: 150, 18: 150,
}
TRIPLE_KEEP_PERCENT = 10  # bộ ba giống nhau chỉ giữ lại với xác suất này (%), 100 = random thường
HOUSE_TRIES = 3           # số lần lắc thử, giữ kết quả nhà cái trả ÍT tiền nhất. Càng cao càng dễ "chết"
RELEASE_PERCENT = 10      # % số ván "nhả": lắc random thật, không chọn lọc
HISTORY_SIZE = 10          # số ván gần nhất hiện ở panel

MONEY = "<:Money:1555101675985834054>"
DICE_ANIM = "<a:dice_nk:1554830639008710666>"
FACES = {
    1: "<:dice1_nk:1555102036272353331>",
    2: "<:dice2_nk:1555101940378239067>",
    3: "<:dice3_nk:1555102557515546664>",
    4: "<:dice4_nk:1555102762520412240>",
    5: "<:dice5_nk:1555102236407898183>",
    6: "<:dice6_nk:1555102443384213596>",
}

LABELS = {"xiu": "Xỉu (3-10)", "tai": "Tài (11-18)", "chan": "Chẵn", "le": "Lẻ"}
for _n in range(3, 19):
    LABELS[f"n{_n}"] = f"Số {_n}"


# ================= LOGIC GAME =================
@dataclass
class Bet:
    user_id: int
    key: str
    amount: int


@dataclass
class Game:
    guild_id: int = 0
    bets: list[Bet] = field(default_factory=list)
    open: bool = True
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


_GAMES: dict[int, Game] = {}  # channel_id -> Game
_HISTORY: dict[int, deque] = {}  # guild_id -> các ván gần nhất (mới nhất đứng đầu)


def roll_dice() -> list[int]:
    while True:
        dice = [secrets.randbelow(6) + 1 for _ in range(3)]
        is_triple = len(set(dice)) == 1
        if not is_triple or secrets.randbelow(100) < TRIPLE_KEEP_PERCENT:
            return dice


def is_win(key: str, dice: list[int]) -> bool:
    total = sum(dice)
    if key == "xiu":
        return total <= 10
    if key == "tai":
        return total >= 11
    if key == "chan":
        return total % 2 == 0
    if key == "le":
        return total % 2 == 1
    return total == int(key[1:])


def multiplier(key: str) -> int:
    if key.startswith("n"):
        return PAYOUT_NUMBER[int(key[1:])]
    return PAYOUT_SIDE


def roll_dice_house(game: "Game") -> list[int]:
    """Lắc HOUSE_TRIES lần, giữ kết quả mà người chơi được trả ít nhất.
    Cứ RELEASE_PERCENT% số ván thì "nhả": lắc random bình thường."""
    if not game.bets or secrets.randbelow(100) < RELEASE_PERCENT:
        return roll_dice()

    best: list[int] | None = None
    best_pay = 0
    for _ in range(max(1, HOUSE_TRIES)):
        dice = roll_dice()
        pay = sum(b.amount * multiplier(b.key) for b in game.bets if is_win(b.key, dice))
        if best is None or pay < best_pay:
            best, best_pay = dice, pay
    return best


def parse_amount(text: str) -> int | None:
    t = text.strip().lower().replace(",", "").replace(" ", "")
    mult = 1
    if t.endswith("k"):
        mult, t = 1_000, t[:-1]
    elif t.endswith("m"):
        mult, t = 1_000_000, t[:-1]
    return int(t) * mult if t.isdigit() else None


def pick_limit_error(game: "Game", user_id: int, key: str) -> str | None:
    """Trả về câu báo lỗi nếu người này đã cược đủ MAX_PICKS cửa và đang chọn thêm cửa mới."""
    picked = list(dict.fromkeys(b.key for b in game.bets if b.user_id == user_id))
    if key not in picked and len(picked) >= MAX_PICKS:
        names = ", ".join(LABELS[k] for k in picked)
        return f"Bạn chỉ được cược tối đa **{MAX_PICKS} cửa** mỗi ván (đang cược: **{names}**)."
    return None


# ================= UI =================
class BetModal(Modal):
    amount = TextInput(label="Số Money muốn cược", placeholder=f"Tối đa {MAX_BET:,}", max_length=12)

    def __init__(self, game: Game, key: str):
        super().__init__(title=f"Cược {LABELS[key]}"[:45])
        self.game = game
        self.key = key

    async def on_submit(self, interaction: discord.Interaction) -> None:
        amount = parse_amount(self.amount.value)
        if amount is None or amount <= 0:
            await interaction.response.send_message("Số Money không hợp lệ.", ephemeral=True)
            return
        if amount > MAX_BET:
            await interaction.response.send_message(
                f"Cược tối đa {MAX_BET:,} {MONEY}.", ephemeral=True
            )
            return

        async with self.game.lock:
            if not self.game.open:
                await interaction.response.send_message("Ván này đã khóa cược.", ephemeral=True)
                return
            error = pick_limit_error(self.game, interaction.user.id, self.key)
            if error:
                await interaction.response.send_message(error, ephemeral=True)
                return
            if not await Wallet.take(interaction.user.id, amount, f"Tài Xỉu: cược {LABELS[self.key]}"):
                await interaction.response.send_message(
                    f"Bạn không đủ {MONEY} để cược.", ephemeral=True
                )
                return
            self.game.bets.append(Bet(interaction.user.id, self.key, amount))

        await interaction.response.send_message(
            f"{MONEY} Đã cược **{amount:,}** vào **{LABELS[self.key]}**.", ephemeral=True
        )


class BetButton(Button):
    def __init__(self, game: Game, key: str, style: discord.ButtonStyle, locked: bool):
        super().__init__(label=LABELS[key], style=style, disabled=locked)
        self.game = game
        self.key = key

    async def callback(self, interaction: discord.Interaction) -> None:
        if not self.game.open:
            await interaction.response.send_message("Ván này đã khóa cược.", ephemeral=True)
            return
        error = pick_limit_error(self.game, interaction.user.id, self.key)
        if error:
            await interaction.response.send_message(error, ephemeral=True)
            return
        await interaction.response.send_modal(BetModal(self.game, self.key))


def build_panel(game: Game, locked: bool) -> LayoutView:
    if locked:
        head = [
            TextDisplay(f"# {DICE_ANIM} Tài Xỉu Zenova - Đã khóa cược!"),
            TextDisplay(f"Đã hết {BET_SECONDS} giây đặt cược. Đang mở bát và tính kết quả..."),
        ]
    else:
        head = [
            TextDisplay(f"# {DICE_ANIM} Tài Xỉu Zenova - Nhà cái đến từ Châu Á! 🔥🔥🔥"),
            TextDisplay(
                "Chọn **Tài (11-18)**, **Xỉu (3-10)**, **Chẵn/Lẻ** hoặc **số cụ thể (3-18)** để đặt cược.\n"
                f"Sau khi chọn, nhập số Money bạn muốn cược (tối đa {MAX_BET:,} {MONEY}).\n"
                f"• Mỗi người chỉ được cược tối đa **{MAX_PICKS} cửa** mỗi ván\n"
                "• Nếu bot dừng, hãy sử dụng lại lệnh để tiếp tục ván chơi\n"
                "⚠️ **LƯU Ý:** Không spam bấm nút để tránh lặp form làm đôn tiền cược!\n"
                f"Trò chơi sẽ bắt đầu ngay lập tức và đếm ngược **{BET_SECONDS} giây**."
            ),
            Separator(visible=True),
            TextDisplay(
                "📊 **Tỉ lệ trả thưởng**\n"
                f"• **Tài/Xỉu/Chẵn/Lẻ:** x{PAYOUT_SIDE}\n"
                "• **Cược số cụ thể (nhân theo độ khó):**\n"
                "> 10, 11: **x6** |  9, 12: **x7** |  8, 13: **x8** |  7, 14: **x12**\n"
                "> 6, 15: **x15** |  5, 16: **x20** |  4, 17: **x50** |  3, 18: **x150**"
            ),
        ]

    S = discord.ButtonStyle
    rows = [
        ActionRow(
            BetButton(game, "xiu", S.success, locked),
            BetButton(game, "tai", S.success, locked),
            BetButton(game, "chan", S.danger, locked),
            BetButton(game, "le", S.danger, locked),
        )
    ]
    nums = list(range(3, 19))
    for i in range(0, len(nums), 5):
        rows.append(ActionRow(*[BetButton(game, f"n{n}", S.primary, locked) for n in nums[i : i + 5]]))

    colour = discord.Colour.dark_grey() if locked else discord.Colour.blue()
    view = LayoutView(timeout=BET_SECONDS + 60)
    view.add_item(Container(*head, *rows, accent_colour=colour))
    view.add_item(build_history_container(game.guild_id))
    return view


def build_history_container(guild_id: int) -> Container:
    """Component riêng: lịch sử các ván gần nhất của server."""
    past = _HISTORY.get(guild_id)
    if past:
        lines = []
        for n, dice in enumerate(past, start=1):
            total = sum(dice)
            lines.append(
                f"`#{n}` {' '.join(FACES[d] for d in dice)} = **{total}** • "
                f"{'Tài' if total >= 11 else 'Xỉu'} • {'Chẵn' if total % 2 == 0 else 'Lẻ'}"
            )
        body = "\n".join(lines)
    else:
        body = "Chưa có ván nào."
    return Container(
        TextDisplay(f"### 🕘 Lịch sử {HISTORY_SIZE} ván gần nhất\n-# Mới nhất ở trên cùng"),
        Separator(visible=True),
        TextDisplay(body),
        accent_colour=discord.Colour.gold(),
    )


def build_counter(end_ts: int) -> LayoutView:
    view = LayoutView(timeout=None)
    view.add_item(TextDisplay(f"Đếm ngược: <t:{end_ts}:R>"))
    return view


def settle(game: Game, dice: list[int]) -> dict[int, dict]:
    """Tính kết quả từng người: các cửa đã cược, tiền được nhận lại (payout) và lãi/lỗ ròng (net).

    payout = tiền cược x hệ số của các cửa THẮNG (đã gồm vốn)
    net    = payout - tổng tiền đã cược   (dương = lời, âm = toạch)
    """
    users: dict[int, dict] = {}
    for b in game.bets:
        u = users.setdefault(b.user_id, {"picks": {}, "staked": 0, "payout": 0, "wins": []})
        u["picks"][b.key] = u["picks"].get(b.key, 0) + b.amount
        u["staked"] += b.amount
        if is_win(b.key, dice):
            u["payout"] += b.amount * multiplier(b.key)
            u["wins"].append(b.key)
    for u in users.values():
        u["net"] = u["payout"] - u["staked"]
    return users


def build_result(users: dict[int, dict], dice: list[int]) -> str:
    """Tin nhắn thường (không dùng container)."""
    total = sum(dice)
    faces = " ".join(FACES[d] for d in dice)

    if not users:
        summary = "Không có ai đặt cược trong ván này."
    else:
        lines: list[str] = []
        size = 0
        items = list(users.items())
        for i, (uid, u) in enumerate(items):
            picks = ", ".join(
                f"**{LABELS[k]}: {amt:,}** {MONEY}" for k, amt in u["picks"].items()
            )
            net = u["net"]
            if net > 0:
                outcome = f"**lụm {u['payout']:,}** {MONEY} (lời **{net:,}** {MONEY})"
            elif net < 0:
                outcome = f"**toạch {-net:,}** {MONEY}"
            else:
                outcome = "**hòa vốn**"
            line = f"<@{uid}> đã cược {picks} và {outcome}"
            if size + len(line) > 1500:  # giữ dưới giới hạn 2000 ký tự của Discord
                lines.append(f"...và {len(items) - i} người khác")
                break
            lines.append(line)
            size += len(line) + 1
        summary = "\n".join(lines)

    return (
        "Kết quả:\n"
        f"{faces} = **{total}**\n"
        f"Tài/Xỉu: **{'Tài' if total >= 11 else 'Xỉu'}**\n"
        f"Chẵn/Lẻ: **{'Chẵn' if total % 2 == 0 else 'Lẻ'}**\n"
        f"**Tổng kết:**\n{summary}"
    )


# ================= COG =================
@utils.setup_cog
class TaiXiu(utils.Cog):
    """Tài Xỉu có cược bằng Components V2."""

    @commands.hybrid_command(
        name="taixiu", aliases=["tx"], description="Mở ván Tài Xỉu cho cả kênh cùng cược"
    )
    @commands.guild_only()
    async def taixiu(self, ctx: commands.Context) -> None:
        channel = ctx.channel
        if channel.id in _GAMES:
            await ctx.send("Kênh này đang có ván Tài Xỉu, chờ ván này xong nhé!", ephemeral=True)
            return

        game = Game(guild_id=ctx.guild.id)
        _GAMES[channel.id] = game
        dice_msg = None
        try:
            panel = await ctx.send(view=build_panel(game, False))
            end_ts = int(time.time()) + BET_SECONDS
            counter = await channel.send(view=build_counter(end_ts))
            # Tin riêng chỉ có emoji xúc xắc quay -> Discord tự phóng to (jumbo)
            dice_msg = await channel.send(" ".join([DICE_ANIM] * 3))

            # Discord tự đếm ngược bằng timestamp, bot chỉ cần chờ hết giờ
            await asyncio.sleep(BET_SECONDS)

            # Khóa cược
            async with game.lock:
                game.open = False

            # Xóa tin xúc xắc + khóa toàn bộ nút ở panel
            try:
                await counter.delete()
            except discord.HTTPException:
                pass
            try:
                await panel.edit(view=build_panel(game, True))
            except discord.HTTPException:
                pass

            await asyncio.sleep(3)  # "đang mở bát"

            dice = roll_dice_house(game)
            _HISTORY.setdefault(game.guild_id, deque(maxlen=HISTORY_SIZE)).appendleft(dice)
            users = settle(game, dice)

            # Cộng tiền thắng TRƯỚC khi gửi tổng kết (tiền cược đã trừ lúc đặt)
            for uid, u in users.items():
                if u["payout"] > 0:
                    wins = ", ".join(dict.fromkeys(LABELS[k] for k in u["wins"]))
                    await Wallet.give(
                        uid, u["payout"], f"Tài Xỉu: trúng {wins} (ra {sum(dice)}, gồm cả vốn)"
                    )

            # Random xong -> xóa tin xúc xắc quay
            try:
                await dice_msg.delete()
            except discord.HTTPException:
                pass

            await channel.send(
                build_result(users, dice), allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False)
            )
        finally:
            if dice_msg is not None:  # lỡ lỗi giữa chừng vẫn dọn tin xúc xắc
                try:
                    await dice_msg.delete()
                except discord.HTTPException:
                    pass
            _GAMES.pop(channel.id, None)
