import asyncio
import json
import os
import random
import re
import time
import traceback
from dataclasses import dataclass, field

import discord
from discord.ext import commands

from wallet import Wallet

# ================= CẤU HÌNH =================
MAX_BET = 500_000
BET_PRESETS = (0, 10_000, 50_000, 100_000, 250_000, 500_000)
MONEY = "<:Money:1555101675985834054>"
MIN_PLAYERS = 2
MAX_PLAYERS = 8
START_CARDS = 7
LOBBY_TIMEOUT = 120      # giây chờ người chơi vào phòng
TURN_TIMEOUT = 60        # giây mỗi lượt
MAX_AFK = 2              # bỏ lượt (hết giờ) liên tiếp quá số này sẽ bị kick khỏi ván
PLUS_VALUES = ("draw2", "wild4")  # lá cộng: đánh chồng lên nhau được (cộng dồn)
WILD4_STRICT = False     # True: chỉ được đánh +4 khi không còn lá cùng màu hiện tại
EMOJI_PREFIX = "zen_"    # tên application emoji bắt đầu bằng zen_
PENDING_UNO_FILE = "pending_uno_games.json"

COLORS = ("red", "yellow", "green", "blue")
COLOR_VN = {"red": "Đỏ", "yellow": "Vàng", "green": "Xanh lá", "blue": "Xanh dương", "wild": "Đen"}
COLOR_ICON = {"red": "🟥", "yellow": "🟨", "green": "🟩", "blue": "🟦", "wild": "⬛"}
COLOR_BTN_STYLE = {"red": discord.ButtonStyle.danger, "yellow": discord.ButtonStyle.secondary,
                  "green": discord.ButtonStyle.success, "blue": discord.ButtonStyle.primary}
COLOR_ACCENT = {
    "red": discord.Color.red(), "yellow": discord.Color.gold(),
    "green": discord.Color.green(), "blue": discord.Color.blue(), "wild": discord.Color.dark_grey(),
}
NUMBERS = [str(i) for i in range(10)]
ACTIONS = ["skip", "reverse", "draw2"]
VALUE_ORDER = NUMBERS + ACTIONS + ["wild", "wild4"]
VALUE_TEXT = {"skip": "⛔", "reverse": "🔄", "draw2": "+2", "wild": "🌈", "wild4": "🌈+4"}
VALUE_VN = {"skip": "Cấm lượt", "reverse": "Đảo chiều", "draw2": "+2", "wild": "Đổi màu", "wild4": "+4 Đổi màu"}

Card = tuple[str, str]  # (color, value)

# ================= EMOJI (application emoji, tên bắt đầu bằng zen_) =================
UNO_EMOJIS: dict[Card, str] = {}
UNO_BACK_EMOJI: list[str] = [""]
UNO_UNPARSED: list[str] = []

_COLOR_ALIASES = {
    "red": "red", "r": "red", "yellow": "yellow", "y": "yellow",
    "green": "green", "g": "green", "blue": "blue", "b": "blue",
}
_VALUE_ALIASES = {str(i): str(i) for i in range(10)}
for _k in ("skip", "block", "s", "skipturn", "cam", "ban"): _VALUE_ALIASES[_k] = "skip"
for _k in ("reverse", "rev", "dao", "daochieu", "rv"): _VALUE_ALIASES[_k] = "reverse"
for _k in ("draw2", "drawtwo", "plus2", "p2", "d2", "2plus", "2draw", "draw", "plustwo"): _VALUE_ALIASES[_k] = "draw2"
_WILD_ALIASES = {"wild", "wildcard", "w", "color", "colorchange", "changecolor", "choosecolor", "chonmau", "joker", "wildchange"}
_WILD4_ALIASES = {"wild4", "wilddraw4", "wilddrawfour", "wildplus4", "w4", "plus4", "p4", "d4", "draw4",
                  "4plus", "wildfour", "wd4", "wildplusfour", "plusfour"}
_BACK_ALIASES = {"back", "cardback", "backcard", "deck", "unoback", "backuno", "mat", "cover"}


def parse_uno_emoji_name(name: str):
    """Đọc tên emoji (vd zen_red_5, zen_uno_b_skip, zen_wild4...) -> ('card', color, value) | ('back',) | None."""
    n = name.lower()
    if not n.startswith(EMOJI_PREFIX.rstrip("_")): return None
    n = n[len(EMOJI_PREFIX.rstrip("_")):].replace("+", "plus")
    tokens = [t for t in re.split(r"[_\-\s]+", n) if t and t not in ("uno", "card")]
    joined = "".join(tokens)
    if not joined: return None
    if joined in _BACK_ALIASES: return ("back",)
    if joined in _WILD4_ALIASES: return ("card", "wild", "wild4")
    if joined in _WILD_ALIASES: return ("card", "wild", "wild")
    for alias in sorted(_COLOR_ALIASES, key=len, reverse=True):
        color = _COLOR_ALIASES[alias]
        if joined.startswith(alias):
            value = _VALUE_ALIASES.get(joined[len(alias):])
            if value: return ("card", color, value)
        if joined.endswith(alias):
            value = _VALUE_ALIASES.get(joined[:-len(alias)])
            if value: return ("card", color, value)
    return None


async def load_uno_emojis(bot: commands.Bot) -> int:
    """Nạp emoji zen_* từ application emoji của bot. Trả về số lá đã khớp."""
    UNO_EMOJIS.clear()
    UNO_UNPARSED.clear()
    UNO_BACK_EMOJI[0] = ""
    for e in await bot.fetch_application_emojis():
        if not e.name.lower().startswith(EMOJI_PREFIX): continue
        parsed = parse_uno_emoji_name(e.name)
        if parsed is None:
            UNO_UNPARSED.append(e.name)
        elif parsed[0] == "back":
            UNO_BACK_EMOJI[0] = str(e)
        else:
            UNO_EMOJIS[(parsed[1], parsed[2])] = str(e)
    return len(UNO_EMOJIS)


