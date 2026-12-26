"""Vẽ ảnh PNG bằng Pillow. Mọi hàm trả io.BytesIO (đã seek(0)). Dữ liệu vẽ lại từ nguồn mỗi lần gọi."""
import io
import time
from decimal import Decimal
from PIL import Image, ImageDraw, ImageFont

BG, PANEL, GRID, TXT, MUTED = (17, 20, 28), (26, 31, 43), (42, 48, 64), (235, 238, 245), (136, 146, 166)
UP, DOWN, WARN = (38, 202, 140), (240, 80, 90), (245, 190, 60)
_FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf", "arial.ttf"]
_BOLD = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf", "arialbd.ttf"]


def font(size: int, bold: bool = False):
    for p in (_BOLD if bold else _FONTS):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _out(img: Image.Image) -> io.BytesIO:
    b = io.BytesIO(); img.save(b, "PNG"); b.seek(0); return b


def _num(x, d=0) -> str:
    return f"{Decimal(x):,.{d}f}"


def _col(v) -> tuple:
    return UP if Decimal(v) >= 0 else DOWN


def _canvas(w, h, title, sub=""):
    img = Image.new("RGB", (w, h), BG); d = ImageDraw.Draw(img)
    d.text((28, 20), title, font=font(30, True), fill=TXT)
    if sub: d.text((28, 62), sub, font=font(16), fill=MUTED)
    return img, d


def _row(d, y, cols, widths, fill=TXT, f=None, x0=28):
    x = x0; f = f or font(18)
    for t, w in zip(cols, widths):
        if isinstance(t, tuple): t, c = t
        else: c = fill
        d.text((x, y), str(t), font=f, fill=c); x += w


