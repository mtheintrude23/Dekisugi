import aiohttp
import discord
import random
import asyncio
import io
import json
import os
import traceback
from dataclasses import dataclass, field
from discord.ext import commands

from wallet import Wallet

# ================= CẤU HÌNH =================
MAX_BET = 500_000_00
DEALER_STAND_AT = 18     # nhà cái (<16 nút hay bất kỳ ≤18) phải rút liên tục cho tới khi QUÁ 18 nút (>=19) mới được dừng
PVP_FORCED_STAND_AT = 16  # PvP: người chưa chơi mà đối thủ đã quắc/dằn dơ thì phải rút cho tới khi QUÁ 16 nút (>=17) mới lật bài
MIN_STAND_POINTS = 17  # dằn (dừng) mà dưới số nút này = "dằn dơ" -> mất tiền
NGU_LINH_CARDS = 5      # đủ 5 lá...
NGU_LINH_MIN = 16       # ...không quá 21 và hơn 16 nút (>16) = Ngũ Linh
NGU_LINH_MULT = 3       # Ngũ Linh: nhận x3 tiền cược
XI_DACH_MULT = 2        # Xì Dách (21 nút): nhận x2 tiền cược
NGU_LINH_REROLL = 0.5   # xác suất lá bài tạo ra Ngũ Linh bị đổi sang lá khác (0 = giữ nguyên, 1 = gần như không bao giờ ra)
XI_DACH_REDEAL = 0.4    # xác suất chia lại 2 lá đầu nếu người chơi chia trúng Xì Dách (0 = giữ nguyên)
# --- Chế độ solo (đấu với Nhà cái) ---
PLAYER_BUST_SAVE = 0.35  # solo: lá rút làm người chơi QUẮC có 35% bị đổi sang lá an toàn (cứu 13/14/15/16 khỏi bốc toàn JQK)
DEALER_CHASE = True      # nhà cái còn bài rút tiếp: điểm thấp hơn người chơi thì rút tiếp (vd 18 vs 20 -> rút), không dằn cứng ở 17
DEALER_MAX_CARDS = 5     # nhà cái rút tối đa bao nhiêu lá
DEALER_LUCKY_21 = 0.2    # khi nhà cái rút mà có lá làm đúng 21 thì 20% ưu tiên lấy lá đó (còn lại = "nhả", rút bình thường)
DEALER_BUST_SAVE = 0.15  # lá làm nhà cái quắc có 15% bị đổi sang lá an toàn
XI_DACH_TWO_CARDS_ONLY = True  # True = chỉ tính Xì Dách khi 21 nút bằng đúng 2 lá (A + 10/J/Q/K)

SUITS = ['♠', '♥', '♦', '♣']
RANKS = ['A', '2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K']

# ================= EMOJI LÁ BÀI =================
EMOJI_PREFIX = "bj_"
CARD_EMOJI_DIR = "/home/container/card_emojis"

_SUIT_ORDER = {'♠': 0, '♣': 1, '♥': 2, '♦': 3}
_SUIT_LETTER = {'♠': 's', '♣': 'c', '♥': 'h', '♦': 'd'}

_CARD_SPECS: list[tuple[str, str | None, str | None]] = [(f"{EMOJI_PREFIX}back", None, None)]
for _suit in ('♠', '♣', '♥', '♦'):
    for _rank in RANKS:
        _CARD_SPECS.append((f"{EMOJI_PREFIX}{_rank.lower()}{_SUIT_LETTER[_suit]}", _rank, _suit))

CARD_EMOJIS: list[str] = ['🂠'] + [f"`{r}{s}`" for _, r, s in _CARD_SPECS[1:]]

COPY_FROM_SOURCE = True
SOURCE_EMOJIS = [
    '<:cardback:457084762230751254>',
    '<:as:457412291457974272>', '<:2s:457412287372722176>', '<:3s:457412291382738954>',
    '<:4s:457412290988343296>', '<:5s:457412291059646465>', '<:6s:457412291303047208>',
    '<:7s:457412291302916096>', '<:8s:457412291004989441>', '<:9s:457412291378413578>',
    '<:10s:457412291093069826>', '<:js:457412291881598988>', '<:qs:457412292007690251>',
    '<:ks:457412292015816720>',
    '<:ac:457412292238114826>', '<:2c:457412287389630475>', '<:3c:457412291764420608>',
    '<:4c:457412291290464267>', '<:5c:457412291655106561>', '<:6c:457412292166811659>',
    '<:7c:457412292083187743>', '<:8c:457412291780935691>', '<:9c:457412291651043329>',
    '<:10c:457412291877404674>', '<:jc:457412292359880716>', '<:qc:457412292469063682>',
    '<:kc:457412292577853441>',
    '<:ah:457412292972249093>', '<:2h:457412292766597140>', '<:3h:457412292758470659>',
    '<:4h:457412293056266250>', '<:5h:457412293223776287>', '<:6h:457412292993351682>',
    '<:7h:457412293232164865>', '<:8h:457412293207130123>', '<:9h:457412293253267466>',
    '<:10h:457412293236621312>', '<:jh:457412293039226892>', '<:qh:802675572836532254>',
    '<:kh:457412293261524997>',
    '<:ad:802675572143554601>', '<:2d:457412292116611084>', '<:3d:457412292938563604>',
    '<:4d:457412292775116800>', '<:5d:457412293244747791>', '<:6d:457412293068718103>',
    '<:7d:457412293253267476>', '<:8d:457412292976574476>', '<:9d:457412293257330688>',
    '<:10d:457412292871585794>', '<:jd:457412292917854223>', '<:qd:457412292980637729>',
    '<:kd:802675572428767294>',
]

