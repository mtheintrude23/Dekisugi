from __future__ import annotations

import asyncio
import io
import logging
import math
import os
import time
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from functools import lru_cache
from pathlib import Path
from typing import Any

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont

log = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
ASSET_DIR = BASE_DIR / "assets" / "weather"
FONT_PATH = ASSET_DIR / "Itim-Regular.ttf"

# MET Norway (Yr) không có API tìm địa điểm, nên dùng OpenStreetMap Nominatim để đổi tên -> toạ độ.
# Chính sách Nominatim: User-Agent nhận dạng ứng dụng, tối đa 1 yêu cầu/giây, nên cache kết quả.
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
FORECAST_URL = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
# MET Norway BẮT BUỘC User-Agent nhận dạng ứng dụng + thông tin liên hệ, nếu không sẽ bị chặn (403).
USER_AGENT = os.getenv("WEATHER_USER_AGENT", "Zenova/1.0 (set WEATHER_USER_AGENT with your contact)")

WMO = {
    0: "Trời quang", 1: "Ít mây", 2: "Mây rải rác", 3: "Nhiều mây",
    45: "Sương mù", 48: "Sương mù đóng băng",
    51: "Mưa phùn nhẹ", 53: "Mưa phùn vừa", 55: "Mưa phùn dày",
    56: "Mưa phùn đóng băng nhẹ", 57: "Mưa phùn đóng băng dày",
    61: "Mưa nhẹ", 63: "Mưa vừa", 65: "Mưa lớn",
    66: "Mưa đóng băng nhẹ", 67: "Mưa đóng băng nặng",
    68: "Mưa lẫn tuyết nhẹ", 69: "Mưa lẫn tuyết",
    71: "Tuyết nhẹ", 73: "Tuyết vừa", 75: "Tuyết dày",
    77: "Hạt tuyết", 80: "Mưa rào nhẹ", 81: "Mưa rào vừa",
    82: "Mưa rào mạnh", 85: "Mưa rào tuyết nhẹ", 86: "Mưa rào tuyết mạnh",
    95: "Dông", 96: "Dông kèm mưa đá nhẹ", 99: "Dông kèm mưa đá mạnh",
}

WEEKDAYS_VI = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]


class WeatherError(Exception):
    """Lỗi nghiệp vụ có thể hiển thị trực tiếp cho người dùng."""


