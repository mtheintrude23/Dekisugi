import asyncio
import json
import logging
import os
import random
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

import aiohttp
import discord
from discord.ext import commands
from discord.ui import ActionRow, Button, Container, LayoutView, Modal, Separator, TextDisplay, TextInput
import utils
from wallet import Wallet

log = logging.getLogger(__name__)

# ================= CẤU HÌNH =================
BET_SECONDS = 30          # thời gian đặt cược
MAX_BET = 250_000         # cược tối đa mỗi lần
HOUSE_TRIES = 3           # số lần lắc thử, giữ kết quả nhà cái trả ÍT tiền nhất
RELEASE_PERCENT = 10      # % số ván "nhả": lắc random thật, không chọn lọc
HISTORY_SIZE = 10         # số ván gần nhất hiện ở panel

MONEY = "<:cun_money:1581528656772206603>"
LOADING_EMOJI = "<a:KS_Loading:1554717715653197954>"
ANIM_DICE = ["<a:bc_nk:1555364218054901855>", "<a:bc1_nk:1555239756332535899>"]

# 6 mặt Bầu Cua
FACES = {
    "bau": "<:bau_nk:1555239050699350046>",
    "nai": "<:nai_nk:1555364030732959936>",
    "ga":  "<a:ga_nk:1555238978242748506>",
    "ca":  "<:ca_nk:1555363514439311390>",
    "cua": "<a:cua_nk:1555238757878206555>",
    "tom": "<:emoji_91:1555365551088607303>",
}
LABELS = {"bau": "Bầu", "nai": "Nai", "ga": "Gà", "ca": "Cá", "cua": "Cua", "tom": "Tôm"}

# ================= WEBHOOK & FILE PENDING =================
# Dán URL webhook vào đây, hoặc đặt biến môi trường BAUCUA_WEBHOOK_URL. Để trống = tắt webhook.
WEBHOOK_URL = os.getenv("BAUCUA_WEBHOOK_URL", "")
PENDING_BETS_FILE = "/home/container/pending_bc_bets.json"  # khác file của Tài Xỉu


# ================= LOGIC GAME =================
@dataclass
class Bet:
    user_id: int
    key: str
    amount: int


@dataclass
class Game:
    channel_id: int = 0
    guild_id: int = 0
    bets: list[Bet] = field(default_factory=list)
    open: bool = True
    state: str = "betting"  # betting (đang cược) -> settled (đã có kết quả, chờ trả thưởng)
    payouts: dict[int, int] = field(default_factory=dict)  # tiền thưởng chưa trả xong
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def to_record(self) -> dict:
        return {
            "guild_id": self.guild_id,
            "state": self.state,
            # đã settled thì tiền cược đã được tính vào payouts, không hoàn lại nữa
            "bets": (
                [{"user_id": b.user_id, "key": b.key, "amount": b.amount} for b in self.bets]
                if self.state == "betting"
                else []
            ),
            "payouts": {str(uid): amt for uid, amt in self.payouts.items()},
        }


_GAMES: dict[int, Game] = {}
_HISTORY: dict[int, deque] = {}


# ================= FILE PENDING (chống mất tiền khi bot sập/restart) =================
def _load_pending() -> dict:
    try:
        with open(PENDING_BETS_FILE, "r", encoding="utf-8") as f:
            content = f.read().strip()
        return json.loads(content) if content else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        log.exception("Không đọc được file pending Bầu Cua")
        return {}


def _write_pending(data: dict) -> None:
    tmp = PENDING_BETS_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, PENDING_BETS_FILE)  # ghi nguyên tử, không bị hỏng file giữa chừng
    except OSError:
        log.exception("Không ghi được file pending Bầu Cua")


def pending_save(channel_id: int, game: Game) -> None:
    data = _load_pending()
    data[str(channel_id)] = game.to_record()
    _write_pending(data)


def pending_remove(channel_id: int) -> None:
    data = _load_pending()
    if data.pop(str(channel_id), None) is not None:
        _write_pending(data)


# ================= RANDOM & TÍNH TIỀN =================
def roll_dice() -> list[str]:
    keys = list(FACES.keys())
    return [secrets.choice(keys) for _ in range(3)]


def calculate_payout(amount: int, key: str, dice: list[str]) -> int:
    """Ra 1 con: x2, 2 con: x3, 3 con: x4 (đã gồm vốn)."""
    count = dice.count(key)
    return amount * (count + 1) if count else 0


def roll_dice_house(game: Game) -> list[str]:
    """Lắc HOUSE_TRIES lần, giữ kết quả người chơi được trả ít nhất.
    RELEASE_PERCENT% số ván thì "nhả": lắc random bình thường.
    Phải gọi SAU khi khóa cược thì mới có bets để tính."""
    if not game.bets or secrets.randbelow(100) < RELEASE_PERCENT:
        return roll_dice()

    best: list[str] | None = None
    best_pay = 0
    for _ in range(max(1, HOUSE_TRIES)):
        dice = roll_dice()
        pay = sum(calculate_payout(b.amount, b.key, dice) for b in game.bets)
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