def card_text(card: Card) -> str:
    """Emoji zen_ của lá bài; nếu chưa có thì dùng ký tự thay thế."""
    emoji = UNO_EMOJIS.get(card)
    if emoji: return emoji
    color, value = card
    if color == "wild": return f"🌈{'+4' if value == 'wild4' else ''}"
    return f"{COLOR_ICON[color]}{VALUE_TEXT.get(value, value)}"


def card_name(card: Card) -> str:
    color, value = card
    if color == "wild": return VALUE_VN[value]
    return f"{COLOR_VN[color]} {VALUE_VN.get(value, value)}"


def all_cards_expected() -> list[Card]:
    return [(c, v) for c in COLORS for v in NUMBERS + ACTIONS] + [("wild", "wild"), ("wild", "wild4")]


# ================= TRANG TRÍ GIAO DIỆN =================
RAINBOW = "🟥🟨🟩🟦🟥🟨🟩🟦"
SPARK = "✦"


def banner(color: str) -> str:
    """Dải màu trang trí theo màu hiện tại."""
    return COLOR_ICON[color] * 8 if color in COLORS else RAINBOW


def hand_bar(n: int) -> str:
    full = min(n, 10)
    return "▰" * full + "▱" * (10 - full) + ("+" if n > 10 else "")


def card_image_url(card: Card) -> str | None:
    """Link ảnh lớn của lá bài (lấy từ app emoji zen_) để làm thumbnail."""
    m = re.match(r"<(a?):\w+:(\d+)>", UNO_EMOJIS.get(card, ""))
    if not m: return None
    return f"https://cdn.discordapp.com/emojis/{m.group(2)}.{'gif' if m.group(1) else 'png'}?size=256&quality=lossless"


def group_hand(hand: list) -> str:
    """Xếp bài theo từng hàng màu cho dễ nhìn."""
    rows = []
    for color in (*COLORS, "wild"):
        cards = sorted((c for c in hand if c[0] == color), key=card_sort_key)
        if cards: rows.append(" ".join(card_text(c) for c in cards))
    return "\n".join(rows) or "—"


# ================= LOGIC UNO =================
def build_deck() -> list[Card]:
    deck: list[Card] = []
    for c in COLORS:
        deck.append((c, "0"))
        for v in NUMBERS[1:] + ACTIONS:
            deck += [(c, v), (c, v)]
    deck += [("wild", "wild")] * 4 + [("wild", "wild4")] * 4
    random.shuffle(deck)
    return deck


def card_sort_key(card: Card):
    color, value = card
    order = COLORS.index(color) if color in COLORS else 9
    return order, VALUE_ORDER.index(value)


@dataclass
class UnoPlayer:
    id: int
    hand: list = field(default_factory=list)
    afk: int = 0
    hand_view: object = None   # bảng "Bài của tôi" (ephemeral) đang mở, tự cập nhật theo ván