def _num(value: Any, default: float | None = None) -> float | None:
    """Trả về số nếu hợp lệ, ngược lại trả về default (API có thể trả null)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if isinstance(value, float) and math.isnan(value):
        return default
    return value


def weather_label(code: int | None) -> str:
    if code is None:
        return "Chưa rõ"
    try:
        return WMO.get(int(code), "Chưa rõ")
    except (TypeError, ValueError):
        return "Chưa rõ"


def _vi_day(date: datetime) -> str:
    return WEEKDAYS_VI[date.weekday()]


_FONT_FALLBACKS = [
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    Path("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
    Path("/Library/Fonts/Arial Unicode.ttf"),
    Path("C:/Windows/Fonts/arialbd.ttf"),
    Path("C:/Windows/Fonts/arial.ttf"),
]


# Ánh xạ symbol_code của MET Norway -> mã WMO để dùng chung nhãn/biểu tượng.
_SYMBOL_TO_CODE = {
    "clearsky": 0, "fair": 1, "partlycloudy": 2, "cloudy": 3, "fog": 45,
    "lightrain": 61, "rain": 63, "heavyrain": 65,
    "lightrainshowers": 80, "rainshowers": 81, "heavyrainshowers": 82,
    "lightsleet": 68, "sleet": 69, "heavysleet": 69,
    "lightsleetshowers": 68, "sleetshowers": 69, "heavysleetshowers": 69,
    "lightsnow": 71, "snow": 73, "heavysnow": 75,
    "lightsnowshowers": 85, "snowshowers": 85, "heavysnowshowers": 86,
}
_SEVERITY = {0: 0, 1: 1, 2: 2, 3: 3, 45: 4, 80: 5, 61: 6, 68: 6, 71: 6, 85: 6, 81: 7,
             63: 8, 73: 8, 69: 8, 82: 9, 65: 10, 75: 10, 86: 10, 95: 12}


def symbol_to_code(symbol: str | None) -> int | None:
    if not symbol:
        return None
    base = symbol
    for suffix in ("_day", "_night", "_polartwilight"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    if "thunder" in base:
        return 95
    return _SYMBOL_TO_CODE.get(base)


def _solar_elevation(lat: float, lon: float, when: datetime) -> float:
    """Độ cao mặt trời (độ) theo công thức xấp xỉ của NOAA; dùng để biết ngày/đêm."""
    d = when.astimezone(timezone.utc)
    frac = d.hour + d.minute / 60
    g = 2 * math.pi / 365 * (d.timetuple().tm_yday - 1 + (frac - 12) / 24)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                       - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g)
            - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
            - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    ha = math.radians((frac * 60 + eqtime + 4 * lon) / 4 - 180)
    la = math.radians(lat)
    sin_el = math.sin(la) * math.sin(decl) + math.cos(la) * math.cos(decl) * math.cos(ha)
    return math.degrees(math.asin(max(-1.0, min(1.0, sin_el))))


def _estimate_uv(lat: float, lon: float, when: datetime, cloud_pct: float | None) -> float:
    """Ước tính chỉ số UV khi MET Norway không trả về (endpoint compact không có UV).
    UV trời quang ≈ 12.5·cos(thiên đỉnh)^2.42 (Madronich), giảm theo độ che phủ mây."""
    el = _solar_elevation(lat, lon, when)
    if el <= 0:
        return 0.0
    mu0 = math.sin(math.radians(el))
    uv = 12.5 * mu0 ** 2.42
    if cloud_pct is not None:
        uv *= 1 - 0.75 * (max(0.0, min(100.0, cloud_pct)) / 100) ** 3.4
    return uv


def is_daytime(lat: float | None, lon: float | None, when: datetime, symbol: str | None = None) -> bool:
    # symbol_code của MET Norway (vd "clearsky_night") là nguồn chính xác nhất khi có hậu tố.
    if symbol:
        if symbol.endswith("_night"):
            return False
        if symbol.endswith("_day"):
            return True
    if lat is None or lon is None:
        return 6 <= when.hour < 18
    return _solar_elevation(lat, lon, when) > -0.833


def _symbol_of(block: dict[str, Any] | None) -> int | None:
    if not block:
        return None
    return symbol_to_code(((block.get("summary") or {}).get("symbol_code")))


def _apparent_temperature(temp: float | None, rh: float | None, wind_ms: float | None) -> float | None:
    """MET Norway không có nhiệt độ cảm nhận; tính theo công thức Steadman (BoM Úc)."""
    if temp is None:
        return None
    rh = 50.0 if rh is None else rh
    wind_ms = 0.0 if wind_ms is None else wind_ms
    e = rh / 100 * 6.105 * math.exp(17.27 * temp / (237.7 + temp))
    return temp + 0.33 * e - 0.70 * wind_ms - 4.0


def build_weather(raw: dict[str, Any], tz: ZoneInfo, tz_name: str,
                  lat: float | None = None, lon: float | None = None) -> dict[str, Any]:
    """Chuyển JSON Locationforecast (UTC) thành dữ liệu hiện tại + theo ngày theo giờ địa phương."""
    try:
        series = raw["properties"]["timeseries"]
        entries = [
            (datetime.fromisoformat(e["time"].replace("Z", "+00:00")).astimezone(tz), e["data"])
            for e in series
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise WeatherError("Dữ liệu trả về từ MET Norway không hợp lệ.") from exc
    if not entries:
        raise WeatherError("MET Norway không trả về dữ liệu dự báo.")

    now_t, now_d = entries[0]
    inst = (now_d.get("instant") or {}).get("details") or {}
    temp = _num(inst.get("air_temperature"))
    rh = _num(inst.get("relative_humidity"))
    wind_ms = _num(inst.get("wind_speed"))
    cur_code = (_symbol_of(now_d.get("next_1_hours")) if now_d.get("next_1_hours") else None)
    if cur_code is None:
        cur_code = _symbol_of(now_d.get("next_6_hours")) or _symbol_of(now_d.get("next_12_hours"))
    apparent = _apparent_temperature(temp, rh, wind_ms)
    cur_symbol = (((now_d.get("next_1_hours") or now_d.get("next_6_hours") or {}).get("summary") or {})
                  .get("symbol_code"))
    current = {
        "is_day": 1 if is_daytime(lat, lon, now_t, cur_symbol) else 0,
        "time": now_t.isoformat(timespec="minutes"),
        "temperature_2m": temp,
        "weather_code": cur_code,
        "relative_humidity_2m": rh,
        "apparent_temperature": apparent,
        "wind_speed_10m": wind_ms * 3.6 if wind_ms is not None else None,  # m/s -> km/h
        "cloud_cover": _num(inst.get("cloud_area_fraction")),
    }

    days: dict[date, dict[str, Any]] = {}
    for t, data in entries:
        day = days.setdefault(t.date(), {
            "temps": [], "rain": 0.0, "has_rain": False, "pop": [], "uv": [],
            "noon_codes": [], "all_codes": [], "uv_est": [],
        })
        det = (data.get("instant") or {}).get("details") or {}
        v = _num(det.get("air_temperature"))
        if v is not None:
            day["temps"].append(v)
        v = _num(det.get("ultraviolet_index_clear_sky"))
        if v is not None:
            day["uv"].append(v)
        elif lat is not None and lon is not None:
            day["uv_est"].append(_estimate_uv(lat, lon, t, _num(det.get("cloud_area_fraction"))))
        n1, n6, n12 = data.get("next_1_hours"), data.get("next_6_hours"), data.get("next_12_hours")
        d1 = (n1 or {}).get("details") or {}
        d6 = (n6 or {}).get("details") or {}
        for key in ("air_temperature_max", "air_temperature_min"):
            v = _num(d6.get(key))
            if v is not None:
                day["temps"].append(v)
        # Mưa: dùng khối 1 giờ nếu có; sau ~60 giờ dữ liệu chỉ còn khối 6 giờ,
        # nên chỉ cộng khối 6 giờ khi entry không có khối 1 giờ (tránh cộng trùng).
        amount = _num(d1.get("precipitation_amount")) if n1 else None
        if amount is None and not n1:
            amount = _num(d6.get("precipitation_amount"))
        if amount is not None:
            day["rain"] += amount
            day["has_rain"] = True
        for det_p in (d1, d6):
            v = _num(det_p.get("probability_of_precipitation"))
            if v is not None:
                day["pop"].append(v)
        code = _symbol_of(n6) if n6 else None
        if code is None:
            code = _symbol_of(n12) if n12 else None
        if code is None:
            code = _symbol_of(n1) if n1 else None
        if code is not None:
            day["all_codes"].append(code)
            if 6 <= t.hour <= 14:  # các khối 6 giờ phủ ban ngày (≈06–20h)
                day["noon_codes"].append(code)

    keys = sorted(days)[:6]  # hôm nay + 5 ngày kế tiếp

    def pick(day):
        pool = day["noon_codes"] or day["all_codes"]
        return max(pool, key=lambda c: _SEVERITY.get(c, 0)) if pool else None

    daily = {
        "time": [k.isoformat() for k in keys],
        "weather_code": [pick(days[k]) for k in keys],
        "temperature_2m_max": [max(days[k]["temps"]) if days[k]["temps"] else None for k in keys],
        "temperature_2m_min": [min(days[k]["temps"]) if days[k]["temps"] else None for k in keys],
        "precipitation_probability_max": [max(days[k]["pop"]) if days[k]["pop"] else None for k in keys],
        "precipitation_sum": [round(days[k]["rain"], 1) if days[k]["has_rain"] else None for k in keys],
        "uv_index_max": [
            max(days[k]["uv"]) if days[k]["uv"]
            else (max(days[k]["uv_est"]) if days[k]["uv_est"] else None)
            for k in keys
        ],
        "uv_estimated": not any(days[k]["uv"] for k in keys),
    }
    return {"timezone": tz_name, "current": current, "daily": daily}


@lru_cache(maxsize=64)
def _font(size: int):
    # Itim và DejaVu/Arial đều hỗ trợ tiếng Việt có dấu.
    for path in [FONT_PATH, *_FONT_FALLBACKS]:
        try:
            if path.exists():
                return ImageFont.truetype(str(path), size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:  # Pillow cũ không nhận tham số size
        return ImageFont.load_default()


def _timezone_at(lat: float, lon: float) -> str:
    """Nominatim không trả múi giờ: tra offline bằng tzfpy (pip install tzfpy)."""
    try:
        from tzfpy import get_tz
        name = get_tz(lon, lat)
        if name:
            return name
    except Exception:  # thiếu thư viện hoặc lỗi tra cứu -> ước lượng theo kinh độ
        log.warning("Không tra được múi giờ bằng tzfpy, ước lượng theo kinh độ")
    offset = round(lon / 15)
    return "UTC" if offset == 0 else f"Etc/GMT{-offset:+d}"


class WeatherAPI:
    def __init__(self):
        self._geo_lock = asyncio.Lock()
        self._last_geo = 0.0
        self.session: aiohttp.ClientSession | None = None
        # cache[key] = {"payload", "expires" (epoch), "last_modified"}
        self.cache: dict[str, dict[str, Any]] = {}
        self.geo_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self.geo_ttl = 86400

    async def get_session(self) -> aiohttp.ClientSession:
        if self.session is None or self.session.closed:
            timeout = aiohttp.ClientTimeout(total=18, connect=7)
            self.session = aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": USER_AGENT})
        return self.session

    async def request_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        session = await self.get_session()
        async with session.get(url, params=params) as response:
            if response.status == 429:
                raise WeatherError("Dịch vụ đang giới hạn yêu cầu. Hãy thử lại sau.")
            if response.status == 403:
                raise WeatherError(
                    "Dịch vụ từ chối yêu cầu (403). Hãy đặt biến môi trường "
                    "WEATHER_USER_AGENT gồm tên ứng dụng và thông tin liên hệ."
                )
            response.raise_for_status()
            return await response.json()

    @staticmethod
    def _trim(store: dict, limit: int = 256):
        # Tránh cache phình to vô hạn: bỏ các mục cũ nhất.
        while len(store) > limit:
            store.pop(next(iter(store)))

    async def geocode(self, place: str) -> dict[str, Any]:
        key = place.casefold().strip()
        now = time.time()
        cached = self.geo_cache.get(key)
        if cached and now - cached[0] < self.geo_ttl:
            return cached[1]

        # Nominatim giới hạn 1 yêu cầu/giây: xếp hàng và giãn cách giữa các lần gọi.
        async with self._geo_lock:
            wait = 1.1 - (time.monotonic() - self._last_geo)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                data = await self.request_json(NOMINATIM_URL, {
                    "q": place, "format": "jsonv2", "limit": 5,
                    "addressdetails": 1, "accept-language": "vi",
                })
            finally:
                self._last_geo = time.monotonic()

        results = data if isinstance(data, list) else []
        if not results:
            raise WeatherError(f"Không tìm thấy địa điểm: {place}")
        # Ưu tiên khu dân cư/đơn vị hành chính hơn các điểm như cửa hàng, đường phố.
        chosen = next((r for r in results if r.get("category") in ("place", "boundary")), results[0])
        try:
            lat, lon = float(chosen["lat"]), float(chosen["lon"])
        except (KeyError, TypeError, ValueError) as exc:
            raise WeatherError("Dữ liệu địa điểm trả về không hợp lệ.") from exc

        addr = chosen.get("address") or {}
        name = (chosen.get("name")
                or next((addr[k] for k in ("city", "town", "village", "municipality", "suburb", "county", "state")
                         if addr.get(k)), None)
                or str(chosen.get("display_name", place)).split(",")[0].strip())
        location = {
            "display_name": str(chosen.get("display_name") or "").strip() or name,
            "name": name,
            "admin1": next((addr[k] for k in ("state", "province", "region", "county") if addr.get(k)), ""),
            "country": addr.get("country", ""),
            "latitude": lat,
            "longitude": lon,
            "timezone": await asyncio.to_thread(_timezone_at, lat, lon),
        }
        self.geo_cache[key] = (now, location)
        self._trim(self.geo_cache)
        return location

    async def forecast(self, place: str, force: bool = False) -> dict[str, Any]:
        location = await self.geocode(place)
        return await self.forecast_at(location, force=force)

    @staticmethod
    def _expires(response: aiohttp.ClientResponse) -> float:
        now = time.time()
        try:
            exp = parsedate_to_datetime(response.headers["Expires"]).timestamp()
        except (KeyError, TypeError, ValueError):
            exp = now + 600
        return max(exp, now + 60)

    async def forecast_at(self, location: dict[str, Any], force: bool = False) -> dict[str, Any]:
        """Lấy dự báo theo toạ độ. Tuân thủ điều khoản MET Norway: không gọi lại
        trước thời điểm `Expires`, và dùng `If-Modified-Since` khi cập nhật."""
        lat, lon = round(float(location["latitude"]), 4), round(float(location["longitude"]), 4)
        key = f"{lat:.4f},{lon:.4f}"
        entry = self.cache.get(key)
        # Trước `Expires` dữ liệu chắc chắn chưa đổi, kể cả khi bấm "Làm mới".
        if entry and time.time() < entry["expires"]:
            return entry["payload"]

        params: dict[str, Any] = {"lat": f"{lat:.4f}", "lon": f"{lon:.4f}"}
        elevation = _num(location.get("elevation"))
        if elevation is not None:
            params["altitude"] = int(round(elevation))  # giúp hiệu chỉnh nhiệt độ theo độ cao
        headers = {}
        if entry and entry["last_modified"]:
            headers["If-Modified-Since"] = entry["last_modified"]

        session = await self.get_session()
        async with session.get(FORECAST_URL, params=params, headers=headers) as response:
            if response.status == 304 and entry:
                entry["expires"] = self._expires(response)
                return entry["payload"]
            if response.status == 403:
                raise WeatherError(
                    "MET Norway từ chối yêu cầu (403). Hãy đặt biến môi trường "
                    "WEATHER_USER_AGENT gồm tên ứng dụng và thông tin liên hệ."
                )
            if response.status == 429:
                raise WeatherError("MET Norway đang giới hạn yêu cầu. Hãy thử lại sau.")
            response.raise_for_status()
            raw = await response.json()
            expires = self._expires(response)
            last_modified = response.headers.get("Last-Modified")

        tz_name = location.get("timezone") or "UTC"
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            tz, tz_name = ZoneInfo("UTC"), "UTC"
        payload = {"location": location, "weather": build_weather(raw, tz, tz_name, lat, lon)}
        self.cache[key] = {"payload": payload, "expires": expires, "last_modified": last_modified}
        self._trim(self.cache)
        return payload

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()


class WeatherRenderer:
    WIDTH, HEIGHT = 1440, 1040
    _bg: Image.Image | None = None

    def __init__(self):
        self._font_tried = False

    async def ensure_itim(self, session: aiohttp.ClientSession):
        """Tải font Itim chính thức một lần; chỉ thử lại sau khi khởi động lại bot."""
        if FONT_PATH.exists() or self._font_tried:
            return
        self._font_tried = True
        font_url = "https://raw.githubusercontent.com/google/fonts/main/ofl/itim/Itim-Regular.ttf"
        try:
            ASSET_DIR.mkdir(parents=True, exist_ok=True)
            async with session.get(font_url) as response:
                response.raise_for_status()
                content = await response.read()
            if len(content) > 10_000:
                tmp = FONT_PATH.with_suffix(".tmp")
                tmp.write_bytes(content)
                tmp.replace(FONT_PATH)  # ghi nguyên tử, tránh file font dở dang
                _font.cache_clear()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            # Vẫn render được bằng font dự phòng nếu không tải được.
            return

    @classmethod
    def _background(cls) -> Image.Image:
        # Tính nền ở độ phân giải thấp rồi phóng to: nhanh hơn ~100 lần so với
        # duyệt từng pixel (1,5 triệu vòng lặp Python sẽ chặn event loop).
        if cls._bg is None:
            k = 8
            sw, sh = cls.WIDTH // k, cls.HEIGHT // k
            small = Image.new("RGB", (sw, sh))
            px = small.load()
            for y in range(sh):
                t = y / sh
                for x in range(sw):
                    glow = max(0.0, 1 - math.sqrt(((x * k - 1120) / 900) ** 2 + ((y * k - 80) / 650) ** 2))
                    px[x, y] = (int(13 + 15 * t + 8 * glow), int(28 + 24 * t + 18 * glow),
                                int(56 + 31 * t + 25 * glow))
            cls._bg = small.resize((cls.WIDTH, cls.HEIGHT), Image.Resampling.BICUBIC)
        return cls._bg.copy()

    @staticmethod
    def _rounded(draw, box, radius, fill, outline=None, width=1):
        draw.rounded_rectangle(box, radius, fill=fill, outline=outline, width=width)

    @staticmethod
    def _text(draw, xy, value, size, fill, anchor=None, bold=False, max_width=None):
        # Vẽ mặt nạ chữ rồi làm nghiêng để mô phỏng italic; stroke tạo hiệu ứng đậm.
        value = str(value)
        stroke = 1 if bold else 0
        face = _font(size)
        if max_width:
            while size > 9 and face.getlength(value) > max_width:
                size -= 1
                face = _font(size)
        left, top, right, bottom = draw.textbbox(
            xy, value, font=face, anchor=anchor, stroke_width=stroke
        )
        left, top = int(math.floor(left)), int(math.floor(top))
        right, bottom = int(math.ceil(right)), int(math.ceil(bottom))
        pad = 8
        width = max(1, right - left + pad * 2)
        height = max(1, bottom - top + pad * 2)
        mask = Image.new("L", (width, height), 0)
        mask_draw = ImageDraw.Draw(mask)
        rel_left, rel_top = left - xy[0], top - xy[1]
        # Phải dùng cùng `anchor` khi vẽ lên mask, nếu không chữ canh giữa/phải bị lệch và cắt mất.
        mask_draw.text(
            (pad - rel_left, pad - rel_top), value, font=face, fill=255, anchor=anchor,
            stroke_width=stroke, stroke_fill=255,
        )
        shear = 0.16
        extra = int(height * shear) + 1
        # Đầu chữ nghiêng sang PHẢI (italic); bản gốc nghiêng ngược sang trái.
        slanted = mask.transform(
            (width + extra, height),
            Image.Transform.AFFINE,
            (1, shear, -shear * height, 0, 1, 0),
            resample=Image.Resampling.BICUBIC,
        )
        draw.bitmap((left - pad, top - pad), slanted, fill=fill)

    @staticmethod
    def _sun(draw, cx, cy, scale):
        gold = (255, 202, 105, 255)
        draw.ellipse((cx-27*scale, cy-27*scale, cx+27*scale, cy+27*scale), fill=gold)
        for angle in range(0, 360, 45):
            a = math.radians(angle)
            draw.line((cx+34*scale*math.cos(a), cy+34*scale*math.sin(a),
                       cx+47*scale*math.cos(a), cy+47*scale*math.sin(a)),
                      fill=gold, width=max(2, int(4*scale)))

    @staticmethod
    def _moon(draw, cx, cy, scale, stars=True):
        """Trăng lưỡi liềm = hình tròn lớn trừ hình tròn nhỏ, vẽ bằng đa giác nên nền vẫn trong suốt."""
        R, r = 30*scale, 25*scale
        ox, oy = 17*scale, -12*scale  # tâm vòng tròn khoét lệch lên phải
        step = 2
        outer = [(a, cx + R*math.cos(math.radians(a)), cy + R*math.sin(math.radians(a)))
                 for a in range(0, 360, step)]
        inside = lambda x, y: (x-(cx+ox))**2 + (y-(cy+oy))**2 < r*r
        start = next(i for i, p in enumerate(outer) if inside(p[1], p[2]))
        outer = outer[start:] + outer[:start]
        arc_out = [(x, y) for _, x, y in outer if not inside(x, y)]
        inner = [(cx+ox + r*math.cos(math.radians(a)), cy+oy + r*math.sin(math.radians(a)))
                 for a in range(0, 360, step)]
        in_outer = lambda x, y: (x-cx)**2 + (y-cy)**2 < R*R
        start = next(i for i, p in enumerate(inner) if not in_outer(*p))
        inner = inner[start:] + inner[:start]
        arc_in = [p for p in inner if in_outer(*p)]
        end = arc_out[-1]
        if (arc_in[0][0]-end[0])**2 + (arc_in[0][1]-end[1])**2 > (arc_in[-1][0]-end[0])**2 + (arc_in[-1][1]-end[1])**2:
            arc_in.reverse()
        draw.polygon(arc_out + arc_in, fill=(255, 232, 160, 255))
        if stars:
            for dx, dy, rr in ((38, -22, 3), (46, 6, 2), (26, 30, 2)):
                x, y, q = cx+dx*scale, cy+dy*scale, max(1.5, rr*scale)
                draw.ellipse((x-q, y-q, x+q, y+q), fill=(255, 240, 200, 255))

    @classmethod
    def _icon(cls, draw, cx, cy, code, scale=1.0, night=False):
        # Biểu tượng thời tiết vẽ bằng Pillow, không cần trình duyệt/SVG.
        code = int(code or 0)
        if code == 0:
            (cls._moon if night else cls._sun)(draw, cx, cy, scale)
            return
        cloud = (176, 194, 220, 255) if night else (218, 232, 248, 255)
        dx0 = 0
        if code in (1, 2):  # ít mây/mây rải rác: mặt trời hoặc trăng ló sau đám mây
            if night:
                cls._moon(draw, cx-22*scale, cy-18*scale, scale*.62, stars=False)
            else:
                cls._sun(draw, cx-22*scale, cy-18*scale, scale*.62)
            dx0 = 8*scale
        cx += dx0
        draw.ellipse((cx-42*scale, cy-8*scale, cx+7*scale, cy+37*scale), fill=cloud)
        draw.ellipse((cx-13*scale, cy-29*scale, cx+34*scale, cy+37*scale), fill=cloud)
        draw.rounded_rectangle((cx-40*scale, cy+7*scale, cx+35*scale, cy+38*scale),
                               radius=int(14*scale), fill=cloud)
        if code in (45, 48):
            for dx in (-25, 0, 25):
                draw.line((cx+(dx-8)*scale, cy+49*scale, cx+(dx+8)*scale, cy+49*scale),
                          fill=(173, 207, 231, 255), width=max(2, int(3*scale)))
        elif code in (71, 73, 75, 77, 85, 86):  # tuyết: chấm trắng thay vì vạch mưa
            r = max(2, int(4*scale))
            for dx in (-22, 0, 22):
                draw.ellipse((cx+dx*scale-r, cy+54*scale-r, cx+dx*scale+r, cy+54*scale+r),
                             fill=(240, 247, 255, 255))
        elif code >= 95:  # dông: tia sét
            draw.polygon([(cx+4*scale, cy+40*scale), (cx-14*scale, cy+62*scale),
                          (cx-2*scale, cy+62*scale), (cx-10*scale, cy+82*scale),
                          (cx+16*scale, cy+54*scale), (cx+3*scale, cy+54*scale)],
                         fill=(255, 214, 90, 255))
        elif code >= 51:
            for dx in (-22, 0, 22):
                draw.line((cx+dx*scale, cy+47*scale, cx+(dx-7)*scale, cy+62*scale),
                          fill=(104, 194, 255, 255), width=max(2, int(4*scale)))

    def render(self, payload: dict[str, Any], days: int = 5) -> io.BytesIO:
        loc, data = payload["location"], payload["weather"]
        current = data.get("current") or {}
        daily = data.get("daily") or {}
        image = self._background()
        d = ImageDraw.Draw(image, "RGBA")

        self._text(d, (72, 45), "ZENOVA", 28, (132, 202, 255, 255), bold=True)
        title = _place_title(loc).upper()
        self._text(d, (72, 87), title, 36, (247, 250, 255, 255), bold=True, max_width=1290)
        stamp = ""
        try:
            stamp = datetime.fromisoformat(current["time"]).strftime("%H:%M %d/%m/%Y") + "  •  "
        except (KeyError, TypeError, ValueError):
            pass
        self._text(d, (74, 137), f"GIỜ ĐỊA PHƯƠNG  •  {stamp}{data.get('timezone', 'AUTO')}", 17,
                   (165, 188, 218, 255))

        self._rounded(d, (64, 190, 1376, 440), 34, (28, 52, 84, 225), (111, 160, 205, 100), 2)
        self._text(d, (104, 224), "HIỆN TẠI", 18, (157, 193, 225, 255), bold=True)
        temp_val = _num(current.get("temperature_2m"))
        self._text(d, (104, 260), f"{round(temp_val)}°" if temp_val is not None else "--°",
                   104, (255, 255, 255, 255), bold=True)
        cur_code = current.get("weather_code")
        self._text(d, (112, 374), weather_label(cur_code).upper(), 23,
                   (226, 238, 250, 255), bold=True, max_width=560)
        feels = _num(current.get("apparent_temperature"), temp_val)
        hum = _num(current.get("relative_humidity_2m"))
        self._text(d, (112, 410),
                   f"Cảm giác như {round(feels) if feels is not None else '--'}°  •  "
                   f"Độ ẩm {round(hum) if hum is not None else '--'}%",
                   17, (173, 198, 224, 255))
        self._icon(d, 720, 306, cur_code if cur_code is not None else 2, 1.5,
                   night=current.get("is_day") == 0)

        highs = daily.get("temperature_2m_max") or []
        lows = daily.get("temperature_2m_min") or []
        rains = daily.get("precipitation_probability_max") or []
        codes = daily.get("weather_code") or []
        uvs = daily.get("uv_index_max") or []
        sums = daily.get("precipitation_sum") or []

        def first(seq):
            return _num(seq[0]) if seq else None

        wind, rain0, uv0, sum0 = (_num(current.get("wind_speed_10m")), first(rains),
                                  first(uvs), first(sums))
        # compact không có xác suất mưa: thay bằng độ che phủ mây thay vì hiện "--".
        has_pop = any(_num(v) is not None for v in rains)
        cloud = _num(current.get("cloud_cover"))
        second = (("KHẢ NĂNG MƯA", f"{round(rain0)}%" if rain0 is not None else "--") if has_pop
                  else ("ĐỘ CHE PHỦ MÂY", f"{round(cloud)}%" if cloud is not None else "--"))
        stats = [
            ("GIÓ", f"{round(wind)} km/h" if wind is not None else "--"),
            second,
            ("UV ƯỚC TÍNH" if daily.get("uv_estimated") else "CHỈ SỐ UV",
             f"{round(uv0, 1)}" if uv0 is not None else "--"),
            ("LƯỢNG MƯA", f"{round(sum0, 1)} mm" if sum0 is not None else "--"),
        ]
        for i, (label, value) in enumerate(stats):
            x = 930 + (i % 2) * 205
            y = 255 + (i // 2) * 88
            self._rounded(d, (x, y, x+180, y+68), 18, (40, 70, 105, 190), (112, 157, 196, 65), 1)
            self._text(d, (x+16, y+10), label, 13, (150, 184, 216, 255), max_width=150)
            self._text(d, (x+16, y+31), value, 23, (245, 249, 255, 255), bold=True, max_width=150)

        self._text(d, (72, 475), f"{days} NGÀY TỚI", 24, (239, 246, 255, 255), bold=True)
        dates = daily.get("time") or []
        # Bỏ hôm nay nếu API có ngày kế tiếp; hiển thị 4/5 ngày tới.
        start = 1 if len(dates) > 1 else 0
        indexes = list(range(start, min(start + days, len(dates))))
        card_w, gap, x0 = 244, 18, 64
        for pos, idx in enumerate(indexes):
            x = x0 + pos * (card_w + gap)
            self._rounded(d, (x, 520, x+card_w, 715), 25, (26, 49, 80, 225), (101, 145, 184, 80), 1)
            date = datetime.fromisoformat(dates[idx])
            self._text(d, (x+20, 540), f"{_vi_day(date)}  {date.strftime('%d/%m')}", 17,
                       (189, 216, 241, 255), bold=True)
            code = codes[idx] if idx < len(codes) else None
            self._icon(d, x+card_w//2, 602, code, .62)
            self._text(d, (x+20, 648), weather_label(code).upper(), 14,
                       (178, 203, 228, 255), max_width=card_w-40)
            hi = _num(highs[idx]) if idx < len(highs) else None
            lo = _num(lows[idx]) if idx < len(lows) else None
            rain = _num(rains[idx]) if idx < len(rains) else None
            self._text(d, (x+20, 674), f"{round(hi)}°" if hi is not None else "--",
                       24, (255, 255, 255, 255), bold=True)
            self._text(d, (x+91, 680), f"{round(lo)}°" if lo is not None else "--",
                       18, (157, 183, 211, 255))
            amount = _num(sums[idx]) if idx < len(sums) else None
            if rain is not None:
                rain_text = f"{round(rain)}%"
            elif amount is not None:
                rain_text = f"{round(amount, 1):g} mm"
            else:
                rain_text = "--"
            self._text(d, (x+card_w-18, 682), rain_text, 15, (111, 199, 255, 255), anchor="ra", bold=True)

        self._rounded(d, (64, 750, 1376, 964), 28, (23, 44, 73, 225), (100, 145, 185, 75), 1)
        self._text(d, (94, 773), "XU HƯỚNG NHIỆT ĐỘ", 19, (228, 240, 252, 255), bold=True)
        chart_x0, chart_x1, chart_top, chart_bottom = 130, 1300, 825, 925
        for j in range(4):
            yy = chart_top + j * 30
            d.line((chart_x0, yy, chart_x1, yy), fill=(116, 150, 185, 45), width=1)
        # Ghép cặp (cao, thấp) cùng chỉ số để nhãn ngày không bị lệch khi có giá trị null.
        pairs = []
        for i in indexes:
            hi = _num(highs[i]) if i < len(highs) else None
            lo = _num(lows[i]) if i < len(lows) else None
            if hi is not None and lo is not None:
                pairs.append((i, hi, lo))
        count = len(pairs)
        if count:
            xs = [chart_x0 + i*(chart_x1-chart_x0)/max(1, count-1) for i in range(count)]
            vals_hi = [p[1] for p in pairs]
            vals_lo = [p[2] for p in pairs]
            low_bound, high_bound = min(vals_lo)-2, max(vals_hi)+2

            def mapy(value):
                return chart_bottom - (value-low_bound) / max(1, high_bound-low_bound) * 92

            for values, color in ((vals_hi, (255, 190, 110, 255)),
                                  (vals_lo, (104, 194, 255, 255))):
                pts = [(xs[i], mapy(values[i])) for i in range(count)]
                if len(pts) > 1:
                    d.line(pts, fill=color, width=5, joint="curve")
                for (xx, yy), value in zip(pts, values):
                    d.ellipse((xx-6, yy-6, xx+6, yy+6), fill=color)
                    self._text(d, (xx, yy-23), f"{round(value)}°", 14,
                               (245, 249, 255, 255), anchor="ms", bold=True)
            for i, (idx, _, _) in enumerate(pairs):
                day = _vi_day(datetime.fromisoformat(dates[idx]))
                self._text(d, (xs[i], 936), day, 15, (167, 193, 220, 255), anchor="mm")
        self._text(d, (72, 990), "MET NORWAY (YR)  •  DỮ LIỆU DỰ BÁO", 14, (145, 174, 203, 255))
        output = io.BytesIO()
        image.save(output, "PNG", optimize=True)
        output.seek(0)
        return output


def _place_title(loc: dict[str, Any]) -> str:
    """Tên địa điểm để hiển thị: ưu tiên display_name của Nominatim."""
    return loc.get("display_name") or loc.get("name") or "Không rõ"


def _error_view(title: str, message: str) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView()
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(f"## {title}\n{message[:900]}")
    ))
    return view


class WeatherView(discord.ui.LayoutView):
    def __init__(self, owner_id: int, cog: "WeatherCog", payload: dict[str, Any], days: int = 5):
        super().__init__(timeout=240)
        self.owner_id = owner_id
        self.cog = cog
        self.payload = payload
        self.days = days
        self.message: discord.Message | None = None
        self._build()

    def _build(self):
        self.clear_items()
        selected, normal = discord.ButtonStyle.primary, discord.ButtonStyle.secondary
        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay(
                f"## Zenova · {_place_title(self.payload['location'])}\n"
                f"Dự báo thời tiết {self.days} ngày tới · MET Norway (Yr)"
            ),
            discord.ui.Separator(),
            # MediaGallery hiển thị ảnh trực tiếp trong tin nhắn (File sẽ hiện như tệp đính kèm).
            discord.ui.MediaGallery(discord.MediaGalleryItem(
                "attachment://weather.png",
                description=f"Dự báo thời tiết {_place_title(self.payload['location'])}"[:1000],
            )),
            discord.ui.Separator(),
            discord.ui.TextDisplay(
                "Chọn số ngày dự báo bên dưới. Hình ảnh được tạo từ dữ liệu API thời gian thực."
            ),
            discord.ui.ActionRow(
                # Nút đang chọn được tô nổi bật (bản gốc luôn cố định nút "5 ngày").
                WeatherButton("4 ngày", "days4", self, selected if self.days == 4 else normal),
                WeatherButton("5 ngày", "days5", self, selected if self.days == 5 else normal),
                WeatherButton("Làm mới", "refresh", self, discord.ButtonStyle.success),
            ),
            accent_colour=discord.Colour.from_rgb(55, 126, 190),
        ))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                view=_error_view("Không có quyền", "Bạn không phải người gọi lệnh thời tiết này."),
                ephemeral=True,
            )
            return False
        return True

    async def update(self, interaction: discord.Interaction, action: str):
        await interaction.response.defer()
        try:
            if action == "refresh":
                self.payload = await self.cog.api.forecast_at(self.payload["location"], force=True)
                await self.cog.renderer.ensure_itim(await self.cog.api.get_session())
            elif action == "days4":
                self.days = 4
            elif action == "days5":
                self.days = 5
            self._build()
            png = await asyncio.to_thread(self.cog.renderer.render, self.payload, self.days)
            file = discord.File(png, filename="weather.png")
            await interaction.edit_original_response(view=self, attachments=[file])
        except Exception as exc:
            log.exception("Không thể cập nhật thời tiết")
            msg = str(exc) if isinstance(exc, (WeatherError, aiohttp.ClientError)) else "Đã xảy ra lỗi không mong muốn."
            await interaction.edit_original_response(
                view=_error_view("Không thể cập nhật thời tiết", msg), attachments=[]
            )
            # Dừng view để on_timeout không ghi đè lại màn hình lỗi bằng view cũ (đã mất ảnh).
            self.stop()

    async def on_timeout(self):
        for item in self.walk_children():
            if isinstance(item, discord.ui.Button):
                item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass


class WeatherButton(discord.ui.Button):
    def __init__(self, label: str, action: str, parent: WeatherView, style: discord.ButtonStyle):
        super().__init__(label=label, style=style)
        self.action = action
        self.parent_view = parent

    async def callback(self, interaction: discord.Interaction):
        await self.parent_view.update(interaction, self.action)


class WeatherCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.api = WeatherAPI()
        self.renderer = WeatherRenderer()
        self.default_location = os.getenv("WEATHER_DEFAULT_LOCATION", "Ho Chi Minh City")

    async def cog_unload(self):
        await self.api.close()

    @staticmethod
    async def _show_error(ctx: commands.Context, status_message: discord.Message | None,
                          title: str, message: str):
        view = _error_view(title, message)
        try:
            if ctx.interaction:
                await ctx.interaction.edit_original_response(view=view, attachments=[])
            elif status_message:
                await status_message.edit(view=view, attachments=[])
            else:
                await ctx.send(view=view)
        except discord.HTTPException:
            log.exception("Không thể hiển thị thông báo lỗi")

    @commands.hybrid_command(
        name="weather",
        aliases=["wt", "thoitiet"],
        description="Xem thời tiết hiện tại và dự báo 4–5 ngày tới.",
    )
    @app_commands.describe(location="Tên địa điểm (mặc định: Hồ Chí Minh)")
    @commands.cooldown(1, 8, commands.BucketType.user)
    async def weather(self, ctx: commands.Context, *, location: str | None = None):
        place = (location or "").strip() or self.default_location
        status_message: discord.Message | None = None
        try:
            if ctx.interaction:
                await ctx.interaction.response.defer(thinking=True)
            else:
                status_view = discord.ui.LayoutView()
                status_view.add_item(discord.ui.Container(
                    discord.ui.TextDisplay(f"## Đang lấy dự báo thời tiết\nĐịa điểm: **{place}**")
                ))
                status_message = await ctx.send(view=status_view)

            payload = await self.api.forecast(place)
            await self.renderer.ensure_itim(await self.api.get_session())
            # Render chạy trong thread riêng để không chặn event loop của bot.
            png = await asyncio.to_thread(self.renderer.render, payload, 5)
            file = discord.File(png, filename="weather.png")
            view = WeatherView(ctx.author.id, self, payload, 5)

            if ctx.interaction:
                await ctx.interaction.edit_original_response(view=view, attachments=[file])
                view.message = await ctx.interaction.original_response()
            else:
                await status_message.edit(view=view, attachments=[file])
                view.message = status_message
        except WeatherError as exc:
            await self._show_error(ctx, status_message, "Không có dữ liệu", str(exc))
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            await self._show_error(ctx, status_message, "Lỗi thời tiết",
                                   f"Không thể kết nối MET Norway: {exc}")
        except Exception:
            # Bản gốc để lọt các lỗi khác ra weather_error, khiến tin nhắn
            # "Đang lấy dự báo..." bị treo mãi và lỗi thật không được ghi log.
            log.exception("Lỗi không mong muốn trong lệnh weather")
            await self._show_error(ctx, status_message, "Lỗi thời tiết",
                                   "Đã xảy ra lỗi không mong muốn. Vui lòng thử lại sau.")

    @weather.error
    async def weather_error(self, ctx: commands.Context, error: commands.CommandError):
        error = getattr(error, "original", error)
        if isinstance(error, commands.CommandOnCooldown):
            msg = f"Vui lòng đợi {error.retry_after:.1f} giây rồi thử lại."
        else:
            log.error("Lỗi lệnh weather", exc_info=error)
            msg = "Đã xảy ra lỗi khi chạy lệnh thời tiết."
        view = _error_view("Lỗi lệnh thời tiết", msg)
        if ctx.interaction and not ctx.interaction.response.is_done():
            await ctx.interaction.response.send_message(view=view, ephemeral=True)
        else:
            await ctx.send(view=view)


async def setup(bot: commands.Bot):
    await bot.add_cog(WeatherCog(bot))