ANIMATE_DEALER_REVEAL = True
SOURCE_EMOJIS_F = [
    '<a:asf:467565463950458890>', '<a:2sf:467565461886992394>', '<a:3sf:467565462092382208>', '<a:4sf:467565462864265228>', '<a:5sf:467565463304536085>', '<a:6sf:467565463938007051>', '<a:7sf:467565463703126016>', '<a:8sf:467565464000659486>', '<a:9sf:802675578586136598>', '<a:10sf:802675577214861342>', '<a:jsf:467565463753195520>', '<a:qsf:802675578427539526>', '<a:ksf:467565463639949313>',
    '<a:acf:467565462566338561>', '<a:2cf:467565449736093696>', '<a:3cf:467565457566859265>', '<a:4cf:467565460401946654>', '<a:5cf:467565461010251778>', '<a:6cf:467565462868197376>', '<a:7cf:467565460892942357>', '<a:8cf:467565463333765130>', '<a:9cf:467565463262461963>', '<a:10cf:467565463996465162>', '<a:jcf:467565462163685396>', '<a:qcf:467565463757520896>', '<a:kcf:467565462775922697>',
    '<a:ahf:467565462063022110>', '<a:2hf:467565456463495169>', '<a:3hf:467565459756154890>', '<a:4hf:467565462335782932>', '<a:5hf:467565460422918145>', '<a:6hf:467565460590690315>', '<a:7hf:467565460938948608>', '<a:8hf:467565461517762560>', '<a:9hf:467565461895118877>', '<a:10hf:467565463317250049>', '<a:jhf:467565461702443008>', '<a:qhf:467565462902013972>', '<a:khf:467565462192914433>',
    '<a:adf:467565463992401920>', '<a:2df:467565459756285962>', '<a:3df:467565462071410708>', '<a:4df:467565462180593665>', '<a:5df:467565463195484180>', '<a:6df:467565463556325376>', '<a:7df:467565463170187264>', '<a:8df:467565464017436672>', '<a:9df:467565463518314497>', '<a:10df:467565463979687947>', '<a:jdf:467565463631691784>', '<a:qdf:467565463665115138>', '<a:kdf:467565463891607573>',
]
CARD_EMOJIS_F: list[str | None] = [None] * len(_CARD_SPECS)

