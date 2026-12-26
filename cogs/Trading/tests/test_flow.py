"""Smoke test với discord GIẢ (stub). Kiểm tra logic views/modals/trading; KHÔNG kiểm tra API discord.py thật."""
import asyncio, os, sqlite3, sys, tempfile, types, enum
from decimal import Decimal

# ---- stub discord ----
d = types.ModuleType("discord"); ui = types.ModuleType("discord.ui"); ext = types.ModuleType("discord.ext"); cmds = types.ModuleType("discord.ext.commands")
class Colour:
    @staticmethod
    def from_rgb(*a): return 1
    blurple = green = red = gold = staticmethod(lambda: 0)
    def __init__(s, *a): pass
for _n in ('blurple','green','red','gold','orange'): setattr(Colour, _n, staticmethod(lambda: 1))
d.Colour = Colour
class ButtonStyle(enum.Enum): primary = 1; secondary = 2; success = 3; danger = 4
d.ButtonStyle = ButtonStyle
class HTTPException(Exception): pass
d.HTTPException = HTTPException; d.Interaction = object; d.Member = object
class File:
    def __init__(s, fp, filename=None): s.fp, s.filename = fp, filename
d.File = File
class MediaGalleryItem:
    def __init__(s, media, **k): s.media = media
d.MediaGalleryItem = MediaGalleryItem
class SelectOption:
    def __init__(s, label, value=None, description=None, default=False): s.label, s.value, s.default = label, value, default
d.SelectOption = SelectOption
class Item:
    def __init__(s, *a, **k): s.args, s.kw = a, k; s.children = []
class Button(Item):
    def __init__(s, label=None, style=None, emoji=None, disabled=False): s.label, s.disabled, s.callback = label, disabled, None
class Select(Item):
    def __init__(s, placeholder=None, options=(), disabled=False, min_values=1, max_values=1): s.options, s.values, s.callback = list(options), [], None
class TextInput:
    def __init__(s, label="", **k): s.label, s.value = label, ""
class TextDisplay(Item):
    def __init__(s, content=""): s.content = content
class Container(Item):
    def __init__(s, *kids, accent_colour=None): s.children = list(kids)
class ActionRow(Item):
    def __init__(s, *kids): s.children = list(kids)
class LayoutView:
    def __init__(s, timeout=None): s.items = []
    def add_item(s, i): s.items.append(i)
    def clear_items(s): s.items = []
    def stop(s): s.stopped = True
class Modal:
    def add_item(s, i): s._children.append(i)
    def __init__(s, title="", timeout=None):
        import copy
        s._children = []
        for k, v in list(type(s).__mro__[0].__dict__.items()) + [kv for c in type(s).__mro__[1:] for kv in c.__dict__.items()]:
            if isinstance(v, TextInput) and not hasattr(s, "_set_" + k):
                n = copy.copy(v); setattr(s, k, n); s._children.append(n)
    def remove_item(s, i): s._children.remove(i)
for n, c in dict(Button=Button, Select=Select, TextInput=TextInput, TextDisplay=TextDisplay, Container=Container, ActionRow=ActionRow, LayoutView=LayoutView, Modal=Modal, MediaGallery=Item, Separator=Item).items(): setattr(ui, n, c)
class Cog: pass
cmds.Cog = Cog
def _deco(*a, **k):
    def w(f):
        f.command = lambda *a2, **k2: (lambda g: g)
        return f
    return w
cmds.hybrid_command = _deco; cmds.hybrid_group = _deco
cmds.check = lambda p: (lambda f: f)
cmds.CheckFailure = Exception
tasks = types.ModuleType("discord.ext.tasks")
class _Loop:
    def __init__(s, f): s.f = f; s.running = False
    def is_running(s): return s.running
    def start(s): s.running = True
    def cancel(s): s.running = False
    def before_loop(s, g): return g
tasks.loop = lambda **k: (lambda f: _Loop(f)); ext.tasks = tasks; sys.modules["discord.ext.tasks"] = tasks
d.ui = ui; d.ext = ext; ext.commands = cmds
cmds.Context = object; cmds.Bot = object
sys.modules.update({"discord": d, "discord.ui": ui, "discord.ext": ext, "discord.ext.commands": cmds})


os.environ["BANK_DB"] = tempfile.mktemp(suffix=".db")
sys.path.insert(0, "/home/claude")
from Trading import config, database as db
from Trading import views, trading
from Trading.market import ASSETS
from Trading.modals import AmountModal, QuantityModal

c = sqlite3.connect(config.BANK_DB)
c.executescript("""CREATE TABLE bank_accounts(user_id TEXT PRIMARY KEY, account_number TEXT, balance INTEGER CHECK(balance>=0), created_at INTEGER);
CREATE TABLE bank_transactions(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id TEXT,action TEXT,amount INTEGER,balance_after INTEGER,created_at INTEGER,note TEXT);
INSERT INTO bank_accounts VALUES('1','111',100000000,0);""")
c.commit(); c.close()

