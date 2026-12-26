import asyncio
import io
import os
import random
import traceback
from dataclasses import dataclass, field
from urllib.parse import urlencode

import aiohttp
import discord
from discord.ext import commands

# ================= CẤU HÌNH =================
API_URL = os.getenv("TIENLEN_API", "http://127.0.0.1:5000")  # địa chỉ API ảnh (tienlen_api.py)
MIN_PLAYERS, MAX_PLAYERS = 2, 4
TURN_TIMEOUT = 60      # giây mỗi lượt
LOBBY_TIMEOUT = 180    # giây chờ người vào phòng
MAX_AFK = 2            # hết giờ quá số lần này liên tiếp thì bị đá khỏi ván
SEATS = {2: [1, 3], 3: [1, 2, 4], 4: [1, 2, 3, 4]}  # ghế trên ảnh theo số người (1 dưới, 2 phải, 3 trên, 4 trái)
COLOR = discord.Color.from_rgb(20, 120, 70)

# ================= LÁ BÀI & LUẬT =================
RANKS = ["3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A", "2"]  # 2 lớn nhất
SUITS = "scdh"                                                              # bích < chuồn < rô < cơ
SUIT_SYM = {"s": "♠", "c": "♣", "d": "♦", "h": "♥"}
Card = tuple  # (hạng 0-12, chất 0-3)


def code(c: Card) -> str:
    return RANKS[c[0]] + SUITS[c[1]]


def card_text(c: Card) -> str:
    return RANKS[c[0]] + SUIT_SYM[SUITS[c[1]]]


def cards_text(cards: list) -> str:
    return " ".join(card_text(c) for c in sorted(cards))


def val(c: Card) -> int:
    return c[0] * 4 + c[1]