def settle(game: Game, dice: list[str]) -> dict[int, dict]:
    users: dict[int, dict] = {}
    for b in game.bets:
        u = users.setdefault(b.user_id, {"picks": {}, "staked": 0, "payout": 0, "wins": []})
        u["picks"][b.key] = u["picks"].get(b.key, 0) + b.amount
        u["staked"] += b.amount
        pay = calculate_payout(b.amount, b.key, dice)
        if pay > 0:
            u["payout"] += pay
            u["wins"].append(b.key)
    for u in users.values():
        u["net"] = u["payout"] - u["staked"]
    return users


# ================= UI =================
class BetModal(Modal):
    amount = TextInput(label="Số gold muốn cược", placeholder=f"Tối đa {MAX_BET:,}", max_length=12)

    def __init__(self, game: Game, key: str):
        super().__init__(title=f"Cược {LABELS[key]}"[:45])
        self.game = game
        self.key = key

    async def on_submit(self, interaction: discord.Interaction) -> None:
        amount = parse_amount(self.amount.value)
        if amount is None or amount <= 0:
            await interaction.response.send_message("Số gold không hợp lệ.", ephemeral=True)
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
            if not await Wallet.take(
                interaction.user.id, amount, f"Bầu Cua: cược {LABELS[self.key]}"
            ):
                await interaction.response.send_message(
                    f"Bạn không đủ {MONEY} để cược.", ephemeral=True
                )
                return
            self.game.bets.append(Bet(interaction.user.id, self.key, amount))
            pending_save(self.game.channel_id, self.game)

        await interaction.response.send_message(
            f"{MONEY} Đã cược **{amount:,}** vào **{LABELS[self.key]}**.", ephemeral=True
        )


class BetButton(Button):
    def __init__(self, game: Game, key: str, style: discord.ButtonStyle, locked: bool):
        super().__init__(label=LABELS[key], emoji=FACES[key], style=style, disabled=locked)
        self.game = game
        self.key = key

    async def callback(self, interaction: discord.Interaction) -> None:
        if not self.game.open:
            await interaction.response.send_message("Ván này đã khóa cược.", ephemeral=True)
            return
        await interaction.response.send_modal(BetModal(self.game, self.key))


def build_history_container(guild_id: int) -> Container:
    past = _HISTORY.get(guild_id)
    if past:
        body = "\n".join(
            f"`#{n}` {' '.join(FACES[d] for d in dice)}" for n, dice in enumerate(past, start=1)
        )
    else:
        body = "Chưa có ván nào."
    return Container(
        TextDisplay(f"### 🕘 Lịch sử {HISTORY_SIZE} ván gần nhất\n-# Mới nhất ở trên cùng"),
        Separator(visible=True),
        TextDisplay(body),
        accent_colour=discord.Colour.gold(),
    )


def build_panel(game: Game, locked: bool) -> LayoutView:
    if locked:
        head = [
            TextDisplay("# Bầu Cua Zenova - Đã khóa cược!"),
            TextDisplay(f"Đã hết {BET_SECONDS} giây đặt cược. Đang lắc đĩa..."),
        ]
    else:
        head = [
            TextDisplay("# Bầu Cua Zenova - Nhà cái đến từ Châu Á! 🔥🔥🔥"),
            TextDisplay(
                "Chọn **Bầu**, **Nai**, **Gà**, **Cá**, **Cua**, **Tôm** để đặt cược.\n"
                f"Sau khi chọn, nhập số gold bạn muốn cược (tối đa {MAX_BET:,} {MONEY}).\n"
                f"Trò chơi sẽ bắt đầu ngay lập tức và đếm ngược **{BET_SECONDS} giây**."
            ),
            Separator(visible=True),
            TextDisplay("📊 **Tỉ lệ trả thưởng**\n• Ra 1 con: x2 • Ra 2 con: x3 • Ra 3 con: x4"),
        ]

    S = discord.ButtonStyle
    rows = [
        ActionRow(
            BetButton(game, "bau", S.primary, locked),
            BetButton(game, "nai", S.primary, locked),
            BetButton(game, "ga", S.primary, locked),
        ),
        ActionRow(
            BetButton(game, "ca", S.primary, locked),
            BetButton(game, "cua", S.primary, locked),
            BetButton(game, "tom", S.primary, locked),
        ),
    ]

    colour = discord.Colour.dark_grey() if locked else discord.Colour.green()
    view = LayoutView(timeout=BET_SECONDS + 60)
    view.add_item(Container(*head, *rows, accent_colour=colour))
    view.add_item(build_history_container(game.guild_id))
    return view