class Resp:
    def __init__(s): s.done = False; s.msgs = []; s.edited = None
    def is_done(s): return s.done
    async def defer(s, ephemeral=False): s.done = True
    async def send_message(s, m=None, view=None, ephemeral=False): s.done = True; s.msgs.append(m if m is not None else view)
    async def edit_message(s, view=None): s.done = True; s.edited = view
    async def send_modal(s, m): s.done = True; s.modal = m
class Inter:
    def __init__(s, uid=1, values=None):
        s.user = types.SimpleNamespace(id=uid); s.response = Resp(); s.message = types.SimpleNamespace(id=555); s.data = {"values": values or []}; s.sent = []; s.edited_orig = None
        async def fsend(*a, **k): s.sent.append(k.get("view") or (a[0] if a else None))
        s.followup = types.SimpleNamespace(send=fsend)
    async def edit_original_response(s, view=None): s.edited_orig = view

def flat(view):
    out = []
    def walk(x):
        out.append(x)
        for k in getattr(x, "children", []): walk(k)
    for it in view.items: walk(it)
    return out
def texts(view): return "\n".join(x.content for x in flat(view) if isinstance(x, ui.TextDisplay))
def button(view, label): return next(x for x in flat(view) if isinstance(x, ui.Button) and x.label == label)