def draw_candlestick_chart(candles, symbol="", tf="1M", status="", w=900, h=520, decimals=0) -> io.BytesIO:
    img, d = _canvas(w, h, f"{symbol}  ·  {tf}", status)
    L, R, T, B, VB = 20, 110, 95, 40, 90          # lề trái/phải/trên/dưới + vùng khối lượng
    cx0, cx1, cy0, cy1 = L, w - R, T, h - B - VB
    if not candles:
        d.text((w // 2 - 80, h // 2), "Không có dữ liệu", font=font(22), fill=MUTED); return _out(img)
    hi = max(c.h for c in candles); lo = min(c.l for c in candles)
    pad = (hi - lo) * Decimal("0.05") or Decimal(1); hi += pad; lo -= pad
    py = lambda p: cy1 - float((Decimal(p) - lo) / (hi - lo)) * (cy1 - cy0)
    for i in range(6):                                     # lưới + trục giá
        y = cy0 + (cy1 - cy0) * i / 5; price = hi - (hi - lo) * i / 5
        d.line([(cx0, y), (cx1, y)], fill=GRID)
        if abs(y - py(candles[-1].c)) > 16: d.text((cx1 + 8, y - 9), _num(price, decimals), font=font(14), fill=MUTED)
    n = len(candles); step = (cx1 - cx0) / n; bw = max(2, int(step * 0.62))
    vmax = max(c.v for c in candles) or 1
    for i, c in enumerate(candles):
        x = cx0 + step * (i + .5); col = UP if c.c >= c.o else DOWN
        d.line([(x, py(c.h)), (x, py(c.l))], fill=col, width=1)                         # bóng
        yo, yc = py(c.o), py(c.c)
        d.rectangle([x - bw / 2, min(yo, yc), x + bw / 2, max(yo, yc) + 1], fill=col)   # thân
        vh = c.v / vmax * (VB - 28); d.rectangle([x - bw / 2, h - B - vh, x + bw / 2, h - B], fill=col)
        if i % max(1, n // 6) == 0:
            fmt = "%H:%M" if tf == "1D" else "%d/%m"
            d.text((x - 16, h - B + 6), time.strftime(fmt, time.localtime(c.ts)), font=font(13), fill=MUTED)
    last = candles[-1].c; y = py(last)
    d.line([(cx0, y), (cx1, y)], fill=WARN, width=1)
    d.rectangle([cx1, y - 11, w - 6, y + 11], fill=WARN); d.text((cx1 + 5, y - 9), _num(last, decimals), font=font(14, True), fill=BG)
    d.text((cx0, cy1 + 4), "Khối lượng", font=font(12), fill=MUTED)
    return _out(img)


def draw_market_list(rows, title="Bảng giá", page=1, pages=1) -> io.BytesIO:
    """rows: [(symbol, name, exchange, price, change_pct, volume)]"""
    h = 120 + 44 * max(1, len(rows)) + 20
    img, d = _canvas(820, h, title, f"Trang {page}/{pages}")
    wd = [110, 270, 100, 150, 110]
    _row(d, 92, ["Mã", "Tên", "Sàn", "Giá", "%"], wd, MUTED, font(15))
    for i, (s, n, ex, p, ch, v) in enumerate(rows):
        y = 122 + 44 * i
        if i % 2 == 0: d.rectangle([16, y - 6, 804, y + 32], fill=PANEL)
        _row(d, y, [s, n[:18], ex, _num(p, 0 if Decimal(p) >= 100 else 2), (f"{Decimal(ch):+.2f}%", _col(ch))], wd, f=font(18, True))
    return _out(img)


def draw_market_dashboard(user, total, wallet, pnl_today, stocks, cryptos, status) -> io.BytesIO:
    img, d = _canvas(900, 560, "Thị trường ZenCash", f"{user}  ·  Dữ liệu: {status}")
    for i, (lab, val, col) in enumerate([("Tổng tài sản", total, TXT), ("Ví giao dịch", wallet, TXT), ("Lãi/lỗ hôm nay", pnl_today, _col(pnl_today))]):
        x = 28 + i * 290; d.rounded_rectangle([x, 100, x + 270, 190], 14, fill=PANEL)
        d.text((x + 16, 112), lab, font=font(15), fill=MUTED)
        d.text((x + 16, 142), (f"{Decimal(val):+,}" if i == 2 else f"{Decimal(val):,}") + " ZC", font=font(24, True), fill=col)
    for k, (title, items) in enumerate([("Cổ phiếu nổi bật", stocks), ("Crypto (USD)", cryptos)]):
        x0 = 28 + k * 440; d.text((x0, 215), title, font=font(20, True), fill=TXT)
        for i, (s, p, ch) in enumerate(items[:6]):
            y = 255 + i * 46; d.rounded_rectangle([x0, y, x0 + 420, y + 38], 8, fill=PANEL)
            d.text((x0 + 12, y + 8), s, font=font(18, True), fill=TXT)
            d.text((x0 + 130, y + 8), _num(p, 0 if Decimal(p) >= 100 else 2), font=font(17), fill=TXT)
            d.text((x0 + 320, y + 8), f"{Decimal(ch):+.2f}%", font=font(17, True), fill=_col(ch))
    return _out(img)


def draw_stock_detail(asset, quote, candles, tf="1M") -> io.BytesIO:
    dec = 0 if quote.price >= 100 else 2
    chart = Image.open(draw_candlestick_chart(candles, asset.symbol, tf, "", 900, 430, dec))
    img = Image.new("RGB", (900, 540), BG); d = ImageDraw.Draw(img)
    d.text((28, 16), f"{asset.symbol} · {asset.name}", font=font(26, True), fill=TXT)
    d.text((28, 54), f"{asset.exchange}  ·  {quote.status.upper()}  ·  {time.strftime('%H:%M:%S', time.localtime(quote.ts))}", font=font(14), fill=MUTED)
    d.text((620, 16), _num(quote.price, dec), font=font(30, True), fill=_col(quote.change_pct))
    d.text((620, 56), f"{quote.change_pct:+.2f}%", font=font(18, True), fill=_col(quote.change_pct))
    img.paste(chart.crop((0, 70, 900, 430)), (0, 85))
    for i, (k, v) in enumerate([("Tham chiếu", quote.ref), ("Mở", quote.open), ("Cao", quote.high), ("Thấp", quote.low), ("KL", quote.volume)]):
        x = 28 + i * 175; d.text((x, 462), k, font=font(14), fill=MUTED)
        d.text((x, 486), _num(v, dec if k != "KL" else 0), font=font(19, True), fill=TXT)
    return _out(img)


def draw_portfolio(user, wallet, rows, realized) -> io.BytesIO:
    """rows: [(symbol, qty_text, avg_cost, value, unrealized or None)]"""
    h = 230 + 44 * max(1, len(rows))
    img, d = _canvas(900, h, "Danh mục đầu tư", user)
    d.text((28, 96), f"Tiền khả dụng: {Decimal(wallet):,} ZC", font=font(20, True), fill=TXT)
    d.text((460, 96), f"Lãi/lỗ đã thực hiện: {Decimal(realized):+,}", font=font(20, True), fill=_col(realized))
    wd = [110, 170, 190, 190, 200]; _row(d, 145, ["Mã", "Số lượng", "Giá vốn TB", "Giá trị", "Lãi/lỗ chưa TH"], wd, MUTED, font(15))
    if not rows: d.text((28, 190), "Chưa nắm giữ tài sản nào.", font=font(18), fill=MUTED)
    for i, (s, q, avg, val, un) in enumerate(rows):
        y = 180 + i * 44; d.rectangle([16, y - 6, 884, y + 32], fill=PANEL if i % 2 == 0 else BG)
        _row(d, y, [s, q, _num(avg, 2), "N/A" if val is None else _num(val), ("N/A", MUTED) if un is None else (f"{Decimal(un):+,}", _col(un))], wd, f=font(17))
    return _out(img)


def draw_trade_receipt(ref, user, side, symbol, qty_text, price, gross, fee, pnl, total_after) -> io.BytesIO:
    img, d = _canvas(640, 470, "Biên lai giao dịch", ref)
    col = UP if side == "BUY" else DOWN
    d.rounded_rectangle([28, 100, 612, 150], 12, fill=col); d.text((48, 112), f"{'MUA' if side == 'BUY' else 'BÁN'}  {symbol}", font=font(24, True), fill=BG)
    lines = [("Người dùng", user), ("Số lượng", qty_text), ("Giá khớp (VND)", _num(price, 2)), ("Giá trị", f"{Decimal(gross):,} ZC"),
             ("Phí", f"{Decimal(fee):,} ZC"), ("Lãi/lỗ", f"{Decimal(pnl):+,} ZC" if side == "SELL" else "—"), ("Số dư ví sau GD", f"{Decimal(total_after):,} ZC")]
    for i, (k, v) in enumerate(lines):
        y = 170 + i * 40; d.text((40, y), k, font=font(17), fill=MUTED); d.text((260, y), str(v), font=font(18, True), fill=TXT)
    d.text((28, 445), "Giao dịch mô phỏng bằng tiền ảo • Không phải tiền thật", font=font(13), fill=MUTED)
    return _out(img)



def draw_money_receipt(ref, user, action, amount, bank_after, wallet_after) -> io.BytesIO:
    """Tạo biên lai PNG cho giao dịch nạp/rút ZenCash thành công."""
    title = "Biên lai nạp tiền" if action == "DEPOSIT" else "Biên lai rút tiền"
    img, d = _canvas(640, 390, title, ref)
    col = UP if action == "DEPOSIT" else WARN
    d.rounded_rectangle([28, 100, 612, 150], 12, fill=col)
    d.text((48, 112), f"{'NẠP TIỀN' if action == 'DEPOSIT' else 'RÚT TIỀN'}  ZenCash", font=font(24, True), fill=BG)
    lines = [("Người dùng", user), ("Số tiền", f"{Decimal(amount):,} ZC"),
             ("Số dư ngân hàng", f"{Decimal(bank_after):,} ZC"),
             ("Số dư ví giao dịch", f"{Decimal(wallet_after):,} ZC"),
             ("Trạng thái", "THÀNH CÔNG")]
    for i, (k, v) in enumerate(lines):
        y = 170 + i * 38
        d.text((40, y), k, font=font(17), fill=MUTED)
        d.text((260, y), str(v), font=font(18, True), fill=TXT)
    d.text((28, 365), "Giao dịch mô phỏng bằng tiền ảo • Không phải tiền thật", font=font(13), fill=MUTED)
    return _out(img)