_FONT_CANDIDATES = [
    "DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]

def _font(size: int):
    from PIL import ImageFont
    for path in _FONT_CANDIDATES:
        try: return ImageFont.truetype(path, size)
        except OSError: continue
    return ImageFont.load_default(size)

def _draw_suit(d, suit: str, cx: float, cy: float, s: float, color) -> None:
    if suit == '♦':
        d.polygon([(cx, cy - s), (cx + s * 0.75, cy), (cx, cy + s), (cx - s * 0.75, cy)], fill=color)
    elif suit == '♥':
        r = s * 0.5
        d.ellipse([cx - s, cy - s * 0.8, cx, cy - s * 0.8 + 2 * r], fill=color)
        d.ellipse([cx, cy - s * 0.8, cx + s, cy - s * 0.8 + 2 * r], fill=color)
        d.polygon([(cx - s * 0.98, cy - s * 0.2), (cx + s * 0.98, cy - s * 0.2), (cx, cy + s)], fill=color)
    elif suit == '♠':
        r = s * 0.5
        d.ellipse([cx - s, cy - s * 0.1, cx, cy - s * 0.1 + 2 * r], fill=color)
        d.ellipse([cx, cy - s * 0.1, cx + s, cy - s * 0.1 + 2 * r], fill=color)
        d.polygon([(cx - s * 0.98, cy + s * 0.3), (cx + s * 0.98, cy + s * 0.3), (cx, cy - s)], fill=color)
        d.polygon([(cx, cy + s * 0.3), (cx - s * 0.35, cy + s), (cx + s * 0.35, cy + s)], fill=color)
    else:  # ♣
        r = s * 0.42
        for dx, dy in ((0, -s * 0.5), (-s * 0.55, s * 0.2), (s * 0.55, s * 0.2)):
            d.ellipse([cx + dx - r, cy + dy - r, cx + dx + r, cy + dy + r], fill=color)
        d.polygon([(cx, cy), (cx - s * 0.35, cy + s), (cx + s * 0.35, cy + s)], fill=color)

def render_card_png(rank: str | None, suit: str | None) -> bytes:
    from PIL import Image, ImageDraw
    w, h = 100, 140
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, w - 1, h - 1], 12, fill=(252, 252, 250), outline=(60, 60, 60), width=3)
    if rank is None:
        d.rounded_rectangle([7, 7, w - 8, h - 8], 8, fill=(40, 70, 140))
        for x in range(14, w - 12, 15):
            for y in range(14, h - 12, 15):
                d.ellipse([x, y, x + 7, y + 7], fill=(90, 120, 190))
    else:
        color = (214, 40, 40) if suit in ('♥', '♦') else (25, 25, 25)
        font = _font(54 if len(rank) < 2 else 44)
        d.text((w / 2, 40), rank, font=font, fill=color, anchor="mm")
        _draw_suit(d, suit, w / 2, 98, 26, color)
    square = Image.new("RGBA", (h, h), (0, 0, 0, 0))
    square.alpha_composite(img, ((h - w) // 2, 0))
    square = square.resize((128, 128), Image.LANCZOS)
    buf = io.BytesIO()
    square.save(buf, "PNG")
    return buf.getvalue()

async def _download_emoji(source: str) -> bytes:
    pe = discord.PartialEmoji.from_str(source)
    if pe.id is None: raise ValueError(f"Emoji không hợp lệ: {source}")
    ext = "gif" if pe.animated else "png"
    url = f"https://cdn.discordapp.com/emojis/{pe.id}.{ext}?size=128"
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as resp:
            resp.raise_for_status()
            return await resp.read()

async def _get_png(name: str, rank, suit, source: str | None, animated: bool = False) -> bytes | None:
    path = os.path.join(CARD_EMOJI_DIR, f"{name}.{'gif' if animated else 'png'}")
    if os.path.isfile(path):
        with open(path, "rb") as f: return f.read()
    if source:
        try: return await _download_emoji(source)
        except Exception: pass
    if animated: return None
    return await asyncio.to_thread(render_card_png, rank, suit)

async def ensure_card_emojis(bot: commands.Bot, *, force: bool = False) -> int:
    existing = {e.name: e for e in await bot.fetch_application_emojis()}
    created = 0
    for idx, (name, rank, suit) in enumerate(_CARD_SPECS):
        emoji = existing.get(name)
        if emoji is not None and force:
            try: await emoji.delete()
            except discord.HTTPException: pass
            emoji = None
        if emoji is None:
            try:
                png = await _get_png(name, rank, suit, SOURCE_EMOJIS[idx] if COPY_FROM_SOURCE else None)
                emoji = await bot.create_application_emoji(name=name, image=png)
                created += 1
                await asyncio.sleep(0.4)
            except Exception: continue
        CARD_EMOJIS[idx] = str(emoji)

    for idx, (name, rank, suit) in enumerate(_CARD_SPECS):
        if idx == 0: continue
        aname = name + "f"
        emoji = existing.get(aname)
        if emoji is not None and force:
            try: await emoji.delete()
            except discord.HTTPException: pass
            emoji = None
        if emoji is None:
            try:
                gif = await _get_png(aname, rank, suit, SOURCE_EMOJIS_F[idx - 1] if COPY_FROM_SOURCE else None, animated=True)
                if gif is None: continue
                emoji = await bot.create_application_emoji(name=aname, image=gif)
                created += 1
                await asyncio.sleep(0.4)
            except Exception: continue
        CARD_EMOJIS_F[idx] = str(emoji)
    return created

HIT_EMOJI = '👊'
STAND_EMOJI = '🛑'

PENDING_BLACKJACK_FILE = "/home/container/pending_blackjack_games.json"
PENDING_PVP_FILE = "/home/container/pending_pvp_blackjack.json"

_GAMES: dict[int, 'BlackjackGame'] = {}  
_VIEWS: dict[int, 'BlackjackView'] = {}  
_PVP_GAMES: dict[int, 'BlackjackPvPGame'] = {} 

def save_pending_games() -> None:
    data = {}
    for uid, game in _GAMES.items():
        data[str(uid)] = {"bet": game.bet, "channel_id": game.channel_id, "message_id": game.message_id}
    try:
        with open(PENDING_BLACKJACK_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
    except Exception: pass

def clear_pending_games() -> None:
    try:
        with open(PENDING_BLACKJACK_FILE, "w", encoding="utf-8") as f:
            json.dump({}, f)
    except Exception: pass

def save_pvp_pending_games() -> None:
    data = {}
    for uid, game in _PVP_GAMES.items():
        data[str(uid)] = {"p1_id": game.p1_id, "p2_id": game.p2_id, "bet": game.bet, "channel_id": game.channel_id}
    try:
        with open(PENDING_PVP_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
    except Exception: pass

def clear_pvp_pending_games() -> None:
    try:
        with open(PENDING_PVP_FILE, "w", encoding="utf-8") as f:
            json.dump({}, f)
    except Exception: pass

# ================= LOGIC BÀI =================
def build_deck() -> list[tuple[str, str]]:
    deck = [(rank, suit) for suit in SUITS for rank in RANKS]
    random.shuffle(deck)
    return deck

def card_str(card: tuple[str, str], animated: bool = False) -> str:
    rank, suit = card
    idx = _SUIT_ORDER[suit] * 13 + RANKS.index(rank) + 1
    if animated and CARD_EMOJIS_F[idx]: return CARD_EMOJIS_F[idx]
    return CARD_EMOJIS[idx]

def card_point(card: tuple[str, str]) -> int:
    rank, _ = card
    if rank == 'A': return 11
    if rank in ('J', 'Q', 'K'): return 10
    return int(rank)

def hand_value(hand: list[tuple[str, str]]) -> int:
    total, aces = 0, 0
    for rank, _ in hand:
        if rank == 'A':
            aces += 1; total += 11
        elif rank in ('J', 'Q', 'K'): total += 10
        else: total += int(rank)
    while total > 21 and aces > 0:
        total -= 10; aces -= 1
    return total

def is_ngu_linh(hand: list[tuple[str, str]]) -> bool:
    p = hand_value(hand)
    return len(hand) == NGU_LINH_CARDS and NGU_LINH_MIN < p <= 21

def is_xi_dach(hand: list[tuple[str, str]]) -> bool:
    if hand_value(hand) != 21: return False
    return len(hand) == 2 if XI_DACH_TWO_CARDS_ONLY else True

def draw_opening_hand(deck: list) -> list[tuple[str, str]]:
    """Chia 2 lá đầu. Nếu trúng Xì Dách thì có XI_DACH_REDEAL xác suất bị chia lại 1 lần."""
    hand = [deck.pop(), deck.pop()]
    if is_xi_dach(hand) and random.random() < XI_DACH_REDEAL:
        deck.extend(hand)
        random.shuffle(deck)
        hand = [deck.pop(), deck.pop()]
    return hand

def _swap_for(deck: list, card: tuple[str, str], ok) -> tuple[str, str]:
    """Tìm trong deck 1 lá thoả ok(lá); nếu có thì đổi chỗ (lá cũ trả về bộ bài) và trả về lá mới."""
    for i in range(len(deck) - 1, -1, -1):
        if ok(deck[i]):
            deck[i], card = card, deck[i]
            break
    return card

def draw_player_card(deck: list, hand: list, bust_save: float = 0.0) -> tuple[str, str]:
    """Rút 1 lá cho người chơi.
    - bust_save: xác suất lá làm QUẮC bị đổi sang lá an toàn (chỉ dùng cho solo, PvP để 0 cho công bằng).
    - Nếu lá đó tạo thành Ngũ Linh thì có NGU_LINH_REROLL xác suất bị đổi sang lá khác."""
    card = deck.pop()
    if hand_value(hand + [card]) > 21 and random.random() < bust_save:
        card = _swap_for(deck, card, lambda c: hand_value(hand + [c]) <= 21)
    if is_ngu_linh(hand + [card]) and random.random() < NGU_LINH_REROLL:
        card = _swap_for(deck, card, lambda c: not is_ngu_linh(hand + [c]))
    return card

def draw_dealer_card(deck: list, dealer: list) -> tuple[str, str]:
    """Rút 1 lá cho nhà cái: ưu tiên lá làm đúng 21, hạn chế quắc, thỉnh thoảng mới 'nhả'."""
    if random.random() < DEALER_LUCKY_21:
        for i in range(len(deck) - 1, -1, -1):
            if hand_value(dealer + [deck[i]]) == 21:
                deck[i], deck[-1] = deck[-1], deck[i]
                return deck.pop()
    card = deck.pop()
    if hand_value(dealer + [card]) > 21 and random.random() < DEALER_BUST_SAVE:
        card = _swap_for(deck, card, lambda c: hand_value(dealer + [c]) <= 21)
    return card

def dealer_should_hit(dealer: list, player_points: int) -> bool:
    """Dealer must draw until reaching over 18 points, or until busting/max cards."""
    d = hand_value(dealer)
    if d >= 21 or len(dealer) >= DEALER_MAX_CARDS: return False
    if d <= 18: return True  # Draw until over 18
    return DEALER_CHASE and d < player_points

def dealer_must_draw(dealer: list, deck: list) -> bool:
    """Rút bắt buộc: nhà cái <= DEALER_STAND_AT nút thì phải rút tiếp (kể cả khi người chơi đã quắc/dằn dơ)."""
    return bool(deck) and len(dealer) < DEALER_MAX_CARDS and hand_value(dealer) <= DEALER_STAND_AT

def draw_delay(bet: int) -> float:
    """Thời gian chờ giữa 2 lần rút (cược càng cao càng hồi hộp)."""
    return 1.0 + min(1.0, bet / MAX_BET) * 4.0

def parse_amount(text: str) -> int | None:
    t = text.strip().lower().replace(",", "").replace(" ", "")
    mult = 1
    if t.endswith("k"): mult, t = 1_000, t[:-1]
    elif t.endswith("m"): mult, t = 1_000_000, t[:-1]
    return int(t) * mult if t.isdigit() else None

@dataclass
class BlackjackGame:
    player_id: int
    bet: int
    deck: list = field(default_factory=list)
    player: list = field(default_factory=list)
    dealer: list = field(default_factory=list)
    channel_id: int = None
    message_id: int = None
    resumed: bool = False   
    orphaned: bool = False

@dataclass
class BlackjackPvPGame:
    p1_id: int
    p2_id: int
    bet: int
    deck: list = field(default_factory=list)
    p1: list = field(default_factory=list)
    p2: list = field(default_factory=list)
    channel_id: int = None
    message_id: int = None
    turn: int = 1
    p1_finished: bool = False  # Track if player 1 finished their turn
    p2_finished: bool = False  # Track if player 2 finished their turn
    p1_bust_reason: str = None  # Store bust reason to display when both finish
    p2_bust_reason: str = None  # Store bust reason to display when both finish

# ================= UI (COMPONENTS V2) =================
class BlackjackView(discord.ui.LayoutView):
    def __init__(self, game: BlackjackGame):
        super().__init__(timeout=60)
        self.game = game
        self.message: discord.Message | None = None

        self.hit_btn = discord.ui.Button(label="Rút bài", emoji=HIT_EMOJI, style=discord.ButtonStyle.primary)
        self.hit_btn.callback = self.on_hit
        self.stand_btn = discord.ui.Button(label="Dừng", emoji=STAND_EMOJI, style=discord.ButtonStyle.danger)
        self.stand_btn.callback = self.on_stand
        self._render()

    async def interaction_check(self, itr: discord.Interaction) -> bool:
        if itr.user.id != self.game.player_id:
            await itr.response.send_message("Đây không phải ván Blackjack của bạn!", ephemeral=True)
            return False
        return True

    def _render(self, *, result: str | None = None, color: discord.Color = discord.Color.blurple(), revealing: bool = False) -> None:
        self.clear_items()
        game = self.game
        finished = result is not None

        if finished or revealing:
            dealer_cards = " ".join(card_str(c, animated=ANIMATE_DEALER_REVEAL) for c in game.dealer)
            dealer_points = str(hand_value(game.dealer))
        else:
            dealer_cards = f"{card_str(game.dealer[0])} {CARD_EMOJIS[0]}"
            dealer_points = f"{card_point(game.dealer[0])}+?"

        player_cards = " ".join(card_str(c) for c in game.player)
        player_points = hand_value(game.player)

        children = [
            discord.ui.TextDisplay(
                content=(
                    f"### Xì Dách Zenova\n"
                    f"-# {'**Ván đã kết thúc**' if finished else ('**Tiếp tục ván xì dách trước đó**' if game.resumed else '**Ván đang diễn ra**')} - Cược: **{game.bet:,}** ZenCash"
                )
            ),
            discord.ui.Separator(),
            discord.ui.TextDisplay(content=f"**Nhà cái** `[{dealer_points}]`\n{dealer_cards}"),
            discord.ui.Separator(),
            discord.ui.TextDisplay(content=f"**Bạn** `[{player_points}]`\n{player_cards}"),
            discord.ui.Separator(),
        ]

        if finished:
            children.append(discord.ui.TextDisplay(content=result))
        elif not revealing:
            children.append(discord.ui.ActionRow(self.hit_btn, self.stand_btn))

        self.add_item(discord.ui.Container(*children, accent_colour=color))

    async def _push(self) -> None:
        if not self.message: return
        try: await self.message.edit(view=self)
        except discord.NotFound:
            try:
                self.message = await self.message.channel.send(view=self)
                self.game.message_id = self.message.id
                save_pending_games()
            except: pass
        except: pass

    async def on_hit(self, itr: discord.Interaction) -> None:
        if self.hit_btn.disabled: return
        self.hit_btn.disabled = True
        self.stand_btn.disabled = True
        await itr.response.defer()
        game = self.game
        if game.deck: game.player.append(draw_player_card(game.deck, game.player, PLAYER_BUST_SAVE))
        
        points = hand_value(game.player)
        if points >= 21 or is_ngu_linh(game.player):
            await self.finish()
        else:
            self.hit_btn.disabled = False
            self.stand_btn.disabled = False
            self._render()
            await self._push()

    async def on_stand(self, itr: discord.Interaction) -> None:
        if self.stand_btn.disabled: return
        self.hit_btn.disabled = True
        self.stand_btn.disabled = True
        await itr.response.defer()
        await self.finish()

    async def on_timeout(self) -> None:
        if self.game.player_id in _GAMES:
            try: await self.finish()
            except: pass

    async def _settle(self) -> tuple[str, discord.Color]:
        game = self.game
        p = hand_value(game.player)
        ngu_linh = is_ngu_linh(game.player)
        xi_dach = is_xi_dach(game.player)
        dan_do = p < MIN_STAND_POINTS and not ngu_linh

        # Nhà cái LUÔN lật bài và rút cho đủ, kể cả khi người chơi đã quắc / dằn dơ / Ngũ Linh
        normal_play = not dan_do and not ngu_linh and p <= 21
        self._render(revealing=True)
        await self._push()
        await asyncio.sleep(1.0)

        while True:
            if not game.deck: break
            if normal_play:
                if not dealer_should_hit(game.dealer, p): break
            elif not dealer_must_draw(game.dealer, game.deck): break
            game.dealer.append(draw_dealer_card(game.deck, game.dealer))
            await asyncio.sleep(draw_delay(game.bet))
            self._render(revealing=True)
            await self._push()

        d = hand_value(game.dealer)

        if ngu_linh: outcome = 'ngu_linh'
        elif dan_do: outcome = 'lose'
        elif p > 21: outcome = 'lose'
        elif xi_dach: outcome = 'push' if d == 21 else 'xi_dach'
        elif d > 21 or p > d: outcome = 'win'
        elif p == d: outcome = 'push'
        else: outcome = 'lose'

        if outcome == 'ngu_linh':
            payout = game.bet * NGU_LINH_MULT
            await Wallet.give(game.player_id, payout, "Ngũ Linh Blackjack")
            text = f"<a:ClapPepe:1557006498213662821> **Chúc mừng!** Bạn đã dính **NGŨ LINH** – quá cháy! **🔥 Chúc mừng may mắn**, nhận thưởng **{payout:,}** ZenCash!"
            color = discord.Color.gold()
        elif outcome == 'xi_dach':
            payout = game.bet * XI_DACH_MULT
            await Wallet.give(game.player_id, payout, "Xì Dách Blackjack")
            text = f"<a:ClapPepe:1557006498213662821> **Chúc mừng!** Bạn đã đạt **XÌ DÁCH** – quá may mắn! 🔥 Nhận thưởng **{payout:,}** ZenCash!"
            color = discord.Color.gold()
        elif outcome == 'win':
            payout = game.bet * 2
            await Wallet.give(game.player_id, payout, "Thắng Blackjack")
            text = f"<a:ClapPepe:1557006498213662821> **Bạn đã thắng ván này!** 🏆 Chúc mừng chiến thắng, nhận thưởng **{payout:,}** ZenCash (lời **{game.bet:,}**)."
            color = discord.Color.green()
        elif outcome == 'push':
            await Wallet.give(game.player_id, game.bet, "Hoà Blackjack")
            text = f"**🤝 Hòa rồi!** Hai bên ngang điểm, ván này không ai thắng không ai thua! ⚖️"
            color = discord.Color.light_grey()
        else:
            if dan_do: text = f"**🙈 DẰN NON!** Mới **{p}** chưa đủ tuổi đã dằn, gan đâu mà gan thế? Bay **{game.bet:,}** ZenCash nhé em! 😂"
            else: text = f"**💀 EM ƠI, VÁN NÀY HƠI ĐAU!** Thua mất **{game.bet:,}** ZenCash rồi, lần sau gỡ lại nha! 😂"
            color = discord.Color.red()

        _GAMES.pop(game.player_id, None)
        _VIEWS.pop(game.player_id, None)
        save_pending_games()
        self.stop()
        return text, color

    async def finish(self) -> None:
        result_text, color = await self._settle()
        self._render(result=result_text, color=color)
        await self._push()


# ================= UI PvP =================
class PvPPlayView(discord.ui.LayoutView):
    def __init__(self, game: 'BlackjackPvPGame', public_view: 'BlackjackPvPView'):
        super().__init__(timeout=120)
        self.game = game
        self.public_view = public_view
        self.player_id = game.p1_id if game.turn == 1 else game.p2_id
        
        self.hit_btn = discord.ui.Button(label="Rút bài", emoji=HIT_EMOJI, style=discord.ButtonStyle.primary)
        self.hit_btn.callback = self.on_hit
        self.stand_btn = discord.ui.Button(label="Dừng", emoji=STAND_EMOJI, style=discord.ButtonStyle.danger)
        self.stand_btn.callback = self.on_stand
        self._render()

    def _render(self, finished_text=None):
        self.clear_items()
        hand = self.game.p1 if self.player_id == self.game.p1_id else self.game.p2
        pts = hand_value(hand)
        cards = " ".join(card_str(c) for c in hand)
        
        text = f"### Bài của bạn (ẩn)\n{cards}\nĐiểm: **{pts}**"
        if finished_text:
            text += f"\n{finished_text}"
            self.add_item(discord.ui.Container(discord.ui.TextDisplay(content=text)))
        else:
            self.hit_btn.disabled = (pts >= 21)
            self.add_item(discord.ui.Container(
                discord.ui.TextDisplay(content=text),
                discord.ui.Separator(),
                discord.ui.ActionRow(self.hit_btn, self.stand_btn)
            ))

    async def on_hit(self, itr: discord.Interaction):
        if itr.user.id != self.player_id: return
        game = self.game
        hand = game.p1 if self.player_id == game.p1_id else game.p2
        if game.deck: hand.append(draw_player_card(game.deck, hand))
        pts = hand_value(hand)
        
        try:
            if pts > 21:
                self._render(finished_text="**💀 EM ƠI, QUẮC MỘT PHÁT BAY MÀU!** Quá 21 nút rồi, đi theo gió luôn! 😂")
                await itr.response.edit_message(view=self)
            elif is_ngu_linh(hand):
                self._render(finished_text="**🔥 NGŨ LINH XUẤT HIỆN!** Em quá đỏ, ván này chốt đơn húp đậm rồi! 🤑")
                await itr.response.edit_message(view=self)
            elif pts == 21:
                self._render(finished_text="**🎯 21 NÚT! **Em vừa chạm đúng mốc, khỏi rút thêm kẻo thành chuyện! 😎 Ván chơi tự động dừng.")
                await itr.response.edit_message(view=self)
            else:
                self._render()
                await itr.response.edit_message(view=self)
        except discord.HTTPException:
            pass

        if pts > 21:
            await self.public_view.finish(winner_id=game.p2_id if self.player_id == game.p1_id else game.p1_id, reason="💀 Quá 21 nút — em rút hơi quá tay rồi!", auto_draw=True)
        elif is_ngu_linh(hand):
            await self.public_view.finish(winner_id=self.player_id, reason="🔥 5 lá nhưng tổng không quá 21 — đúng bài Ngũ Linh!")
        elif pts == 21:
            await self.public_view.next_turn()
        else:
            await self.public_view.update_public()

    async def on_stand(self, itr: discord.Interaction):
        if itr.user.id != self.player_id: return
        game = self.game
        hand = game.p1 if self.player_id == game.p1_id else game.p2
        pts = hand_value(hand)
        
        try:
            if pts < MIN_STAND_POINTS:
                self._render(finished_text=f"**🙈 DẰN NON RỒI EM ƠI!** Mới **{pts}** nút đã dằn, gan đâu mà dằn sớm thế! 😂")
                await itr.response.edit_message(view=self)
            else:
                self._render(finished_text="🛑 Bạn đã dừng. Chờ đối thủ.")
                await itr.response.edit_message(view=self)
        except discord.HTTPException:
            pass

        if pts < MIN_STAND_POINTS:
            await self.public_view.finish(winner_id=game.p2_id if self.player_id == game.p1_id else game.p1_id, reason="🙅 DẰN DƠ! Dằn non thế em, chưa gì đã rén rồi! 😂", auto_draw=True)
        else:
            await self.public_view.next_turn()


class BlackjackPvPView(discord.ui.LayoutView):
    def __init__(self, game: BlackjackPvPGame):
        super().__init__(timeout=120)
        self.game = game
        self.message = None
        self.status: str | None = None   # dòng trạng thái khi đang tự rút bài
        self.finishing = False

        self.play_btn = discord.ui.Button(label="Xem bài và chơi", style=discord.ButtonStyle.success, emoji="👀")
        self.play_btn.callback = self.on_play
        self._render()

    def _render(self, result=None, color=discord.Color.blurple()):
        self.clear_items()
        game = self.game
        finished = result is not None
        
        p1_count = len(game.p1)
        p2_count = len(game.p2)
        
        p1_info = f"**<@{game.p1_id}>** - {p1_count} lá bài"
        p2_info = f"**<@{game.p2_id}>** - {p2_count} lá bài"
        
        if finished:
            p1_pts = hand_value(game.p1)
            p2_pts = hand_value(game.p2)
            p1_info += f" `[{p1_pts}]` " + " ".join(card_str(c) for c in game.p1)
            p2_info += f" `[{p2_pts}]` " + " ".join(card_str(c) for c in game.p2)
            turn_text = "**Ván đã kết thúc**"
        else:
            current = game.p1_id if game.turn == 1 else game.p2_id
            turn_text = "Đang rút bài..." if self.status else f"Lượt của <@{current}>. Hãy bấm nút bên dưới để xem bài."
            
        children = [
            discord.ui.TextDisplay(content=f"### Xì Dách PvP\n-# Cược mỗi người: **{game.bet:,}** ZenCash | {turn_text}"),
            discord.ui.Separator(),
            discord.ui.TextDisplay(content=p1_info),
            discord.ui.Separator(),
            discord.ui.TextDisplay(content=p2_info),
            discord.ui.Separator(),
        ]
        
        if finished:
            children.append(discord.ui.TextDisplay(content=result))
        elif self.status:
            children.append(discord.ui.TextDisplay(content=self.status))
        else:
            children.append(discord.ui.ActionRow(self.play_btn))
            
        self.add_item(discord.ui.Container(*children, accent_colour=color))

    async def interaction_check(self, itr: discord.Interaction) -> bool:
        current_player_id = self.game.p1_id if self.game.turn == 1 else self.game.p2_id
        if itr.user.id != current_player_id:
            await itr.response.send_message("Hiện tại không phải lượt của bạn!", ephemeral=True)
            return False
        return True

    async def on_play(self, itr: discord.Interaction):
        play_view = PvPPlayView(self.game, self)
        await itr.response.send_message(view=play_view, ephemeral=True)

    async def update_public(self):
        self._render()
        try: await self.message.edit(view=self)
        except: pass

    async def next_turn(self):
        game = self.game
        if game.turn == 1:
            game.turn = 2
            self._render()
            try: await self.message.edit(view=self)
            except: pass
        else:
            await self.finish()

    async def _auto_draw(self, hand: list, player_id: int) -> None:
        """Người chơi chưa kịp chơi (đối thủ đã quắc/dằn dơ) phải rút từ từ tới khi QUÁ PVP_FORCED_STAND_AT nút."""
        game = self.game
        if hand_value(hand) > PVP_FORCED_STAND_AT: return
        self.status = f"⏳ <@{player_id}> đang rút bài cho đủ tuổi (phải trên **{PVP_FORCED_STAND_AT}** nút)..."
        await self.update_public()
        await asyncio.sleep(1.0)
        while (hand_value(hand) <= PVP_FORCED_STAND_AT and len(hand) < NGU_LINH_CARDS and game.deck):
            hand.append(draw_player_card(game.deck, hand))
            await asyncio.sleep(draw_delay(game.bet))
            await self.update_public()
        self.status = None

    async def finish(self, winner_id=None, reason=None, auto_draw: bool = False):
        game = self.game
        self.finishing = True

        # Đối thủ quắc / dằn dơ ở lượt 1 -> người lượt 2 vẫn phải rút cho đủ rồi mới lật bài
        if auto_draw and winner_id and game.turn == 1:
            await self._auto_draw(game.p2, game.p2_id)
            if hand_value(game.p2) > 21 and reason:
                reason += f"\n(<@{game.p2_id}> rút tiếp cũng quắc, nhưng ai quắc/dằn dơ trước thì thua trước.)"

        if winner_id is None:
            p1_pts = hand_value(game.p1)
            p2_pts = hand_value(game.p2)
            p1_xi_dach = is_xi_dach(game.p1)
            p2_xi_dach = is_xi_dach(game.p2)
            p1_final = 22 if p1_xi_dach else (21 if p1_pts == 21 else p1_pts)
            p2_final = 22 if p2_xi_dach else (21 if p2_pts == 21 else p2_pts)
            
            if p1_final > p2_final: winner_id = game.p1_id
            elif p2_final > p1_final: winner_id = game.p2_id
            else: winner_id = 0

        if winner_id == game.p1_id:
            await Wallet.give(game.p1_id, game.bet * 2, "Thắng Blackjack PvP")
            result = f"<a:ClapPepe:1557006498213662821> **<@{game.p1_id}> ĂN TRỌN VÁN!** Nhận ngay **{game.bet * 2:,}** ZenCash, quá cháy! 🔥"
            if reason: result += f"\nLý do: {reason}"
            color = discord.Color.green()
        elif winner_id == game.p2_id:
            await Wallet.give(game.p2_id, game.bet * 2, "Thắng Blackjack PvP")
            result = f"🎉 **<@{game.p2_id}> CHỐT VÁN!** Ăn **{game.bet * 2:,}** ZenCash, hôm nay đỏ dữ vậy em! 🔥"
            if reason: result += f"\nLý do: {reason}"
            color = discord.Color.green()
        else:
            await Wallet.give(game.p1_id, game.bet, "Hoà Blackjack PvP")
            await Wallet.give(game.p2_id, game.bet, "Hoà Blackjack PvP")
            result = f"🤝 **HÒA KÈO!** Không ai ăn ai, cả hai cùng nhận lại **{game.bet:,}** ZenCash. 😎"
            if reason: result += f"\nLý do: {reason}"
            color = discord.Color.light_grey()
            
        _PVP_GAMES.pop(game.p1_id, None)
        _VIEWS.pop(game.p1_id, None)
        save_pvp_pending_games()
        
        self._render(result=result, color=color)
        try: await self.message.edit(view=self)
        except: pass
        self.stop()

    async def on_timeout(self):
        if self.finishing: return
        if self.game.p1_id in _PVP_GAMES:
            try: await self.finish(winner_id=0, reason="Hết giờ")
            except: pass


class PvPChallengeView(discord.ui.LayoutView):
    def __init__(self, cog, p1: discord.Member, p2: discord.Member, bet: int):
        super().__init__(timeout=60)
        self.cog = cog
        self.p1 = p1
        self.p2 = p2
        self.bet = bet
        self.message = None

        self.accept_btn = discord.ui.Button(label="Chấp nhận thách đấu", style=discord.ButtonStyle.success, emoji="⚔️")
        self.accept_btn.callback = self.on_accept
        self.cancel_btn = discord.ui.Button(label="Hủy", style=discord.ButtonStyle.danger, emoji="✖️")
        self.cancel_btn.callback = self.on_cancel
        self._render()

    def _render(self, text_override: str = None):
        self.clear_items()
        if text_override:
            self.add_item(discord.ui.Container(discord.ui.TextDisplay(content=text_override)))
        else:
            text = discord.ui.TextDisplay(content=f"### ⚔️ Thách đấu Blackjack PvP\n<@{self.p1.id}> thách đấu <@{self.p2.id}> với mức cược **{self.bet:,}** ZenCash!\n-# <@{self.p2.id}> hãy bấm nút **Chấp nhận** để bắt đầu!")
            self.add_item(discord.ui.Container(text, discord.ui.Separator(), discord.ui.ActionRow(self.accept_btn, self.cancel_btn)))

    async def interaction_check(self, itr: discord.Interaction) -> bool:
        if itr.user.id not in (self.p1.id, self.p2.id):
            await itr.response.send_message("Đây không phải lời thách đấu của bạn!", ephemeral=True)
            return False
        return True

    async def on_cancel(self, itr: discord.Interaction):
        if itr.user.id == self.p1.id or itr.user.id == self.p2.id:
            self.stop()
            self._render("Đã hủy thách đấu Blackjack PvP.")
            await itr.response.edit_message(view=self)

    async def on_timeout(self):
        if self.message:
            try:
                self.stop()
                self._render("⏱️ Hết giờ thách đấu PvP.")
                await self.message.edit(view=self)
            except: pass

    async def on_accept(self, itr: discord.Interaction):
        if itr.user.id != self.p2.id:
            return await itr.response.send_message("Chỉ người bị thách đấu mới có thể chấp nhận!", ephemeral=True)
        
        if not await Wallet.take(self.p1.id, self.bet, "Cược Blackjack PvP"):
            return await itr.response.send_message(f"Chính <@{self.p1.id}> còn không đủ ZenCash lấy gì mà chơi!", ephemeral=True)
        if not await Wallet.take(self.p2.id, self.bet, "Cược Blackjack PvP"):
            await Wallet.give(self.p1.id, self.bet, "Hoàn tiền PvP (đối thủ không đủ tiền)")
            return await itr.response.send_message(f"Chính em không đủ ZenCash sao mà chơi đây em!", ephemeral=True)
        
        deck = build_deck()
        p1_hand = draw_opening_hand(deck)
        p2_hand = draw_opening_hand(deck)

        game = BlackjackPvPGame(p1_id=self.p1.id, p2_id=self.p2.id, bet=self.bet, deck=deck, p1=p1_hand, p2=p2_hand, channel_id=self.message.channel.id)
        _PVP_GAMES[self.p1.id] = game
        save_pvp_pending_games()

        play_view = BlackjackPvPView(game)
        self.stop()
        self._render("⚔️ Ván PvP đã bắt đầu! Hãy bấm nút bên dưới để xem bài.")
        await itr.response.edit_message(view=self)
        
        play_msg = await self.message.channel.send(view=play_view)
        play_view.message = play_msg
        game.message_id = play_msg.id
        _VIEWS[self.p1.id] = play_view


# ================= COG =================
class BlackjackCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.loop.create_task(self.check_pending_games())
        self.bot.loop.create_task(self.check_pending_pvp_games())
        self.bot.loop.create_task(self.setup_card_emojis())

    async def setup_card_emojis(self) -> None:
        await self.bot.wait_until_ready()
        try:
            created = await ensure_card_emojis(self.bot)
            print(f"Emoji Blackjack sẵn sàng (tạo mới {created}).")
        except Exception:
            print("Lỗi khi chuẩn bị emoji Blackjack:")

    async def _resend_game(self, old_view: 'BlackjackView', channel_id: int) -> None:
        game = old_view.game
        channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
        if channel is not None:
            game.resumed = True
            new_view = BlackjackView(game)
            try:
                msg = await channel.send(view=new_view)
            except: return
            old_view.stop()
            new_view.message = msg
            game.message_id = msg.id
            game.channel_id = channel_id
            _VIEWS[game.player_id] = new_view
            save_pending_games()

    async def _orphan(self, old_view: 'BlackjackView') -> None:
        game = old_view.game
        old_view.stop()
        game.orphaned = True
        game.message_id = None
        view = BlackjackView(game)
        view.message = None
        _VIEWS[game.player_id] = view
        save_pending_games()

    async def _reattach(self, ctx: commands.Context, game: BlackjackGame) -> None:
        old_view = _VIEWS.get(game.player_id)
        old_message = old_view.message if old_view else None

        new_view = BlackjackView(game)
        game.resumed = True
        new_view._render()
        msg = await ctx.send(view=new_view)

        new_view.message = msg
        game.orphaned = False
        game.message_id = msg.id
        game.channel_id = ctx.channel.id
        _VIEWS[game.player_id] = new_view
        save_pending_games()

        if old_view: old_view.stop()
        if old_message and old_message.id != msg.id:
            try: await old_message.delete()
            except: pass

    async def _on_deleted(self, message_id: int, channel_id: int) -> None:
        for uid, view in list(_VIEWS.items()):
            game = view.game
            if isinstance(game, BlackjackGame) and game.message_id == message_id:
                if _GAMES.get(uid) is game and not game.orphaned:
                    await self._resend_game(view, channel_id)
                    break

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        await self._on_deleted(payload.message_id, payload.channel_id)

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent) -> None:
        for mid in payload.message_ids:
            await self._on_deleted(mid, payload.channel_id)

    @commands.command(name="bjemoji", hidden=True)
    @commands.is_owner()
    async def bjemoji(self, ctx: commands.Context, mode: str = "") -> None:
        msg = await ctx.send("Đang upload emoji lá bài...")
        created = await ensure_card_emojis(self.bot, force=(mode.lower() == "force"))
        await msg.edit(content=f"Xong! Tạo mới **{created}** emoji.")

    async def check_pending_games(self) -> None:
        await self.bot.wait_until_ready()
        if not os.path.exists(PENDING_BLACKJACK_FILE): return
        try:
            with open(PENDING_BLACKJACK_FILE, "r", encoding="utf-8") as f:
                content = f.read()
                if not content.strip(): return
                data = json.loads(content)
        except: return

        any_failed = False
        for uid_str, info in data.items():
            try:
                uid = int(uid_str)
                bet = int(info.get("bet"))
                await Wallet.give(uid, bet, "Hoàn tiền Blackjack (bot restart gián đoạn)")
            except:
                any_failed = True
                continue

            msg = f"⚠️ **VÁN BLACKJACK TRƯỚC BỊ GIÁN ĐOẠN** ⚠️\nBot vừa khởi động lại trong lúc <@{uid}> đang chơi. Đã hoàn lại **{bet:,}** ZenCash."
            channel = self.bot.get_channel(info.get("channel_id")) if info.get("channel_id") else None
            if channel:
                try: await channel.send(msg)
                except: pass

        if not any_failed:
            clear_pending_games()

    async def check_pending_pvp_games(self) -> None:
        await self.bot.wait_until_ready()
        if not os.path.exists(PENDING_PVP_FILE): return
        try:
            with open(PENDING_PVP_FILE, "r", encoding="utf-8") as f:
                content = f.read()
                if not content.strip(): return
                data = json.loads(content)
        except: return

        any_failed = False
        for uid_str, info in data.items():
            try:
                p1_id = int(info.get("p1_id"))
                p2_id = int(info.get("p2_id"))
                bet = int(info.get("bet"))
                await Wallet.give(p1_id, bet, "Hoàn tiền Blackjack PvP (bot restart gián đoạn)")
                await Wallet.give(p2_id, bet, "Hoàn tiền Blackjack PvP (bot restart gián đoạn)")
            except:
                any_failed = True
                continue

            msg = f"⚠️ **VÁN BLACKJACK PvP TRƯỚC BỊ GIÁN ĐOẠN** ⚠️\nBot vừa khởi động lại. Đã hoàn lại **{bet:,}** ZenCash cho cả 2 người chơi."
            channel = self.bot.get_channel(info.get("channel_id")) if info.get("channel_id") else None
            if channel:
                try: await channel.send(msg)
                except: pass

        if not any_failed:
            clear_pvp_pending_games()

    @commands.hybrid_command(name="blackjack", aliases=["bj", "21"], description="Chơi Blackjack (xì dách) cược ZenCash")
    async def blackjack(self, ctx: commands.Context, bet: str = None) -> None:
        if ctx.author.id in _PVP_GAMES:
            return await ctx.send("Bạn đang có ván PvP đang chơi!", ephemeral=True)
        if ctx.author.id in _GAMES:
            return await self._reattach(ctx, _GAMES[ctx.author.id])

        if bet is None:
            return await ctx.send(f"Nhập số tiền cược! VD: `/blackjack 10000` (tối đa {MAX_BET:,}).", ephemeral=True)

        amount = parse_amount(bet)
        if amount is None or amount <= 0:
            return await ctx.send("Số tiền cược không hợp lệ!", ephemeral=True)
        if amount > MAX_BET: amount = MAX_BET

        if not await Wallet.take(ctx.author.id, amount, "Chơi Blackjack"):
            return await ctx.send(f"Bạn không đủ ZenCash để cược **{amount:,}**!", ephemeral=True)

        deck = build_deck()
        player = draw_opening_hand(deck)
        dealer = [deck.pop(), deck.pop()]

        game = BlackjackGame(player_id=ctx.author.id, bet=amount, deck=deck, player=player, dealer=dealer, channel_id=ctx.channel.id)
        _GAMES[ctx.author.id] = game
        save_pending_games()

        view = BlackjackView(game)
        if hand_value(player) == 21:
            result_text, color = await view._settle()
            view._render(result=result_text, color=color)
            msg = await ctx.send(view=view)
        else:
            msg = await ctx.send(view=view)
            view.message = msg
            game.message_id = msg.id
            save_pending_games()
            _VIEWS[ctx.author.id] = view

    @commands.hybrid_command(name="bjpvp", description="Thách đấu Blackjack PvP với người khác")
    async def bjpvp(self, ctx: commands.Context, opponent: discord.Member, bet: str):
        if opponent.bot or opponent.id == ctx.author.id:
            return await ctx.send("Bạn không thể thách đấu bot hoặc chính mình!", ephemeral=True)
        
        if ctx.author.id in _GAMES or ctx.author.id in _PVP_GAMES:
            return await ctx.send("Bạn đang có ván chơi khác chưa kết thúc!", ephemeral=True)
        if opponent.id in _GAMES or opponent.id in _PVP_GAMES:
            return await ctx.send(f"{opponent.mention} đang có ván chơi khác chưa kết thúc!", ephemeral=True)
            
        amount = parse_amount(bet)
        if amount is None or amount <= 0:
            return await ctx.send("Số tiền cược không hợp lệ!", ephemeral=True)
        if amount > MAX_BET: amount = MAX_BET

        view = PvPChallengeView(self, ctx.author, opponent, amount)
        msg = await ctx.send(view=view)
        view.message = msg


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(BlackjackCog(bot))