"""Lấy giá, tách khỏi logic giao dịch.
- yahoo: endpoint công khai Yahoo Finance (có thể trễ, không có SLA). Cổ phiếu VN dùng hậu tố .VN, crypto dùng XXX-USD.
- http: API riêng (config.API_URL có {symbol}).
- simulated: dữ liệu ngẫu nhiên, luôn gắn nhãn, chỉ để thử.
Không bao giờ tự rơi về giá giả khi lỗi: trả status 'stale' hoặc 'unavailable' để giao diện khóa đặt lệnh."""
import json
import random
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from . import config
from .models import Asset, Quote, Candle

ASSETS: dict[str, Asset] = {}
for s, n, ex, p in config.STOCKS:
    ASSETS[s] = Asset(s, n, "stock", ex, Decimal(p))
for s, n, p in config.CRYPTOS:
    ASSETS[s] = Asset(s, n, "crypto", "CRYPTO", Decimal(str(p)))

TRADABLE = ("live", "delayed", "simulated")
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval={itv}"
TF = {"1D": ("1d", "5m"), "1W": ("5d", "30m"), "1M": ("1mo", "1d"), "3M": ("3mo", "1d"), "1Y": ("1y", "1wk")}
UA = {"User-Agent": "Mozilla/5.0 (compatible; ZenMarket/2.0)"}
FX = {"usd_vnd": config.USDT_TO_VND, "ts": 0.0}     # USD(≈USDT)→VND


def to_vnd(asset: Asset, price) -> Decimal:
    # Crypto và dầu thô được định giá bằng USD
    if asset.kind == "crypto" or asset.symbol in {"CL=F", "BZ=F"}:
        return Decimal(str(price)) * FX["usd_vnd"]

    # Cổ phiếu Việt Nam vốn đã có giá VND
    return Decimal(str(price))

def yahoo_symbol(a: Asset) -> str:
    # Yahoo Finance futures symbols (e.g. CL=F, BZ=F) must stay unchanged.
    # Vietnamese stocks use .VN; crypto tickers use -USD.
    if a.symbol.endswith("=F"):
        return a.symbol
    if a.kind == "stock":
        return f"{a.symbol}.VN"
    return f"{a.symbol}-USD"


def is_tradable(q: Quote) -> bool:
    return q.status in TRADABLE and time.time() - q.ts <= config.STALE_AFTER