async def main():
    bot = types.SimpleNamespace()
    cog = trading.TradingCog(bot); cog.market.source = "simulated"
    await cog.cog_load(); assert cog.market_refresh_loop.is_running()
    uid = 1
    # bảng: 4 trang
    for page in ("HOME", "MARKET", "PORTFOLIO", "HISTORY"):
        v = await views.build_panel(cog, uid, "SSI", page)
        t = texts(v); assert "ZEN MARKET" in t, page
        assert len(t) < 4000, (page, len(t))            # giới hạn tổng chữ của Components V2
        print(page, len(t), "ký tự")
        labels = {x.label for x in flat(v) if isinstance(x, ui.Button)}
        assert labels == {"Thị trường", "Tài sản", "Lịch sử", "Cập nhật", "Nạp tiền", "Rút tiền", "Mua", "Bán"}, labels
    v = await views.build_panel(cog, uid, "SSI", "HOME"); assert "so với giá đóng cửa trước" in texts(v) and "Tổng tài sản" in texts(v) and "Cổ phiếu ngân hàng" in texts(v) and "BID" in texts(v)
    sel = next(x for x in flat(v) if isinstance(x, ui.Select)); assert len(sel.options) == len(ASSETS) == 25 and not ({"FPT","VNM","HPG"} & set(ASSETS)) and {"BID","CTG","STB"} <= set(ASSETS)
    # người khác bấm
    o = Inter(2); assert await v.interaction_check(o) is False and o.response.msgs
    # điều hướng
    for lab in ("Thị trường", "Tài sản", "Lịch sử", "Cập nhật"):
        i = Inter(); await button(v, lab).callback(i); assert i.edited_orig is not None, lab
    i = Inter(values=["BTC"]); await sel.callback(i); assert "BTC" in texts(i.edited_orig)
    # mở modal
    i = Inter(); await button(v, "Mua").callback(i); assert isinstance(i.response.modal, QuantityModal)
    i = Inter(); await button(v, "Nạp tiền").callback(i); assert isinstance(i.response.modal, AmountModal)
    # nạp 5m
    i = Inter(); await views.do_money(cog, i, "DEPOSIT", "5m"); assert i.sent and "THÀNH CÔNG" in texts(i.sent[0]), i.sent
    assert db.get_wallet(1)["balance"] == 5_000_000 and db.get_bank_account(1)["balance"] == 95_000_000
    i = Inter(); await views.do_money(cog, i, "DEPOSIT", "999m"); assert "THẤT BẠI" in texts(i.sent[0])
    i = Inter(); await views.do_money(cog, i, "DEPOSIT", "abc"); assert "hợp lệ" in i.response.msgs[0]
    i = Inter(9); await views.do_money(cog, i, "DEPOSIT", "10k"); assert "chưa có tài khoản" in i.response.msgs[0]
    # mua: sai lô / thiếu tiền / hợp lệ
    i = Inter(); await views.start_trade(cog, i, "SSI", "BUY", "150"); assert "lô" in i.response.msgs[0]
    i = Inter(); await views.start_trade(cog, i, "BTC", "BUY", "5000"); assert "Không đủ" in i.response.msgs[0]
    i = Inter(); await views.start_trade(cog, i, "BTC", "BUY", "0.123456789"); assert "chữ số thập phân" in i.response.msgs[0]
    i = Inter(); await views.start_trade(cog, i, "SSI", "BUY", "100"); cv = i.response.msgs[0]
    assert isinstance(cv, views.ConfirmTradeView) and "Giá hòa vốn" in texts(cv)
    a, b = Inter(), Inter(); await cv.confirm(a); await cv.confirm(b)           # bấm xác nhận 2 lần
    assert "LỆNH THÀNH CÔNG" in texts(a.response.edited) and b.response.msgs and "đã được xử lý" in b.response.msgs[0]
    assert await cv.interaction_check(Inter()) is False
    h = db.holdings(1); assert h[0]["symbol"] == "SSI" and h[0]["qty"] == 100
    # bán: lãi/lỗ dự kiến phải bằng thực tế
    i = Inter(); await views.start_trade(cog, i, "SSI", "SELL", "100"); sv = i.response.msgs[0]; t = texts(sv); assert "Lãi/lỗ dự kiến" in t, t
    pred = int(t.split("Lãi/lỗ dự kiến:** ")[1].split(" ZenCash")[0].replace(",", ""))
    r = Inter(); await sv.confirm(r); real = db.get_wallet(1)["realized_pnl"]; assert pred == real, (pred, real)
    assert f"{real:+,}" in texts(r.response.edited)
    # bán vượt
    i = Inter(); await views.start_trade(cog, i, "SSI", "SELL", "100"); assert "chỉ đang giữ" in i.response.msgs[0]
    # crypto mua/bán
    i = Inter(); await views.start_trade(cog, i, "ETH", "BUY", "0.05"); await i.response.msgs[0].confirm(Inter())
    assert any(x["symbol"] == "ETH" and x["qty"] == 5_000_000 for x in db.holdings(1))
    # hủy
    i = Inter(); await views.start_trade(cog, i, "SSI", "BUY", "100"); cc = Inter(); await i.response.msgs[0].cancel(cc); assert "ĐÃ HỦY" in texts(cc.response.edited)
    # hết hạn giá khóa
    i = Inter(); await views.start_trade(cog, i, "SSI", "BUY", "100"); cv = i.response.msgs[0]; cv.plan["expires"] = 0; e = Inter(); await cv.confirm(e); assert "HẾT HẠN" in texts(e.response.edited)
    # rollback khi lỗi
    before = db.get_wallet(1)["balance"]; orig = db.trade
    def boom(*a, **k): raise RuntimeError("disk")
    db.trade = boom; i = Inter(); await views.start_trade(cog, i, "SSI", "BUY", "100"); e = Inter(); await i.response.msgs[0].confirm(e)
    assert "LỆNH THẤT BẠI" in texts(e.response.edited) and db.get_wallet(1)["balance"] == before; db.trade = orig
    # mất kết nối API: khóa đặt lệnh, không dùng giá giả
    cog.market.source = "yahoo"; cog.market.q_cache.clear(); cog.market.fail_at["VCB"] = 10**12
    i = Inter(); await views.start_trade(cog, i, "VCB", "BUY", "100"); assert "Chưa lấy được giá" in i.response.msgs[0]
    v = await views.build_panel(cog, uid, "VCB", "HOME"); assert "Chưa có dữ liệu" in texts(v)
    cog.market.source = "simulated"; cog.market.q_cache.clear()
    # lịch sử có dữ liệu + rút tiền
    v = await views.build_panel(cog, uid, "SSI", "HISTORY"); assert "MUA" in texts(v) and "NẠP" in texts(v)
    v = await views.build_panel(cog, uid, "SSI", "PORTFOLIO"); assert "ETH" in texts(v)
    i = Inter(); await views.do_money(cog, i, "WITHDRAW", "all"); assert db.get_wallet(1)["balance"] == 0
    # làm mới bảng sau giao dịch
    class Msg:
        id = 7
        def __init__(s): s.n = 0
        async def edit(s, view=None, attachments=None): s.n += 1
    m = Msg(); cog.register_panel(m, Msg(), 1); await cog.refresh_panels_of(1); assert m.n == 1
    # biểu đồ + lệnh
    f = await views.make_chart_file(cog, "BTC", "1D"); assert f.filename == "btc_bieu_do.png"
    class Ctx:
        interaction = None; author = types.SimpleNamespace(id=1, display_name="T")
        def __init__(s): s.sent = []
        async def send(s, *a, **k): s.sent.append(k); return Msg()
    cx = Ctx(); await trading.TradingCog.trading(cog, cx); assert len(cx.sent) == 2 and "view" in cx.sent[0] and "file" in cx.sent[1]
    cx = Ctx(); await trading.TradingCog.marketchart(cog, cx, "ssi", "1w"); assert "file" in cx.sent[0]
    cx = Ctx(); await trading.TradingCog.tradinghelp(cog, cx); assert "view" in cx.sent[0]
    print("ALL FLOW TESTS PASSED")
asyncio.run(main())