def build_result(users: dict[int, dict]) -> str:
    if not users:
        summary = "Không có ai đặt cược trong ván này."
    else:
        lines: list[str] = []
        size = 0
        items = list(users.items())
        for i, (uid, u) in enumerate(items):
            picks = ", ".join(f"**{LABELS[k]} {amt:,}** {MONEY}" for k, amt in u["picks"].items())
            net = u["net"]
            if net > 0:
                outcome = f"**lụm {u['payout']:,}** {MONEY} (lời **{net:,}** {MONEY})"
            elif net < 0:
                outcome = f"**thua {-net:,}** {MONEY}"
            else:
                outcome = "**hòa vốn**"
            line = f"<@{uid}> đã cược {picks} và {outcome}"
            if size + len(line) > 1500:  # giữ dưới giới hạn 2000 ký tự của Discord
                lines.append(f"...và {len(items) - i} người khác")
                break
            lines.append(line)
            size += len(line) + 1
        summary = "\n".join(lines)

    return f"**Tổng kết Bầu Cua:**\n{summary}"


# ================= WEBHOOK =================
async def send_webhook_result(game: Game, dice: list[str], users: dict[int, dict]) -> None:
    if not WEBHOOK_URL or "XXXX" in WEBHOOK_URL:
        return
    embed = {
        "title": f"🎲 Kết quả ván Bầu Cua - Guild ID: {game.guild_id}",
        "description": f"**Kết quả:** {' '.join(FACES[d] for d in dice)}",
        "color": 0x2ECC71,
        "fields": [
            {"name": "Tổng người chơi", "value": str(len(users)), "inline": True},
            {"name": "Tổng tiền cược", "value": f"{sum(u['staked'] for u in users.values()):,}", "inline": True},
            {"name": "Tổng tiền trả", "value": f"{sum(u['payout'] for u in users.values()):,}", "inline": True},
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    payload = {"embeds": [embed], "username": "Bầu Cua Logger"}
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(WEBHOOK_URL, json=payload) as resp:
                if resp.status >= 400:
                    log.warning("Webhook Bầu Cua trả về HTTP %s", resp.status)
    except (aiohttp.ClientError, asyncio.TimeoutError):
        log.warning("Không gửi được webhook Bầu Cua", exc_info=True)


# ================= COG =================
@utils.setup_cog
class BauCua(utils.Cog):
    """Bầu Cua có cược bằng Components V2 (slash + prefix)."""

    def __init__(self, bot: commands.Bot):
        super().__init__(bot=bot)  # utils.Cog nhận bot dạng keyword-only
        self.bot = bot
        self._tasks: set[asyncio.Task] = set()

    def _spawn(self, coro) -> asyncio.Task:
        """Chạy nền nhưng giữ tham chiếu để task không bị dọn mất."""
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # ---------- Khôi phục sau khi bot sập/restart ----------
    async def cog_load(self) -> None:
        self._spawn(self.recover_all())

    async def recover_all(self) -> None:
        await self.bot.wait_until_ready()
        for cid_str, rec in list(_load_pending().items()):
            try:
                await self.recover(int(cid_str), rec)
            except Exception:
                log.exception("Lỗi khôi phục ván Bầu Cua kênh %s", cid_str)

    async def recover(self, channel_id: int, rec: dict) -> None:
        """Ván dở dang: chưa có kết quả thì hoàn tiền cược, có kết quả rồi thì trả nốt thưởng."""
        lines: list[str] = []
        if rec.get("state", "betting") == "betting":
            title = "⚠️ **VÁN TRƯỚC GIÁN ĐOẠN, ĐÃ HOÀN TIỀN CƯỢC** ⚠️"
            for b in list(rec.get("bets", [])):
                await Wallet.give(b["user_id"], b["amount"], "Hoàn tiền cược Bầu Cua (ván gián đoạn)")
                lines.append(f"<@{b['user_id']}> cược {LABELS.get(b['key'], b['key'])}: {b['amount']:,} {MONEY}")
                rec["bets"].remove(b)
                self._write_record(channel_id, rec)  # tránh hoàn trùng nếu lỗi giữa chừng
        else:
            title = "⚠️ **VÁN TRƯỚC GIÁN ĐOẠN, ĐÃ TRẢ NỐT TIỀN THƯỞNG** ⚠️"
            for uid_str, amount in list(rec.get("payouts", {}).items()):
                await Wallet.give(int(uid_str), amount, "Bầu Cua: trả thưởng bù (ván gián đoạn)")
                lines.append(f"<@{uid_str}> nhận {amount:,} {MONEY}")
                del rec["payouts"][uid_str]
                self._write_record(channel_id, rec)

        pending_remove(channel_id)
        channel = self.bot.get_channel(channel_id)
        if channel is not None and lines:
            try:
                await channel.send(
                    title + "\n" + "\n".join(lines), allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException:
                log.warning("Không gửi được thông báo khôi phục ở kênh %s", channel_id)

    @staticmethod
    def _write_record(channel_id: int, rec: dict) -> None:
        data = _load_pending()
        data[str(channel_id)] = rec
        _write_pending(data)

    # ---------- Lệnh ----------
    @commands.hybrid_command(
        name="baucua", aliases=["bc"], description="Mở ván Bầu Cua cho cả kênh cùng cược"
    )
    @commands.guild_only()
    async def baucua(self, ctx: commands.Context) -> None:
        channel = ctx.channel
        if channel.id in _GAMES:
            await ctx.send("Kênh này đang có ván Bầu Cua, chờ ván này xong nhé!", ephemeral=True)
            return

        game = Game(channel_id=channel.id, guild_id=ctx.guild.id)
        _GAMES[channel.id] = game
        finished = False
        temp_msgs: list[discord.Message] = []
        try:
            panel = await ctx.send(view=build_panel(game, False))

            # Đếm ngược: 3 tin riêng (tin chữ + 2 tin chỉ có emoji) để Discord phóng to emoji
            end_ts = int(time.time()) + BET_SECONDS
            e = [random.choice(ANIM_DICE) for _ in range(6)]
            temp_msgs.append(await channel.send(f"Đếm ngược: <t:{end_ts}:R>"))
            temp_msgs.append(await channel.send(" ".join(e[:3])))
            temp_msgs.append(await channel.send(" ".join(e[3:])))

            await asyncio.sleep(BET_SECONDS)

            # Khóa cược
            async with game.lock:
                game.open = False

            for m in temp_msgs:
                try:
                    await m.delete()
                except discord.HTTPException:
                    pass
            try:
                await panel.edit(view=build_panel(game, True))
            except discord.HTTPException:
                pass

            # Lắc kết quả SAU khi khóa cược (lúc này mới có bets để nhà cái chọn)
            dice = roll_dice_house(game)
            users = settle(game, dice)
            game.state = "settled"
            game.payouts = {uid: u["payout"] for uid, u in users.items() if u["payout"] > 0}
            pending_save(channel.id, game)  # từ đây nếu bot sập thì restart sẽ trả thưởng bù
            _HISTORY.setdefault(game.guild_id, deque(maxlen=HISTORY_SIZE)).appendleft(dice)
            self._spawn(send_webhook_result(game, dice, users))

            # Hiện dần từng con (lỗi hiển thị không được cản việc trả thưởng)
            try:
                reveal = await channel.send(f"# {LOADING_EMOJI} {LOADING_EMOJI} {LOADING_EMOJI}")
                await asyncio.sleep(1.5)
                await reveal.edit(content=f"# {FACES[dice[0]]} {LOADING_EMOJI} {LOADING_EMOJI}")
                await asyncio.sleep(1.5)
                await reveal.edit(content=f"# {FACES[dice[0]]} {FACES[dice[1]]} {LOADING_EMOJI}")
                await asyncio.sleep(1.5)
                await reveal.edit(content=f"# {FACES[dice[0]]} {FACES[dice[1]]} {FACES[dice[2]]}")
            except discord.HTTPException:
                log.warning("Lỗi hiển thị kết quả Bầu Cua", exc_info=True)

            # Trả thưởng (ghi lại từng người đã trả để lỡ sập không trả trùng)
            for uid, u in users.items():
                if u["payout"] > 0:
                    wins = ", ".join(dict.fromkeys(LABELS[k] for k in u["wins"]))
                    await Wallet.give(uid, u["payout"], f"Bầu Cua: trúng {wins} (gồm cả vốn)")
                    game.payouts.pop(uid, None)
                    pending_save(channel.id, game)

            try:
                await channel.send(
                    build_result(users), allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException:
                log.warning("Không gửi được tin tổng kết Bầu Cua", exc_info=True)
            finished = True

        except Exception:
            # Lỗi bất ngờ: xử lý ngay thay vì để tiền kẹt đến lần restart sau
            log.exception("Lỗi ván Bầu Cua ở kênh %s", channel.id)
            rec = _load_pending().get(str(channel.id))
            if rec is None:
                rec = game.to_record()
            try:
                await self.recover(channel.id, rec)
                finished = True
            except Exception:
                log.exception("Không khôi phục được ván Bầu Cua, giữ bản ghi để xử lý khi restart")
        finally:
            _GAMES.pop(channel.id, None)
            # Bot tắt giữa chừng (CancelledError) thì KHÔNG xóa bản ghi, lần khởi động sau sẽ hoàn tiền/trả thưởng
            if finished:
                pending_remove(channel.id)