def classify(cards: list):
    """Trả về (loại, độ dài, giá trị lá lớn nhất) hoặc None nếu không phải bộ hợp lệ."""
    n = len(cards)
    if n == 0:
        return None
    cs = sorted(cards, key=val)
    top = val(cs[-1])
    ranks = [c[0] for c in cs]
    if n == 1:
        return ("single", 1, top)
    if len(set(ranks)) == 1:
        return {2: ("pair", 2, top), 3: ("triple", 3, top), 4: ("quad", 4, top)}.get(n)
    if 12 in ranks:  # heo (2) không nằm trong sảnh / đôi thông
        return None
    if n >= 3 and len(set(ranks)) == n and ranks[-1] - ranks[0] == n - 1:
        return ("seq", n, top)
    if n >= 6 and n % 2 == 0:
        pair_ranks = ranks[0::2]
        if all(ranks[i] == ranks[i + 1] for i in range(0, n, 2)) and \
                all(pair_ranks[i + 1] - pair_ranks[i] == 1 for i in range(len(pair_ranks) - 1)):
            return ("pairseq", n // 2, top)  # độ dài = số đôi
    return None


def can_beat(new, prev) -> bool:
    nk, nl, nt = new
    pk, pl, pt = prev
    if nk == pk and nl == pl:
        return nt > pt
    if pk == "single" and pt // 4 == 12:  # chặt heo lẻ: tứ quý, 3 / 4 đôi thông
        return nk == "quad" or (nk == "pairseq" and nl >= 3)
    if pk == "pair" and pt // 4 == 12:    # chặt đôi heo: tứ quý, 4 đôi thông
        return nk == "quad" or (nk == "pairseq" and nl >= 4)
    if pk == "quad":                      # tứ quý bị 4 đôi thông chặt
        return nk == "pairseq" and nl >= 4
    return False


def combo_name(cards: list) -> str:
    k, n, _ = classify(cards)
    return {"single": "lẻ", "pair": "đôi", "triple": "sám", "quad": "tứ quý",
            "seq": f"sảnh {n} lá", "pairseq": f"{n} đôi thông"}[k]


# ================= TRẠNG THÁI VÁN =================
@dataclass
class Player:
    id: int
    name: str
    avatar: str
    hand: list = field(default_factory=list)
    passed: bool = False
    afk: int = 0
    hand_view: object = None  # bảng "Bài của tôi" (ephemeral) đang mở


class Game:
    def __init__(self, host_id: int, channel: discord.abc.Messageable):
        self.host_id = host_id
        self.channel = channel
        self.channel_id = channel.id
        self.players: list[Player] = []
        self.started = False
        self.finished = False
        self.winner: Player | None = None
        self.turn = 0
        self.last_cards: list = []
        self.last_idx: int | None = None
        self.start_card: Card | None = None
        self.first_move = False
        self.log: list[str] = []
        self.message: discord.Message | None = None
        self.lock = asyncio.Lock()
        self.timer: asyncio.Task | None = None
        self.version = 0

    # ---- truy vấn ----
    def get(self, uid: int) -> Player | None:
        return next((p for p in self.players if p.id == uid), None)

    def current(self) -> Player:
        return self.players[self.turn]

    def say(self, text: str) -> None:
        self.log.append(text)
        self.log = self.log[-6:]

    def next_idx(self, i: int) -> int:
        n = len(self.players)
        for k in range(1, n + 1):
            j = (i + k) % n
            if not self.players[j].passed:
                return j
        return i

    # ---- bắt đầu ----
    def start(self) -> None:
        deck = [(r, s) for r in range(13) for s in range(4)]
        random.shuffle(deck)
        for i, p in enumerate(self.players):
            p.hand = sorted(deck[i * 13:(i + 1) * 13], key=val)
            p.passed = False
            p.afk = 0
        self.start_card = min((c for p in self.players for c in p.hand), key=val)
        self.turn = next(i for i, p in enumerate(self.players) if self.start_card in p.hand)
        self.started = True
        self.first_move = True
        self.say(f"Ván bắt đầu! **{self.current().name}** giữ lá nhỏ nhất **{card_text(self.start_card)}** nên đi trước.")

    # ---- hành động ----
    def try_play(self, p: Player, cards: list) -> str | None:
        """Đánh bài. Trả về chuỗi lỗi nếu không hợp lệ, None nếu thành công."""
        if self.finished or self.current() is not p:
            return "Chưa tới lượt bạn!"
        if not cards or len(set(cards)) != len(cards) or any(c not in p.hand for c in cards):
            return "Lá bài chọn không hợp lệ!"
        combo = classify(cards)
        if combo is None:
            return "Bộ bài không hợp lệ! (lẻ, đôi, sám, tứ quý, sảnh, đôi thông)"
        if self.first_move and self.start_card not in cards:
            return f"Nước đầu phải có lá nhỏ nhất **{card_text(self.start_card)}**!"
        if self.last_cards and not can_beat(combo, classify(self.last_cards)):
            return "Bộ bài này không chặt được bộ trên bàn!"
        for c in cards:
            p.hand.remove(c)
        self.last_cards = sorted(cards, key=val)
        self.last_idx = self.turn
        self.first_move = False
        p.afk = 0
        self.say(f"**{p.name}** đánh {combo_name(cards)}: {cards_text(cards)}")
        if not p.hand:
            self.finished = True
            self.winner = p
            self.say(f"🏆 **{p.name}** hết bài và chiến thắng!")
        else:
            self.turn = self.next_idx(self.turn)
        return None

    def do_pass(self, p: Player) -> str | None:
        if self.finished or self.current() is not p:
            return "Chưa tới lượt bạn!"
        if not self.last_cards:
            return "Bạn đang cầm cái, phải đánh bài!"
        p.passed = True
        self.say(f"**{p.name}** bỏ lượt")
        self._after_pass()
        return None

    def _after_pass(self) -> None:
        active = [i for i, q in enumerate(self.players) if not q.passed]
        if len(active) <= 1:
            self.turn = active[0] if active else self.turn
            self.new_round()
            self.say(f"Vòng mới — **{self.current().name}** đánh tự do")
        else:
            self.turn = self.next_idx(self.turn)

    def new_round(self) -> None:
        for q in self.players:
            q.passed = False
        self.last_cards = []
        self.last_idx = None

    def remove_player(self, uid: int, why: str) -> None:
        idx = next(i for i, p in enumerate(self.players) if p.id == uid)
        was_turn, was_last = idx == self.turn, idx == self.last_idx
        p = self.players.pop(idx)
        self.say(f"**{p.name}** {why}")
        if len(self.players) == 1:
            self.finished = True
            self.winner = self.players[0]
            self.say(f"🏆 **{self.winner.name}** thắng vì mọi người đã rời ván!")
            return
        if idx < self.turn:
            self.turn -= 1
        if self.last_idx is not None and idx < self.last_idx:
            self.last_idx -= 1
        if was_last:
            self.new_round()
            if was_turn:
                self.turn = idx % len(self.players)
            self.say("Vòng mới — đánh tự do")
        elif was_turn:
            self.turn = self.next_idx((idx - 1) % len(self.players))
            if sum(1 for q in self.players if not q.passed) <= 1:  # chỉ còn người đánh cuối -> sang vòng mới
                self.new_round()
                self.say("Vòng mới — đánh tự do")


_GAMES: dict[int, Game] = {}        # kênh -> ván
_PLAYER_GAME: dict[int, Game] = {}  # người chơi -> ván


def _forget(game: Game) -> None:
    if _GAMES.get(game.channel_id) is game:
        _GAMES.pop(game.channel_id, None)
    for uid in [u for u, g in _PLAYER_GAME.items() if g is game]:
        _PLAYER_GAME.pop(uid, None)
    if game.timer:
        game.timer.cancel()


# ================= ẢNH TỪ API =================
def build_query(game: Game, viewer: Player | None) -> dict:
    """Ghép tham số cho API. viewer=None: bàn công khai; viewer=Player: người đó ngồi ghế dưới, bài ngửa."""
    order = list(game.players)
    if viewer is not None and viewer in order:
        k = order.index(viewer)
        order = order[k:] + order[:k]
    seats = SEATS[len(order)]
    q = {f"p{i}": "none" for i in range(1, 5)}
    passed, seat_of = [], {}
    for seat, p in zip(seats, order):
        seat_of[p.id] = seat
        q[f"p{seat}"] = ",".join(code(c) for c in p.hand) if p is viewer else str(len(p.hand))
        q[f"n{seat}"] = p.name
        q[f"a{seat}"] = p.avatar
        if p.passed:
            passed.append(str(seat))
    if game.started and not game.finished:
        q["turn"] = str(seat_of[game.current().id])
    if game.last_cards and game.last_idx is not None:
        q["table"] = ",".join(code(c) for c in game.last_cards)
        q["by"] = str(seat_of[game.players[game.last_idx].id])
    if passed:
        q["passed"] = ",".join(passed)
    return q


async def fetch_image(path: str, params: dict) -> bytes | None:
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as s:
            async with s.get(f"{API_URL}{path}?{urlencode(params)}") as r:
                if r.status == 200:
                    return await r.read()
                print(f"[tienlen] API trả về {r.status}: {(await r.text())[:200]}")
    except Exception as e:
        print(f"[tienlen] Không gọi được API ảnh: {e}")
    return None


def to_file(data: bytes | None, name: str) -> discord.File | None:
    return discord.File(io.BytesIO(data), filename=name) if data else None


# ================= GIAO DIỆN (COMPONENTS V2) =================
class LobbyView(discord.ui.LayoutView):
    def __init__(self, cog: "TienLenCog", game: Game):
        super().__init__(timeout=LOBBY_TIMEOUT)
        self.cog, self.game = cog, game
        self.message: discord.Message | None = None
        self.join = discord.ui.Button(label="Tham gia", style=discord.ButtonStyle.success)
        self.leave = discord.ui.Button(label="Rời phòng", style=discord.ButtonStyle.secondary)
        self.start = discord.ui.Button(label="Bắt đầu", style=discord.ButtonStyle.primary)
        self.cancel = discord.ui.Button(label="Huỷ phòng", style=discord.ButtonStyle.danger)
        self.join.callback, self.leave.callback = self.on_join, self.on_leave
        self.start.callback, self.cancel.callback = self.on_start, self.on_cancel
        self._render()

    def _render(self, closed: str | None = None) -> None:
        g = self.game
        self.clear_items()
        rows = "\n".join(f"{'👑' if p.id == g.host_id else '•'} <@{p.id}>" for p in g.players)
        children = [
            discord.ui.TextDisplay(content="# ♠ ♥  TIẾN LÊN  ♦ ♣\n-# Phòng chờ"),
            discord.ui.Separator(),
            discord.ui.TextDisplay(content=f"**Người chơi ({len(g.players)}/{MAX_PLAYERS})**\n{rows}"),
            discord.ui.TextDisplay(content=f"-# Cần {MIN_PLAYERS}-{MAX_PLAYERS} người • 13 lá mỗi người • {TURN_TIMEOUT}s/lượt"),
        ]
        if closed:
            children += [discord.ui.Separator(), discord.ui.TextDisplay(content=closed)]
        else:
            children += [discord.ui.Separator(), discord.ui.ActionRow(self.join, self.leave, self.start, self.cancel)]
        self.add_item(discord.ui.Container(*children, accent_colour=COLOR))

    async def _refresh(self, itr: discord.Interaction, closed: str | None = None) -> None:
        self._render(closed)
        await itr.response.edit_message(view=self)

    async def on_join(self, itr: discord.Interaction) -> None:
        g = self.game
        async with g.lock:
            if g.started or g.finished:
                return await itr.response.send_message("Phòng đã đóng.", ephemeral=True)
            if g.get(itr.user.id):
                return await itr.response.send_message("Bạn đã ở trong phòng rồi!", ephemeral=True)
            if len(g.players) >= MAX_PLAYERS:
                return await itr.response.send_message("Phòng đã đầy!", ephemeral=True)
            if itr.user.id in _PLAYER_GAME:
                return await itr.response.send_message("Bạn đang ở trong một ván Tiến lên khác!", ephemeral=True)
            g.players.append(make_player(itr.user))
            _PLAYER_GAME[itr.user.id] = g
            await self._refresh(itr)

    async def on_leave(self, itr: discord.Interaction) -> None:
        g = self.game
        async with g.lock:
            p = g.get(itr.user.id)
            if g.started or p is None:
                return await itr.response.send_message("Bạn không ở trong phòng.", ephemeral=True)
            if p.id == g.host_id:
                return await itr.response.send_message("Chủ phòng không rời được, hãy bấm Huỷ phòng.", ephemeral=True)
            g.players.remove(p)
            _PLAYER_GAME.pop(p.id, None)
            await self._refresh(itr)

    async def on_cancel(self, itr: discord.Interaction) -> None:
        g = self.game
        async with g.lock:
            if itr.user.id != g.host_id:
                return await itr.response.send_message("Chỉ chủ phòng mới huỷ được!", ephemeral=True)
            g.finished = True
            _forget(g)
            self.stop()
            await self._refresh(itr, "Phòng đã bị huỷ.")

    async def on_start(self, itr: discord.Interaction) -> None:
        g = self.game
        async with g.lock:
            if g.started or g.finished:
                return await itr.response.send_message("Phòng đã đóng.", ephemeral=True)
            if itr.user.id != g.host_id:
                return await itr.response.send_message("Chỉ chủ phòng mới bắt đầu được!", ephemeral=True)
            if len(g.players) < MIN_PLAYERS:
                return await itr.response.send_message(f"Cần ít nhất {MIN_PLAYERS} người!", ephemeral=True)
            await itr.response.defer()
            g.start()
            self.stop()
            try:
                await itr.delete_original_response()
            except discord.HTTPException:
                pass
            g.message = None
            await self.cog.post_table(g)
            self.cog.schedule_timer(g)

    async def on_timeout(self) -> None:
        g = self.game
        if g.started or g.finished:
            return
        g.finished = True
        _forget(g)
        self._render("Phòng đã hết hạn.")
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class TableView(discord.ui.LayoutView):
    """Bảng công khai: ảnh bàn (bài úp), lá vừa đánh, diễn biến."""

    def __init__(self, cog: "TienLenCog", game: Game, has_image: bool):
        super().__init__(timeout=None)
        self.cog, self.game = cog, game
        self.hand_btn = discord.ui.Button(label="Bài của tôi", style=discord.ButtonStyle.primary)
        self.leave_btn = discord.ui.Button(label="Bỏ cuộc", style=discord.ButtonStyle.secondary)
        self.hand_btn.callback, self.leave_btn.callback = self.on_hand, self.on_leave
        g = game
        if g.finished:
            head = f"# 🏆 {g.winner.name} thắng!"
        else:
            on_table = (f"Trên bàn: **{combo_name(g.last_cards)}** {cards_text(g.last_cards)}"
                        if g.last_cards else "Bàn trống — được đánh tự do")
            head = f"# ♠ ♥  TIẾN LÊN  ♦ ♣\n**Lượt của <@{g.current().id}>**  •  {TURN_TIMEOUT}s\n{on_table}"
        children: list = [discord.ui.TextDisplay(content=head)]
        if has_image:
            children.append(discord.ui.MediaGallery(discord.MediaGalleryItem(media="attachment://ban.png")))
        children += [discord.ui.TextDisplay(content="**Diễn biến**\n" + "\n".join(f"• {x}" for x in g.log[-4:])),]
        if not g.finished:
            children.append(discord.ui.ActionRow(self.hand_btn, self.leave_btn))
        self.add_item(discord.ui.Container(*children, accent_colour=COLOR))

    async def on_hand(self, itr: discord.Interaction) -> None:
        g = self.game
        me = g.get(itr.user.id)
        if me is None or g.finished:
            return await itr.response.send_message("Bạn không ở trong ván này!", ephemeral=True)
        await itr.response.defer(ephemeral=True, thinking=True)
        old = me.hand_view
        view = HandView(self.cog, g, me.id)
        view.itr = itr
        data = await fetch_image("/tienlen/image", build_query(g, me))
        file = to_file(data, "bai.png")
        view.build(has_image=file is not None)
        await itr.edit_original_response(view=view, attachments=[file] if file else [])
        me.hand_view = view
        if old is not None:  # chỉ giữ 1 bảng bài tự cập nhật
            old.stop()
            try:
                await old.itr.delete_original_response()
            except Exception:
                pass

    async def on_leave(self, itr: discord.Interaction) -> None:
        g = self.game
        if g.get(itr.user.id) is None:
            return await itr.response.send_message("Bạn không ở trong ván này!", ephemeral=True)
        await itr.response.defer()
        async with g.lock:
            if g.finished or g.get(itr.user.id) is None:
                return
            leaver = g.get(itr.user.id)
            g.remove_player(itr.user.id, "đã bỏ cuộc")
            _PLAYER_GAME.pop(itr.user.id, None)
            await self.cog.after_change(g)
            await self.cog.close_hand(leaver)


class HandView(discord.ui.LayoutView):
    """Bài riêng của người chơi (ephemeral): ảnh bài ngửa, chọn nhiều lá rồi Đánh / Bỏ lượt."""

    def __init__(self, cog: "TienLenCog", game: Game, uid: int):
        super().__init__(timeout=None)  # sống suốt ván, tự cập nhật theo bàn chính
        self.cog, self.game, self.uid = cog, game, uid
        self.itr: discord.Interaction | None = None
        self.selected: set[str] = set()
        self.note: str | None = None
        self.has_image = False
        self.build(has_image=False)

    def build(self, has_image: bool | None = None) -> None:
        if has_image is not None:
            self.has_image = has_image
        has_image = self.has_image
        g = self.game
        self.clear_items()
        me = g.get(self.uid)
        if g.finished or me is None:
            msg = f"🏆 **{g.winner.name}** đã thắng ván này." if g.winner else "Bạn không còn trong ván."
            self.add_item(discord.ui.Container(discord.ui.TextDisplay(content=f"## Ván đã kết thúc\n{msg}"), accent_colour=COLOR))
            return
        self.selected &= {code(c) for c in me.hand}  # bỏ lá không còn trên tay
        my_turn = g.current() is me
        children: list = [discord.ui.TextDisplay(content=f"## Bài của bạn  •  {len(me.hand)} lá")]
        if has_image:
            children.append(discord.ui.MediaGallery(discord.MediaGalleryItem(media="attachment://bai.png")))
        if my_turn:
            on_table = (f"Trên bàn: **{combo_name(g.last_cards)}** {cards_text(g.last_cards)}"
                        if g.last_cards else "Bạn được đánh tự do")
            if g.first_move:
                on_table += f"\nNước đầu phải có **{card_text(g.start_card)}**"
            status = f"**▶ ĐẾN LƯỢT BẠN**\n{on_table}"
        else:
            status = f"-# Đang chờ **{g.current().name}** đánh"
        if self.note:
            status += f"\n⚠ {self.note}"
        children += [discord.ui.Separator(), discord.ui.TextDisplay(content=status)]
        if my_turn:
            options = [discord.SelectOption(label=card_text(c), value=code(c), default=code(c) in self.selected)
                       for c in me.hand]
            select = discord.ui.Select(placeholder="Chọn các lá muốn đánh…", options=options,
                                       min_values=1, max_values=len(options))
            select.callback = self.on_select
            play = discord.ui.Button(label="Đánh" + (f" ({len(self.selected)})" if self.selected else ""),
                                     style=discord.ButtonStyle.success, disabled=not self.selected)
            skip = discord.ui.Button(label="Bỏ lượt", style=discord.ButtonStyle.secondary, disabled=not g.last_cards)
            clear = discord.ui.Button(label="Bỏ chọn", style=discord.ButtonStyle.secondary, disabled=not self.selected)
            play.callback, skip.callback, clear.callback = self.on_play, self.on_pass, self.on_clear
            children += [discord.ui.ActionRow(select), discord.ui.ActionRow(play, skip, clear)]
        self.add_item(discord.ui.Container(*children, accent_colour=COLOR))

    async def refresh(self) -> None:
        """Gọi khi ván thay đổi: vẽ lại ảnh bài và sửa tin nhắn ephemeral."""
        g = self.game
        me = g.get(self.uid)
        file = None
        if me is not None and not g.finished:
            file = to_file(await fetch_image("/tienlen/image", build_query(g, me)), "bai.png")
        self.note = None
        self.build(has_image=file is not None)
        await self.itr.edit_original_response(view=self, attachments=[file] if file else [])

    async def interaction_check(self, itr: discord.Interaction) -> bool:
        if itr.user.id != self.uid:
            await itr.response.send_message("Đây không phải bài của bạn!", ephemeral=True)
            return False
        self.itr = itr  # token mới nhất để còn tự sửa tin nhắn này
        return True

    async def on_select(self, itr: discord.Interaction) -> None:
        self.selected = set(itr.data["values"])
        self.note = None
        self.build()
        await itr.response.edit_message(view=self)

    async def on_clear(self, itr: discord.Interaction) -> None:
        self.selected.clear()
        self.note = None
        self.build()
        await itr.response.edit_message(view=self)

    async def _act(self, itr: discord.Interaction, play: bool) -> None:
        g = self.game
        async with g.lock:
            me = g.get(self.uid)
            if g.finished or me is None:
                return await itr.response.defer()
            if play:
                by_code = {code(c): c for c in me.hand}
                err = g.try_play(me, [by_code[x] for x in self.selected if x in by_code])
            else:
                err = g.do_pass(me)
            if err:
                self.note = err
                self.build()
                return await itr.response.edit_message(view=self)
            self.selected.clear()
            await itr.response.defer()
            await self.cog.after_change(g)

    async def on_play(self, itr: discord.Interaction) -> None:
        await self._act(itr, True)

    async def on_pass(self, itr: discord.Interaction) -> None:
        await self._act(itr, False)


def make_player(user: discord.abc.User) -> Player:
    return Player(user.id, user.display_name, user.display_avatar.replace(size=128, format="png").url)


# ================= COG =================
class TienLenCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ---- cập nhật bàn ----
    async def post_table(self, g: Game, resend: bool = False) -> None:
        """Gửi/sửa bảng công khai. resend=True: xoá bảng cũ và gửi bảng mới xuống cuối kênh."""
        data = await fetch_image("/tienlen/home", build_query(g, None))
        file = to_file(data, "ban.png")
        view = TableView(self, g, has_image=file is not None)
        old = g.message
        if old is not None and not resend:
            try:
                await old.edit(view=view, attachments=[file] if file else [])
                return
            except discord.HTTPException:
                pass
        try:
            if file is not None:
                file.reset()
            g.message = await g.channel.send(view=view, file=file) if file else await g.channel.send(view=view)
        except discord.HTTPException:
            traceback.print_exc()
            return
        if old is not None:
            try:
                await old.delete()
            except discord.HTTPException:
                pass

    async def after_change(self, g: Game) -> None:
        """Gọi (đang giữ g.lock) sau mỗi thay đổi: cập nhật bàn + bài từng người, đặt lại đồng hồ."""
        g.version += 1
        hands = [p.hand_view for p in g.players if p.hand_view is not None]
        results = await asyncio.gather(self.post_table(g), *(h.refresh() for h in hands), return_exceptions=True)
        for h, r in zip(hands, results[1:]):
            if isinstance(r, Exception):  # token hết hạn hoặc tin bị xoá: người chơi bấm lại nút
                p = g.get(h.uid)
                if p is not None:
                    p.hand_view = None
                h.stop()
        if g.finished:
            for h in hands:
                h.stop()
            _forget(g)
        else:
            self.schedule_timer(g)

    async def close_hand(self, p: Player) -> None:
        """Người chơi đã rời ván: cập nhật bảng bài riêng của họ thành 'không còn trong ván'."""
        h, p.hand_view = p.hand_view, None
        if h is None:
            return
        try:
            await h.refresh()
        except Exception:
            pass
        h.stop()

    # ---- đồng hồ lượt ----
    def schedule_timer(self, g: Game) -> None:
        if g.timer:
            g.timer.cancel()
        g.timer = asyncio.create_task(self._turn_timeout(g, g.version))

    async def _turn_timeout(self, g: Game, version: int) -> None:
        try:
            await asyncio.sleep(TURN_TIMEOUT)
        except asyncio.CancelledError:
            return
        async with g.lock:
            if g.finished or g.version != version:
                return
            p = g.current()
            p.afk += 1
            if p.afk >= MAX_AFK:
                g.remove_player(p.id, "bị loại vì treo máy")
                _PLAYER_GAME.pop(p.id, None)
                await self.after_change(g)
                return await self.close_hand(p)
            elif g.last_cards:
                g.say(f"**{p.name}** hết giờ")
                g.do_pass(p)
            else:  # đang cầm cái: tự đánh lá nhỏ nhất
                card = g.start_card if g.first_move else min(p.hand, key=val)
                g.say(f"**{p.name}** hết giờ")
                g.try_play(p, [card])
            await self.after_change(g)

    # ---- lệnh ----
    @commands.hybrid_command(name="tienlen", aliases=["tl"], description="Mở phòng chơi Tiến lên (2-4 người)")
    async def tienlen(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            return await ctx.send("Tiến lên chỉ chơi được trong server!", ephemeral=True)
        game = _GAMES.get(ctx.channel.id)
        if game is not None and not game.finished:
            if game.started and game.get(ctx.author.id) is not None:
                # bảng bị trôi tin nhắn -> gọi lại lệnh để gửi bảng mới, xoá bảng cũ
                if ctx.interaction is not None:
                    await ctx.defer(ephemeral=True)
                async with game.lock:
                    await self.post_table(game, resend=True)
                if ctx.interaction is not None:
                    return await ctx.send("Đã gửi lại bàn.", ephemeral=True)
                try:
                    await ctx.message.delete()
                except discord.HTTPException:
                    pass
                return
            return await ctx.send("Kênh này đang có một ván Tiến lên rồi!", ephemeral=True)
        if ctx.author.id in _PLAYER_GAME:
            return await ctx.send("Bạn đang ở trong một ván Tiến lên khác!", ephemeral=True)

        game = Game(ctx.author.id, ctx.channel)
        game.players.append(make_player(ctx.author))
        _GAMES[ctx.channel.id] = game
        _PLAYER_GAME[ctx.author.id] = game
        view = LobbyView(self, game)
        view.message = await ctx.send(view=view)
        game.message = view.message


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TienLenCog(bot))