@dataclass
class UnoGame:
    host_id: int
    channel_id: int
    bet: int = 0
    players: list = field(default_factory=list)
    deck: list = field(default_factory=list)
    discard: list = field(default_factory=list)
    cur_color: str = "red"
    direction: int = 1
    turn: int = 0
    drawn_card: Card | None = None
    drawn_count: int = 0   # số lá vừa rút ở lần bấm Rút bài gần nhất
    pending_draw: int = 0   # số lá đang cộng dồn, người đến lượt phải rút hoặc đá lá cộng chồng lên
    started: bool = False
    finished: bool = False
    pot: int = 0
    log: list = field(default_factory=list)
    channel: object = None
    message: discord.Message | None = None
    view: object = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    # ---- tiện ích ----
    @property
    def top(self) -> Card: return self.discard[-1]
    def current(self) -> UnoPlayer: return self.players[self.turn]
    def get(self, uid: int) -> UnoPlayer | None:
        return next((p for p in self.players if p.id == uid), None)
    def add_log(self, text: str) -> None:
        self.log.append(text)
        del self.log[:-4]

    def can_play(self, card: Card, hand: list) -> bool:
        color, value = card
        if color == "wild":
            if value == "wild4" and WILD4_STRICT:
                return not any(c[0] == self.cur_color for c in hand)
            return True
        return color == self.cur_color or (self.top[0] != "wild" and value == self.top[1])

    def playable(self, player: UnoPlayer) -> list[Card]:
        hand = player.hand
        if self.pending_draw > 0:  # đang bị cộng dồn -> chỉ được đá lá cộng (bất kể màu)
            return [c for c in hand if c[1] in PLUS_VALUES]
        if self.drawn_card is not None:  # vừa rút -> chỉ được đánh đúng lá vừa rút
            return [self.drawn_card] if self.can_play(self.drawn_card, hand) else []
        return [c for c in hand if self.can_play(c, hand)]

    def _refill(self) -> None:
        """Cọc bài vô hạn: hết bài thì tự xáo bộ 108 lá mới."""
        if not self.deck: self.deck = build_deck()

    def draw(self, player: UnoPlayer, n: int = 1) -> list[Card]:
        got = []
        for _ in range(n):
            self._refill()
            card = self.deck.pop()
            player.hand.append(card)
            got.append(card)
        return got

    def advance(self, steps: int = 1) -> None:
        self.turn = (self.turn + self.direction * steps) % len(self.players)
        self.drawn_card = None

    def next_index(self) -> int:
        return (self.turn + self.direction) % len(self.players)

    # ---- bắt đầu ván ----
    def start(self) -> None:
        self.deck = build_deck()
        for p in self.players:
            p.hand = [self.deck.pop() for _ in range(START_CARDS)]
        while True:  # lá lật đầu tiên phải là lá số
            card = self.deck.pop()
            if card[1] in NUMBERS: break
            self.deck.insert(0, card)
        self.discard = [card]
        self.cur_color = card[0]
        self.direction = 1
        self.turn = 0
        self.drawn_card = None
        self.started = True
        self.add_log("Ván UNO bắt đầu!")

    # ---- đánh bài ----
    def play(self, player: UnoPlayer, card: Card, chosen_color: str | None) -> None:
        player.hand.remove(card)
        self.discard.append(card)
        del self.discard[:-1]  # chỉ cần nhớ lá trên cùng
        color, value = card
        self.cur_color = chosen_color if color == "wild" else color
        name = f"<@{player.id}> đánh {card_text(card)}"
        if color == "wild": name += f" → chọn **{COLOR_VN[self.cur_color]}**"
        self.add_log(name)

        if not player.hand:
            return  # thắng, không chuyển lượt
        if len(player.hand) == 1:
            self.add_log(f"<@{player.id}> hô **UNO!**")

        n = len(self.players)
        victim = self.players[self.next_index()]
        if value == "skip":
            self.add_log(f"<@{victim.id}> bị cấm lượt")
            self.advance(2)
        elif value == "reverse":
            self.direction *= -1
            if n == 2:
                self.add_log("Đảo chiều (2 người = cấm lượt)")
                self.advance(2)
            else:
                self.add_log("Đảo chiều")
                self.advance(1)
        elif value in PLUS_VALUES:
            self.pending_draw += 2 if value == "draw2" else 4
            if any(c[1] in PLUS_VALUES for c in victim.hand):
                # nạn nhân có lá cộng -> cho đá chồng lên, hoặc tự chọn rút
                self.add_log(f"Cộng dồn **+{self.pending_draw}** — <@{victim.id}> đá lá cộng hoặc rút")
                self.advance(1)
            else:
                # không có lá cộng -> cộng hết vào luôn và mất lượt
                self.draw(victim, self.pending_draw)
                self.add_log(f"<@{victim.id}> rút **{self.pending_draw}** lá và mất lượt")
                self.pending_draw = 0
                self.advance(2)
        else:
            self.advance(1)

    def take_penalty(self, player: UnoPlayer) -> int:
        """Người đang bị cộng dồn chọn rút toàn bộ số lá, mất lượt."""
        n = self.pending_draw
        self.draw(player, n)
        self.pending_draw = 0
        self.add_log(f"<@{player.id}> rút **{n}** lá và mất lượt")
        self.advance(1)
        return n

    def draw_for_turn(self, player: UnoPlayer) -> Card | None:
        """Người chơi bấm Rút bài: rút liên tục đến khi được lá đánh được, rồi đánh tiếp (hoặc bỏ lượt)."""
        count = 0
        card = None
        for _ in range(200):  # chặn vòng lặp vô hạn
            got = self.draw(player, 1)
            if not got: break
            count += 1
            if self.can_play(got[0], player.hand):
                card = got[0]
                break
        self.drawn_count = count
        if card is None:
            self.add_log(f"<@{player.id}> không rút được bài, qua lượt")
            self.advance(1)
            return None
        self.drawn_card = card
        self.add_log(f"<@{player.id}> rút {count} lá")
        return card

    def pass_turn(self, player: UnoPlayer) -> None:
        self.add_log(f"<@{player.id}> bỏ lượt")
        self.advance(1)

    def remove_player(self, uid: int) -> None:
        idx = next(i for i, p in enumerate(self.players) if p.id == uid)
        leaver = self.players.pop(idx)
        if not self.players: return
        if idx < self.turn:
            self.turn -= 1
        elif idx == self.turn:
            self.pending_draw = 0  # người đang bị cộng dồn rời ván -> huỷ phạt
            self.turn = (idx - (1 if self.direction == -1 else 0)) % len(self.players)
            self.drawn_card = None
        self.turn %= len(self.players)


# ================= QUẢN LÝ VÁN =================
_GAMES: dict[int, UnoGame] = {}          # channel_id -> game
_PLAYER_GAME: dict[int, UnoGame] = {}    # user_id -> game