class MarketData:
    def __init__(self):
        self.q_cache: dict[str, tuple[float, Quote]] = {}
        self.c_cache: dict[tuple, tuple[float, list]] = {}
        self.fail_at: dict[str, float] = {}
        self.last_error = ""
        self.source = config.DATA_SOURCE
        self.lock = threading.Lock()

    # ---------- trạng thái ----------
    def status(self) -> str:
        if self.source == "simulated":
            return "MÔ PHỎNG (không phải giá thị trường)"
        age = [time.time() - q.ts for _, q in self.q_cache.values() if q.status in TRADABLE]
        if not age:
            return f"Chưa có dữ liệu ({self.last_error or 'đang tải'})"
        tag = "Yahoo Finance, có thể trễ" if self.source == "yahoo" else "API"
        return f"{tag} • cập nhật {int(min(age))}s trước" + (f" • lỗi một phần: {self.last_error}" if self.last_error else "")

    # ---------- HTTP ----------
    def _get(self, url: str) -> dict:
        req = urllib.request.Request(url, headers=UA)
        if self.source == "http" and config.API_TOKEN:
            req.add_header("Authorization", f"Bearer {config.API_TOKEN}")
        with urllib.request.urlopen(req, timeout=config.HTTP_TIMEOUT) as r:
            return json.loads(r.read().decode())

    def _yahoo_chart(self, sym: str, rng: str, itv: str):
        j = self._get(YAHOO.format(sym=sym, rng=rng, itv=itv))
        ch = j.get("chart", {})
        if ch.get("error"): raise RuntimeError(str(ch["error"])[:60])
        res = (ch.get("result") or [None])[0]
        if not res: raise RuntimeError("no data")
        return res

    def _refresh_fx(self):
        if time.time() - FX["ts"] < 600: return
        try:
            res = self._yahoo_chart("USDVND=X", "1d", "5m")
            p = res["meta"].get("regularMarketPrice")
            if p and float(p) > 1000: FX["usd_vnd"], FX["ts"] = Decimal(str(p)), time.time()
        except Exception:
            FX["ts"] = time.time() - 540      # thử lại sau ~1 phút, giữ tỉ giá cũ

    @staticmethod
    def _candles_from(res, mult: Decimal) -> list[Candle]:
        ts = res.get("timestamp") or []; ind = (res.get("indicators", {}).get("quote") or [{}])[0]
        out = []
        for i, t in enumerate(ts):
            try:
                o, h, l, c = (ind["open"][i], ind["high"][i], ind["low"][i], ind["close"][i])
                if None in (o, h, l, c): continue
                out.append(Candle(int(t), Decimal(str(o)) * mult, Decimal(str(h)) * mult, Decimal(str(l)) * mult, Decimal(str(c)) * mult, int((ind.get("volume") or [0] * len(ts))[i] or 0)))
            except (IndexError, KeyError, TypeError, ValueError):
                continue
        return out

    def _fetch_yahoo(self, a: Asset) -> Quote:
        res = self._yahoo_chart(yahoo_symbol(a), "1d", "5m"); meta = res.get("meta", {})
        price = meta.get("regularMarketPrice")
        if price is None: raise RuntimeError("no price")
        candles = self._candles_from(res, Decimal(1))
        ref = Decimal(str(meta.get("chartPreviousClose") or meta.get("previousClose") or price))
        D = lambda x: Decimal(str(x))
        ts = int(meta.get("regularMarketTime") or time.time())
        vol = int(meta.get("regularMarketVolume") or sum(c.v for c in candles))
        # status: nếu mốc giá cũ hơn 15 phút => 'delayed' (thị trường đóng cửa/trễ), ts = lần lấy dữ liệu thành công
        status = "live" if time.time() - ts < 900 else "delayed"
        return Quote(a.symbol, D(price), ref, D(meta.get("regularMarketOpen") or (candles[0].o if candles else price)),
                     D(meta.get("regularMarketDayHigh") or price), D(meta.get("regularMarketDayLow") or price), vol, int(time.time()), status)

    def _fetch_http(self, a: Asset) -> Quote:
        j = self._get(config.API_URL.format(symbol=a.symbol)); D = lambda k: Decimal(str(j[k]))
        return Quote(a.symbol, D("price"), D("ref"), D("open"), D("high"), D("low"), int(j.get("volume", 0)), int(time.time()), j.get("status", "delayed"))

    def _simulate(self, a: Asset) -> Quote:
        rng = random.Random(f"{a.symbol}:{int(time.time() // config.CACHE_TTL)}")
        day = random.Random(f"{a.symbol}:{int(time.time() // 86400)}")
        base = a.ref_price * (1 + Decimal(str(day.uniform(-0.04, 0.04))))
        price = base * (1 + Decimal(str(rng.uniform(-0.004, 0.004))))
        if a.kind == "stock": price = (price // 100) * 100 or a.ref_price
        return Quote(a.symbol, price, a.ref_price, base, max(price, base) * Decimal("1.004"), min(price, base) * Decimal("0.996"), day.randint(10_000, 5_000_000), int(time.time()), "simulated")

    # ---------- API công khai ----------
    def quote(self, symbol: str) -> Quote:
        now = time.time(); a = ASSETS[symbol]
        hit = self.q_cache.get(symbol)
        if hit and now - hit[0] < config.CACHE_TTL: return hit[1]
        if self.source == "simulated":
            q = self._simulate(a)
        elif now - self.fail_at.get(symbol, 0) < config.RETRY_AFTER_FAIL:
            return self._fallback(a, hit)
        else:
            try:
                if a.kind == "crypto" and self.source == "yahoo": self._refresh_fx()
                q = self._fetch_yahoo(a) if self.source == "yahoo" else self._fetch_http(a)
                self.last_error = ""
            except (urllib.error.URLError, TimeoutError, RuntimeError, KeyError, ValueError, json.JSONDecodeError) as e:
                self.fail_at[symbol] = now; self.last_error = f"{symbol}: {type(e).__name__}"
                return self._fallback(a, hit)
        self.q_cache[symbol] = (now, q)
        return q

    def _fallback(self, a: Asset, hit) -> Quote:
        """Lỗi nguồn: giữ giá thật gần nhất (đánh dấu stale), nếu chưa từng có thì 'unavailable' (giá tham chiếu chỉ để hiển thị)."""
        if hit:
            q = hit[1]; return Quote(q.symbol, q.price, q.ref, q.open, q.high, q.low, q.volume, q.ts, "stale" if time.time() - q.ts > config.STALE_AFTER else q.status)
        return Quote(a.symbol, a.ref_price, a.ref_price, a.ref_price, a.ref_price, a.ref_price, 0, 0, "unavailable")

    def force_refresh(self) -> None:
        """Nút 'Cập nhật': xóa cache để lấy giá mới, nhưng tối đa 1 lần / 15 giây."""
        if time.time() - getattr(self, "_forced", 0) < 15: return
        self._forced = time.time(); self.q_cache.clear(); self.fail_at.clear()

    def prefetch(self, symbols) -> None:
        """Tải song song các mã còn thiếu cache (tối đa 4 luồng) để dashboard không chờ tuần tự."""
        todo = [s for s in symbols if not (s in self.q_cache and time.time() - self.q_cache[s][0] < config.CACHE_TTL)]
        if self.source != "simulated" and len(todo) > 1:
            with ThreadPoolExecutor(4) as ex: list(ex.map(self.quote, todo))

    def candles(self, symbol: str, tf: str = "1M") -> list[Candle]:
        a = ASSETS[symbol]; key = (symbol, tf); now = time.time()
        hit = self.c_cache.get(key)
        if hit and now - hit[0] < 120: return hit[1]
        if self.source == "simulated": return self._sim_candles(a, tf)
        if self.source != "yahoo": return hit[1] if hit else []
        try:
            rng, itv = TF.get(tf, TF["1M"])
            if a.kind == "crypto": self._refresh_fx()
            res = self._yahoo_chart(yahoo_symbol(a), rng, itv)
            out = self._candles_from(res, Decimal(1))     # giữ nguyên đơn vị gốc (VND cổ phiếu / USD crypto)
            if out: self.c_cache[key] = (now, out)
            return out or (hit[1] if hit else [])
        except Exception as e:
            self.last_error = f"{symbol} nến: {type(e).__name__}"
            return hit[1] if hit else []

    def _sim_candles(self, a: Asset, tf: str) -> list[Candle]:
        n, step = {"1D": (48, 1800), "1W": (56, 10800), "1M": (30, 86400), "3M": (60, 86400), "1Y": (52, 604800)}.get(tf, (30, 86400))
        rng = random.Random(f"{a.symbol}:{tf}:{int(time.time() // step)}"); q = self.quote(a.symbol)
        closes = [q.price]
        for _ in range(n - 1): closes.append(closes[-1] / (1 + Decimal(str(rng.uniform(-0.015, 0.015)))))
        closes.reverse(); end = int(time.time() // step) * step; out = []
        for i, c in enumerate(closes):
            o = closes[i - 1] if i else c
            out.append(Candle(end - (n - 1 - i) * step, o, max(o, c) * (1 + Decimal(str(rng.uniform(0, .008)))), min(o, c) * (1 - Decimal(str(rng.uniform(0, .008)))), c, rng.randint(1000, 90000)))
        return out