def save_pending() -> None:
    data = {}
    for cid, g in _GAMES.items():
        if g.pot > 0 and not g.finished:
            data[str(cid)] = {"players": [p.id for p in g.players], "pot": g.pot, "channel_id": g.channel_id}
    try:
        with open(PENDING_UNO_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
    except Exception:
        pass


def _forget(game: UnoGame) -> None:
    game.finished = True
    _GAMES.pop(game.channel_id, None)
    for p in game.players:
        if _PLAYER_GAME.get(p.id) is game: _PLAYER_GAME.pop(p.id, None)
    save_pending()


async def refund_all(game: UnoGame, reason: str) -> None:
    if game.bet > 0:
        for p in game.players:
            await Wallet.give(p.id, game.bet, reason)


async def _publish(game: UnoGame, view: discord.ui.LayoutView, itr: discord.Interaction | None = None) -> None:
    """Cập nhật bảng bằng cách SỬA tin nhắn cũ (không gửi tin mới). Chỉ gửi mới nếu tin cũ đã bị xoá."""
    if itr is not None and not itr.response.is_done():
        await itr.response.edit_message(view=view)
        view.message = game.message
        return
    if game.message is not None:
        try:
            await game.message.edit(view=view)
            view.message = game.message
            return
        except Exception:
            pass
    if game.channel is not None:
        try:
            game.message = await game.channel.send(view=view)
            view.message = game.message
        except discord.HTTPException:
            pass


async def refresh_hands(game: UnoGame, skip_uid: int | None = None) -> None:
    """Tự sửa tin nhắn 'Bài của tôi' của mọi người theo trạng thái ván mới nhất (khỏi bấm nút lại)."""
    async def one(p: UnoPlayer) -> None:
        v = p.hand_view
        if v is None or p.id == skip_uid: return
        try:
            v.pending_wild = None
            v._render()
            await v.itr.edit_original_response(view=v)
        except Exception:  # token hết hạn (15 phút) hoặc tin bị xoá -> bỏ, người chơi bấm lại nút nếu cần
            p.hand_view = None
            v.stop()
    await asyncio.gather(*(one(p) for p in list(game.players)))
    if game.finished:
        for p in game.players:
            if p.hand_view is not None:
                p.hand_view.stop()
                p.hand_view = None


async def post_table(game: UnoGame, itr: discord.Interaction | None = None, timeout: float | None = None,
                     skip_uid: int | None = None) -> None:
    if game.finished: return
    if game.view is not None: game.view.stop()
    view = UnoTableView(game, timeout=timeout)
    game.view = view
    await _publish(game, view, itr)
    await refresh_hands(game, skip_uid)


async def repost_table(game: UnoGame) -> bool:
    """Gửi lại bảng ván xuống cuối kênh, xoá bảng cũ. Giữ nguyên thời gian còn lại của lượt (không reset giờ)."""
    if game.finished or not game.started: return False
    old = game.message
    remaining = TURN_TIMEOUT
    if game.view is not None:
        remaining = max(5.0, TURN_TIMEOUT - (time.monotonic() - game.view.created))
    game.message = None  # ép _publish gửi tin mới thay vì sửa tin cũ
    await post_table(game, timeout=remaining)
    if game.message is None:  # gửi thất bại -> giữ lại tin cũ
        game.message = old
        return False
    if old is not None:
        try: await old.delete()
        except Exception: pass
    return True


async def end_game(game: UnoGame, winner_id: int | None, reason: str) -> None:
    """Kết thúc ván: trả pot cho người thắng và hiển thị bảng cuối."""
    if game.finished: return
    pot = game.pot
    players = list(game.players)
    _forget(game)
    if winner_id is not None and pot > 0:
        await Wallet.give(winner_id, pot, "Thắng UNO")
    if winner_id is not None:
        result = f"## ♛ <@{winner_id}> ♛\n**CHIẾN THẮNG!**" + (f"  Nhận **{pot:,}** {MONEY}" if pot > 0 else "")
    else:
        result = "**Ván kết thúc.**"
    result += f"\n-# {reason}"
    if game.view is not None:
        game.view.stop()
    view = UnoTableView(game, final=result, final_players=players)
    game.view = view
    await _publish(game, view)
    await refresh_hands(game)


# ================= GIAO DIỆN =================
class UnoTableView(discord.ui.LayoutView):
    """Bảng công khai của ván: lá trên cùng, danh sách người chơi, nút xem bài."""

    def __init__(self, game: UnoGame, final: str | None = None, final_players: list | None = None,
                 timeout: float | None = None):
        super().__init__(timeout=None if final else (timeout or TURN_TIMEOUT))
        self.created = time.monotonic()
        self.game = game
        self.final = final
        self.final_players = final_players
        self.message: discord.Message | None = None
        self.hand_btn = discord.ui.Button(label="Bài của tôi", style=discord.ButtonStyle.primary)
        self.hand_btn.callback = self.on_hand
        self.leave_btn = discord.ui.Button(label="Bỏ cuộc", style=discord.ButtonStyle.secondary)
        self.leave_btn.callback = self.on_leave
        self._render()

    def _render(self) -> None:
        g = self.game
        self.clear_items()
        cur = g.cur_color
        players = self.final_players if self.final else g.players
        arrow = "Xuôi  ➜" if g.direction == 1 else "Ngược  ⬅"

        if self.final:
            ranked = sorted(players, key=lambda p: len(p.hand))
            medals = ["♛", "◈", "◈", "◈", "◈", "◈", "◈", "◈"]
            rows = "\n".join(f"{medals[i]} <@{p.id}> — **{len(p.hand)}** lá còn lại" for i, p in enumerate(ranked))
            top_text = f"{banner('wild')}\n# {SPARK} KẾT THÚC {SPARK}\n{self.final}"
            body = [discord.ui.TextDisplay(content=top_text), discord.ui.Separator(),
                    discord.ui.TextDisplay(content=f"**❖ Bảng xếp hạng ❖**\n{rows}")]
        else:
            head = (f"# {SPARK} U N O {SPARK}\n"
                    f"-# ◆ Lượt của <@{g.current().id}> ◆\n"
                    f"**Màu:** {COLOR_ICON[cur]} **{COLOR_VN[cur]}**\n"
                    f"**Chiều:** {arrow}")
            if g.pending_draw:
                head += f"\n⚠ **Cộng dồn: +{g.pending_draw}**"
            img = card_image_url(g.top)
            if img:
                top = discord.ui.Section(discord.ui.TextDisplay(content=head), accessory=discord.ui.Thumbnail(media=img))
            else:
                top = discord.ui.TextDisplay(content=f"{head}\n## {card_text(g.top)}")

            lines = []
            for i, p in enumerate(players):
                mark = "▶" if i == g.turn else "•"
                uno = "  『**UNO!**』" if len(p.hand) == 1 else ""
                lines.append(f"{mark} <@{p.id}>  `{hand_bar(len(p.hand))}` **{len(p.hand)}**{uno}")
            log = "\n".join(f"◦ {x}" for x in g.log[-4:]) or "◦ —"
            body = [
                discord.ui.TextDisplay(content=banner(cur)),
                top,
                discord.ui.Separator(),
                discord.ui.TextDisplay(content="**❖ Người chơi ❖**\n" + "\n".join(lines)),
                discord.ui.Separator(),
                discord.ui.TextDisplay(content="**✧ Diễn biến ✧**\n" + log),
                discord.ui.TextDisplay(content=f"-# ◈ Pot {g.pot:,} {MONEY}  ◈  Cọc bài vô hạn  ◈  {TURN_TIMEOUT}s/lượt"),
                discord.ui.ActionRow(self.hand_btn, self.leave_btn),
            ]
        self.add_item(discord.ui.Container(*body, accent_colour=COLOR_ACCENT[cur]))

    async def on_hand(self, itr: discord.Interaction) -> None:
        g = self.game
        if g.finished or g.get(itr.user.id) is None:
            return await itr.response.send_message("Bạn không có trong ván UNO này!", ephemeral=True)
        me = g.get(itr.user.id)
        old = me.hand_view
        view = UnoHandView(g, itr.user.id)
        view.itr = itr
        await itr.response.send_message(view=view, ephemeral=True)
        me.hand_view = view
        if old is not None:  # gộp: xoá bảng bài cũ, chỉ giữ 1 bảng tự cập nhật
            old.stop()
            try: await old.itr.delete_original_response()
            except Exception: pass

    async def on_leave(self, itr: discord.Interaction) -> None:
        g = self.game
        async with g.lock:
            if g.finished or g.get(itr.user.id) is None:
                return await itr.response.send_message("Bạn không có trong ván UNO này!", ephemeral=True)
            await itr.response.defer()
            await _remove_and_continue(g, itr.user.id, "bỏ cuộc")

    async def on_timeout(self) -> None:
        g = self.game
        if g.finished or g.view is not self: return
        try:
            async with g.lock:
                if g.finished or g.view is not self: return
                player = g.current()
                player.afk += 1
                if player.afk > MAX_AFK:
                    await _remove_and_continue(g, player.id, "bị kick vì treo máy")
                    return
                g.add_log(f"<@{player.id}> hết giờ, tự rút bài")
                if g.pending_draw:
                    g.take_penalty(player)
                elif g.drawn_card is not None:
                    g.advance(1)
                else:
                    g.draw_for_turn(player)
                    if g.drawn_card is not None: g.advance(1)
                await post_table(g)
        except Exception:
            traceback.print_exc()


async def _remove_and_continue(game: UnoGame, uid: int, why: str) -> None:
    """Gỡ 1 người khỏi ván (đã giữ khoá game.lock). Còn 1 người thì người đó thắng."""
    game.add_log(f"<@{uid}> {why}")
    game.remove_player(uid)
    _PLAYER_GAME.pop(uid, None)
    if len(game.players) <= 1:
        winner = game.players[0].id if game.players else None
        await end_game(game, winner, "Đối thủ đã rời ván.")
    else:
        save_pending()
        await post_table(game)


class UnoHandView(discord.ui.LayoutView):
    """Bài của riêng người chơi (ephemeral): chọn lá để đánh, rút bài, chọn màu khi đánh Wild."""

    def __init__(self, game: UnoGame, uid: int):
        super().__init__(timeout=None)  # sống suốt ván, tự cập nhật theo bảng chính
        self.game = game
        self.uid = uid
        self.itr: discord.Interaction | None = None
        self.pending_wild: Card | None = None
        self._render()

    # ---- dựng giao diện ----
    def _render(self, note: str | None = None) -> None:
        g = self.game
        self.clear_items()
        me = g.get(self.uid)
        if g.finished or me is None:
            self.add_item(discord.ui.Container(discord.ui.TextDisplay(content="Ván UNO đã kết thúc hoặc bạn không còn trong ván.")))
            return

        my_turn = g.current().id == self.uid
        cur = g.cur_color
        header = (f"{banner(cur)}\n# {SPARK} BÀI CỦA BẠN {SPARK}\n-# {len(me.hand)} lá trên tay\n\n"
                  f"{group_hand(me.hand)}")
        if my_turn:
            status = (f"**◆ ĐẾN LƯỢT BẠN ◆**\nLá trên cùng: {card_text(g.top)}   •   Màu: {COLOR_ICON[cur]} **{COLOR_VN[cur]}**")
        else:
            status = f"-# ◇ Đang chờ <@{g.current().id}> đánh ◇\nLá trên cùng: {card_text(g.top)}   •   Màu: {COLOR_ICON[cur]} **{COLOR_VN[cur]}**"
        if my_turn and g.pending_draw:
            status += (f"\n⚠ Bạn đang bị cộng **+{g.pending_draw}** — đá lá cộng (+2/+4) để chuyển cho người sau, "
                       f"hoặc rút {g.pending_draw} lá.")
        if note: status += f"\n✧ {note}"
        children: list = [discord.ui.TextDisplay(content=header), discord.ui.Separator(),
                          discord.ui.TextDisplay(content=status)]

        if my_turn and self.pending_wild is not None:
            row = discord.ui.ActionRow()
            for c in COLORS:
                btn = discord.ui.Button(label=COLOR_VN[c], style=COLOR_BTN_STYLE[c])
                btn.callback = self._make_color_cb(c)
                row.add_item(btn)
            children += [discord.ui.TextDisplay(content="**❖ Chọn màu mới ❖**"), row]
        elif my_turn:
            playable = g.playable(me)
            uniq: dict[Card, int] = {}
            for c in sorted(playable, key=card_sort_key): uniq[c] = uniq.get(c, 0) + 1
            if uniq:
                options = []
                for c, n in list(uniq.items())[:25]:
                    options.append(discord.SelectOption(
                        label=card_name(c), value=f"{c[0]}|{c[1]}", emoji=UNO_EMOJIS.get(c),
                        description=f"Có {n} lá" if n > 1 else None))
                select = discord.ui.Select(placeholder="✦ Chọn lá bài để đánh…", options=options)
                select.callback = self._on_select
                children.append(discord.ui.ActionRow(select))
            row = discord.ui.ActionRow()
            if g.drawn_card is None:
                label = f"Rút {g.pending_draw} lá" if g.pending_draw else "Rút bài"
                draw = discord.ui.Button(label=label, style=discord.ButtonStyle.primary)
                draw.callback = self._on_draw
                row.add_item(draw)
            else:
                skip = discord.ui.Button(label="Bỏ lượt", style=discord.ButtonStyle.secondary)
                skip.callback = self._on_pass
                row.add_item(skip)
            children.append(row)
        self.add_item(discord.ui.Container(*children, accent_colour=COLOR_ACCENT[cur]))

    # ---- kiểm tra ----
    async def interaction_check(self, itr: discord.Interaction) -> bool:
        if itr.user.id != self.uid:
            await itr.response.send_message("Đây không phải bài của bạn!", ephemeral=True)
            return False
        self.itr = itr  # token mới nhất để còn tự sửa tin nhắn này khi ván thay đổi
        return True

    def _can_act(self) -> bool:
        g = self.game
        return (not g.finished) and g.get(self.uid) is not None and g.current().id == self.uid

    async def _stale(self, itr: discord.Interaction) -> None:
        self.pending_wild = None
        self._render("Trạng thái ván đã thay đổi.")
        await itr.response.edit_message(view=self)

    # ---- hành động ----
    async def _on_select(self, itr: discord.Interaction) -> None:
        color, value = itr.data["values"][0].split("|")
        card: Card = (color, value)
        async with self.game.lock:
            g = self.game
            me = g.get(self.uid)
            if not self._can_act() or card not in me.hand or card not in g.playable(me):
                return await self._stale(itr)
            if color == "wild":
                self.pending_wild = card
                self._render()
                return await itr.response.edit_message(view=self)
            await self._do_play(itr, card, None)

    def _make_color_cb(self, chosen: str):
        async def cb(itr: discord.Interaction) -> None:
            async with self.game.lock:
                g = self.game
                me = g.get(self.uid)
                card = self.pending_wild
                if not self._can_act() or card is None or card not in me.hand:
                    return await self._stale(itr)
                await self._do_play(itr, card, chosen)
        return cb

    async def _do_play(self, itr: discord.Interaction, card: Card, chosen: str | None) -> None:
        g = self.game
        me = g.get(self.uid)
        me.afk = 0
        self.pending_wild = None
        g.play(me, card, chosen)
        self._render()
        await itr.response.edit_message(view=self)
        if not me.hand:
            return await end_game(g, me.id, f"<@{me.id}> đã đánh hết bài!")
        await post_table(g, skip_uid=self.uid)

    async def _on_draw(self, itr: discord.Interaction) -> None:
        async with self.game.lock:
            g = self.game
            if not self._can_act() or g.drawn_card is not None:
                return await self._stale(itr)
            me = g.get(self.uid)
            me.afk = 0
            if g.pending_draw:
                n = g.take_penalty(me)
                self._render(f"Bạn đã rút {n} lá.")
            else:
                drawn = g.draw_for_turn(me)
                self._render(f"Bạn rút {g.drawn_count} lá, được {card_text(drawn)}: đánh luôn hoặc bỏ lượt." if drawn else "Không rút được bài, tự qua lượt.")
            await itr.response.edit_message(view=self)
            await post_table(g, skip_uid=self.uid)

    async def _on_pass(self, itr: discord.Interaction) -> None:
        async with self.game.lock:
            g = self.game
            if not self._can_act() or g.drawn_card is None:
                return await self._stale(itr)
            me = g.get(self.uid)
            me.afk = 0
            g.pass_turn(me)
            self._render()
            await itr.response.edit_message(view=self)
            await post_table(g, skip_uid=self.uid)


class UnoLobbyView(discord.ui.LayoutView):
    def __init__(self, cog: "UnoCog", game: UnoGame):
        super().__init__(timeout=LOBBY_TIMEOUT)
        self.cog = cog
        self.game = game
        self.message: discord.Message | None = None
        self.join_btn = discord.ui.Button(label="Tham gia", style=discord.ButtonStyle.success)
        self.join_btn.callback = self.on_join
        self.leave_btn = discord.ui.Button(label="Rời phòng", style=discord.ButtonStyle.secondary)
        self.leave_btn.callback = self.on_leave
        self.start_btn = discord.ui.Button(label="Bắt đầu", style=discord.ButtonStyle.primary)
        self.start_btn.callback = self.on_start
        self.cancel_btn = discord.ui.Button(label="Huỷ phòng", style=discord.ButtonStyle.danger)
        self.cancel_btn.callback = self.on_cancel
        self._render()

    def _render(self, closed: str | None = None) -> None:
        g = self.game
        self.clear_items()
        rows = []
        for i, p in enumerate(g.players):
            rows.append(f"{'♛' if p.id == g.host_id else '◈'} <@{p.id}>" + ("  *(chủ phòng)*" if p.id == g.host_id else ""))
        for _ in range(max(0, MIN_PLAYERS - len(g.players))):
            rows.append("◇ *đang chờ người chơi…*")
        slots = "●" * len(g.players) + "○" * (MAX_PLAYERS - len(g.players))
        bet_line = (f"◆ Cược mỗi người: **{g.bet:,}** {MONEY}\n◆ Tổng pot: **{g.pot:,}** {MONEY}"
                    if g.bet else "◆ Chế độ **chơi vui** (không cược)")
        head = (f"{RAINBOW}\n# {SPARK} U N O {SPARK}\n-# ◆ Phòng chờ ◆\n\n{bet_line}")
        players = f"**❖ Người chơi ❖**  `{slots}` {len(g.players)}/{MAX_PLAYERS}\n" + "\n".join(rows)
        rules = (f"-# ✧ {START_CARDS} lá mỗi người  ✧  Cọc bài vô hạn  ✧  {TURN_TIMEOUT}s/lượt\n"
                 f"-# ✧ Đánh cùng màu hoặc cùng số  ✧  Cấm lượt • Đảo chiều • +2 • Đổi màu • +4  ✧  Hết bài là thắng")
        children = [discord.ui.TextDisplay(content=head), discord.ui.Separator(),
                    discord.ui.TextDisplay(content=players), discord.ui.TextDisplay(content=rules)]
        if closed:
            children += [discord.ui.Separator(), discord.ui.TextDisplay(content=closed)]
        else:
            options = [
                discord.SelectOption(
                    label="Chơi vui (không cược)" if a == 0 else f"{a:,}", value=str(a), default=(a == g.bet),
                    emoji=MONEY if a else None)
                for a in BET_PRESETS
            ]
            bet_select = discord.ui.Select(placeholder="✦ Chủ phòng chọn mức cược (tối đa 500,000)", options=options)
            bet_select.callback = self.on_bet
            children += [discord.ui.Separator(), discord.ui.ActionRow(bet_select),
                         discord.ui.ActionRow(self.join_btn, self.leave_btn, self.start_btn, self.cancel_btn)]
        self.add_item(discord.ui.Container(*children, accent_colour=discord.Color.red()))

    async def on_bet(self, itr: discord.Interaction) -> None:
        g = self.game
        async with g.lock:
            if g.started or g.finished: return await itr.response.send_message("Phòng đã đóng.", ephemeral=True)
            if itr.user.id != g.host_id:
                return await itr.response.send_message("Chỉ chủ phòng mới chọn được mức cược!", ephemeral=True)
            if len(g.players) > 1:
                return await itr.response.send_message("Đã có người vào phòng nên không đổi mức cược được nữa.", ephemeral=True)
            new = min(int(itr.data["values"][0]), MAX_BET)
            if new != g.bet:
                if g.bet: await Wallet.give(g.host_id, g.bet, "Hoàn cược UNO (đổi mức cược)")
                if new and not await Wallet.take(g.host_id, new, "Cược UNO"):
                    if g.bet: await Wallet.take(g.host_id, g.bet, "Cược UNO")
                    return await itr.response.send_message(f"Bạn không đủ **{new:,}** {MONEY} để cược!", ephemeral=True)
                g.bet = new
                g.pot = new
                save_pending()
            self._render()
            await itr.response.edit_message(view=self)

    async def on_join(self, itr: discord.Interaction) -> None:
        g = self.game
        async with g.lock:
            if g.started or g.finished: return await itr.response.send_message("Phòng đã đóng.", ephemeral=True)
            if g.get(itr.user.id): return await itr.response.send_message("Bạn đã ở trong phòng rồi!", ephemeral=True)
            if len(g.players) >= MAX_PLAYERS: return await itr.response.send_message("Phòng đã đầy!", ephemeral=True)
            if itr.user.id in _PLAYER_GAME:
                return await itr.response.send_message("Bạn đang ở trong một ván UNO khác!", ephemeral=True)
            if g.bet and not await Wallet.take(itr.user.id, g.bet, "Cược UNO"):
                return await itr.response.send_message(f"Bạn không đủ **{g.bet:,}** {MONEY} để vào phòng!", ephemeral=True)
            g.players.append(UnoPlayer(itr.user.id))
            g.pot += g.bet
            _PLAYER_GAME[itr.user.id] = g
            save_pending()
            self._render()
            await itr.response.edit_message(view=self)

    async def on_leave(self, itr: discord.Interaction) -> None:
        g = self.game
        async with g.lock:
            if g.started or g.finished: return await itr.response.send_message("Phòng đã đóng.", ephemeral=True)
            if not g.get(itr.user.id): return await itr.response.send_message("Bạn không ở trong phòng!", ephemeral=True)
            if itr.user.id == g.host_id:
                return await itr.response.send_message("Chủ phòng hãy bấm **Huỷ phòng** để đóng phòng.", ephemeral=True)
            g.players = [p for p in g.players if p.id != itr.user.id]
            g.pot -= g.bet
            _PLAYER_GAME.pop(itr.user.id, None)
            if g.bet: await Wallet.give(itr.user.id, g.bet, "Hoàn cược UNO (rời phòng)")
            save_pending()
            self._render()
            await itr.response.edit_message(view=self)

    async def on_cancel(self, itr: discord.Interaction) -> None:
        g = self.game
        if itr.user.id != g.host_id:
            return await itr.response.send_message("Chỉ chủ phòng mới huỷ được!", ephemeral=True)
        async with g.lock:
            if g.started or g.finished: return await itr.response.send_message("Phòng đã đóng.", ephemeral=True)
            await refund_all(g, "Hoàn cược UNO (huỷ phòng)")
            _forget(g)
            self.stop()
            self._render("Chủ phòng đã huỷ phòng. Đã hoàn cược cho mọi người.")
            await itr.response.edit_message(view=self)

    async def on_start(self, itr: discord.Interaction) -> None:
        g = self.game
        if itr.user.id != g.host_id:
            return await itr.response.send_message("Chỉ chủ phòng mới bắt đầu được!", ephemeral=True)
        async with g.lock:
            if g.started or g.finished: return await itr.response.send_message("Phòng đã đóng.", ephemeral=True)
            if len(g.players) < MIN_PLAYERS:
                return await itr.response.send_message(f"Cần ít nhất {MIN_PLAYERS} người!", ephemeral=True)
            g.start()
            self.stop()
            await post_table(g, itr)  # sửa luôn tin nhắn phòng chờ thành bảng ván

    async def on_timeout(self) -> None:
        g = self.game
        if g.started or g.finished: return
        try:
            async with g.lock:
                if g.started or g.finished: return
                await refund_all(g, "Hoàn cược UNO (phòng hết giờ)")
                _forget(g)
                self._render("Phòng chờ hết giờ. Đã hoàn cược cho mọi người.")
                if self.message: await self.message.edit(view=self)
        except Exception:
            traceback.print_exc()


# ================= COG =================
def parse_amount(text: str) -> int | None:
    t = text.strip().lower().replace(",", "").replace(" ", "")
    mult = 1
    if t.endswith("k"): mult, t = 1_000, t[:-1]
    elif t.endswith("m"): mult, t = 1_000_000, t[:-1]
    return int(t) * mult if t.isdigit() else None


class UnoCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.loop.create_task(self._startup())

    async def _startup(self) -> None:
        await self.bot.wait_until_ready()
        try:
            n = await load_uno_emojis(self.bot)
            print(f"Emoji UNO sẵn sàng: {n}/{len(all_cards_expected())} lá khớp với app emoji {EMOJI_PREFIX}*")
            if UNO_UNPARSED: print("Emoji zen_ chưa nhận diện được:", ", ".join(UNO_UNPARSED[:30]))
        except Exception:
            print("Lỗi khi nạp emoji UNO:")
            traceback.print_exc()
        await self._refund_pending()

    async def _refund_pending(self) -> None:
        if not os.path.exists(PENDING_UNO_FILE): return
        try:
            with open(PENDING_UNO_FILE, "r", encoding="utf-8") as f:
                content = f.read()
            if not content.strip(): return
            data = json.loads(content)
        except Exception:
            return
        ok = True
        for info in data.values():
            try:
                players = [int(x) for x in info["players"]]
                pot = int(info["pot"])
                share = pot // max(len(players), 1)
                for uid in players:
                    await Wallet.give(uid, share, "Hoàn tiền UNO (bot restart gián đoạn)")
                channel = self.bot.get_channel(info.get("channel_id"))
                if channel:
                    try:
                        await channel.send(f"**VÁN UNO BỊ GIÁN ĐOẠN**\nBot vừa khởi động lại. Đã hoàn **{share:,}** {MONEY} cho mỗi người chơi.")
                    except Exception:
                        pass
            except Exception:
                ok = False
        if ok:
            try:
                with open(PENDING_UNO_FILE, "w", encoding="utf-8") as f: json.dump({}, f)
            except Exception:
                pass

    @commands.hybrid_command(name="uno", description="Mở phòng chơi UNO (có thể cược)")
    async def uno(self, ctx: commands.Context, bet: str = "0") -> None:
        if ctx.guild is None:
            return await ctx.send("UNO chỉ chơi được trong server!", ephemeral=True)
        game = _GAMES.get(ctx.channel.id)
        if game is not None and not game.finished:
            if game.started and game.get(ctx.author.id) is not None:
                # ván đang chơi bị trôi tin nhắn -> xoá bảng cũ, gửi bảng mới xuống cuối kênh
                if ctx.interaction is not None:
                    await ctx.defer(ephemeral=True)
                async with game.lock:
                    ok = await repost_table(game)
                if ctx.interaction is not None:
                    return await ctx.send("Đã gửi lại bảng UNO." if ok else "Không gửi lại được bảng.", ephemeral=True)
                try: await ctx.message.delete()  # xoá luôn tin nhắn lệnh cho gọn kênh
                except Exception: pass
                return
            return await ctx.send("Kênh này đang có một ván UNO rồi!", ephemeral=True)
        if ctx.author.id in _PLAYER_GAME:
            return await ctx.send("Bạn đang ở trong một ván UNO khác!", ephemeral=True)

        amount = parse_amount(bet)
        if amount is None or amount < 0:
            return await ctx.send(f"Số tiền cược không hợp lệ! VD: `/uno 10000` hoặc `/uno 0` để chơi vui (tối đa {MAX_BET:,}).", ephemeral=True)
        amount = min(amount, MAX_BET)
        if amount and not await Wallet.take(ctx.author.id, amount, "Cược UNO"):
            return await ctx.send(f"Bạn không đủ {MONEY} để cược **{amount:,}**!", ephemeral=True)

        game = UnoGame(host_id=ctx.author.id, channel_id=ctx.channel.id, bet=amount)
        game.players.append(UnoPlayer(ctx.author.id))
        game.pot = amount
        game.channel = ctx.channel
        _GAMES[ctx.channel.id] = game
        _PLAYER_GAME[ctx.author.id] = game
        save_pending()

        view = UnoLobbyView(self, game)
        msg = await ctx.send(view=view)
        view.message = msg
        game.message = msg

    @commands.command(name="unoemoji", hidden=True)
    @commands.is_owner()
    async def unoemoji(self, ctx: commands.Context) -> None:
        """Nạp lại emoji zen_ và báo lá nào còn thiếu."""
        n = await load_uno_emojis(self.bot)
        missing = [card_name(c) for c in all_cards_expected() if c not in UNO_EMOJIS]
        lines = [f"Khớp **{n}/{len(all_cards_expected())}** lá • mặt sau: {'có' if UNO_BACK_EMOJI[0] else 'chưa có'}"]
        if missing: lines.append("Thiếu: " + ", ".join(missing[:30]) + (" …" if len(missing) > 30 else ""))
        if UNO_UNPARSED: lines.append("Tên zen_ chưa đọc được: `" + "`, `".join(UNO_UNPARSED[:25]) + "`")
        await ctx.send("\n".join(lines))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(UnoCog(bot))
