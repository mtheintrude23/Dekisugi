"""Danh mục vật phẩm (nguồn sự thật duy nhất cho giá / chỉ số — client không thể tự truyền)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .config import MAX_STACK, SELL_RATE


@dataclass(frozen=True)
class Item:
    id: str
    name: str
    emoji: str
    desc: str
    cat: str
    price: int
    rarity: int
    req: int
    slot: Optional[str] = None            # weapon / armor / accessory
    stats: dict = field(default_factory=dict)
    use: Optional[dict] = None
    stack: int = MAX_STACK                # 1 = không cộng dồn
    sell: int = 0
    daily: Optional[int] = None           # giới hạn dùng / ngày
    cd: int = 0                           # cooldown dùng (giây)
    event: Optional[str] = None
    buyable: bool = True

    @property
    def equippable(self) -> bool:
        return self.slot is not None

    @property
    def label(self) -> str:
        return f"{self.emoji} {self.name}"


CATEGORIES = [
    ("weapon", "Vũ khí", "⚔️"), ("armor", "Áo giáp", "🛡️"), ("accessory", "Phụ kiện", "💍"),
    ("pill", "Đan dược", "💊"), ("cultivation", "Vật phẩm tu luyện", "📿"),
    ("tribulation", "Chợ Thiên Kiếp", "⚡"),
    ("rare", "Vật phẩm hiếm", "💎"), ("event", "Vật phẩm sự kiện", "🎁"), ("material", "Nguyên liệu", "🪨"),
]
CAT_NAME = {k: n for k, n, _ in CATEGORIES}
CAT_EMOJI = {k: e for k, _, e in CATEGORIES}
SHOP_CATEGORIES = [c for c in CATEGORIES if c[0] != "material"]
SLOT_NAME = {"weapon": "Vũ khí", "armor": "Áo giáp", "accessory": "Phụ kiện"}

CATALOG: dict[str, Item] = {}


def nice(x: float) -> int:
    x = int(round(x))
    if x < 100:
        return x
    mag = 10 ** (len(str(x)) - 2)
    return int(round(x / mag) * mag)


SHOP_MIN_PRICE = 5_000
SHOP_MAX_PRICE = 500_000


def _add(**kw) -> Item:
    # Mọi vật phẩm mua được trong Shop có giá từ 5.000 đến 500.000.
    # Nguyên liệu buyable=False vẫn giữ nguyên giá bán/rơi đồ.
    if kw.get("buyable", True):
        kw["price"] = max(SHOP_MIN_PRICE, min(SHOP_MAX_PRICE, int(kw["price"])))

    it = Item(**kw)
    if it.id in CATALOG:
        raise ValueError(f"trùng item id {it.id}")
    if it.sell == 0 and it.cat != "material":
        it = Item(**{**kw, "sell": int(it.price * SELL_RATE)})
    CATALOG[it.id] = it
    return it


# ----------------------------------------------------------------------------------------------
# Vũ khí: ATK = 5 * 1.4^i, giá = 80 * 1.9^i (tăng dần, không thể "rẻ mà mạnh vô hạn")
# ----------------------------------------------------------------------------------------------
WEAPON_REQ = [1, 8, 16, 23, 31, 38, 45, 53, 60, 68, 75, 82, 90, 97, 105]
_WEAPONS = [
    ("kiem_go", "Kiếm Gỗ", "🪵", "Kiếm luyện tập của tân thủ.", {}),
    ("dao_sat", "Đao Sắt", "🔪", "Đao rèn từ sắt thô, bền và chắc tay.", {"def_r": 0.10}),
    ("kiem_huyen_thiet", "Kiếm Huyền Thiết", "🗡️", "Rèn từ huyền thiết, nặng tay và sắc lẹm.", {"crit": 0.03}),
    ("trong_kiem", "Trọng Kiếm", "⚔️", "Nặng như núi, uy lực lớn nhưng chậm chạp.", {"atk_m": 1.2, "spd": -2}),
    ("huyet_kiem", "Huyết Kiếm", "🩸", "Kiếm hút sinh lực kẻ địch.", {"lifesteal": 0.04}),
    ("linh_kiem", "Linh Kiếm", "✨", "Kiếm có linh tính, nhẹ và nhanh.", {"spd": 6, "dodge": 0.03}),
    ("ma_kiem", "Ma Kiếm", "😈", "Ma khí ngập tràn, tăng bạo kích.", {"crit": 0.06, "lifesteal": 0.02}),
    ("long_uyen_kiem", "Long Uyên Kiếm", "🐉", "Kiếm rồng nơi vực sâu, vừa công vừa thủ.", {"def_r": 0.25, "hp_r": 3}),
    ("thien_loi_kiem", "Thiên Lôi Kiếm", "⚡", "Dẫn lôi đình giáng thế.", {"crit": 0.08, "spd": 4}),
    ("than_binh", "Thần Binh", "🔱", "Binh khí do thần nhân rèn nên.", {"def_r": 0.20, "hp_r": 4, "crit": 0.04}),
    ("tien_kiem", "Tiên Kiếm", "🌟", "Kiếm của chân tiên, thanh thoát vô ngần.", {"dodge": 0.06, "spd": 8, "lifesteal": 0.03}),
    ("de_kiem", "Đế Kiếm", "👑", "Kiếm của bậc đế vương.", {"atk_m": 1.1, "crit": 0.08, "def_r": 0.25}),
    ("ba_thien_kiem", "Bá Thiên Kiếm", "🌩️", "Một kiếm bá thiên.", {"atk_m": 1.15, "crit": 0.10, "lifesteal": 0.05}),
    ("hon_don_than_kiem", "Hỗn Độn Thần Kiếm", "🌌", "Sinh ra từ hỗn độn sơ khai.", {"atk_m": 1.1, "crit": 0.10, "dodge": 0.06, "hp_r": 6}),
    ("vo_cuc_ba_khi_kiem", "Vô Cực Bá Khí Kiếm", "🌠", "Thanh kiếm tối thượng của Bá Khí Chi Chủ.",
     {"atk_m": 1.2, "crit": 0.12, "lifesteal": 0.06, "dodge": 0.05, "def_r": 0.30, "hp_r": 8}),
]
for _i, (_id, _n, _e, _d, _x) in enumerate(_WEAPONS):
    _atk = round(5 * 1.40 ** _i * _x.get("atk_m", 1.0))
    _st = {"atk": _atk}
    if "def_r" in _x:
        _st["def"] = round(_atk * _x["def_r"])
    if "hp_r" in _x:
        _st["hp"] = round(_atk * _x["hp_r"])
    for _k in ("crit", "dodge", "lifesteal", "spd"):
        if _k in _x:
            _st[_k] = _x[_k]
    _add(id=_id, name=_n, emoji=_e, desc=_d, cat="weapon", slot="weapon", stats=_st, stack=1,
         price=nice(80 * 1.9 ** _i), rarity=min(5, _i // 3 + (1 if _i == 14 else 0)), req=WEAPON_REQ[_i])

# ----------------------------------------------------------------------------------------------
# Áo giáp
# ----------------------------------------------------------------------------------------------
_ARMOR_REQ = [1, 10, 22, 34, 46, 58, 72, 88, 100]
_ARMORS = [
    ("ao_vai_tho", "Áo Vải Thô", "👕", "Áo vải dệt thô, che chắn sơ sài."),
    ("giap_da_thu", "Giáp Da Thú", "🧥", "Giáp làm từ da yêu thú."),
    ("giap_thiet_ho_than", "Giáp Thiết Hộ Thân", "🦺", "Giáp sắt chắc chắn."),
    ("huyen_thiet_chien_giap", "Huyền Thiết Chiến Giáp", "🛡️", "Chiến giáp rèn từ huyền thiết."),
    ("linh_van_giap", "Linh Văn Giáp", "🔰", "Khắc linh văn hộ thể."),
    ("long_lan_giap", "Long Lân Giáp", "🐲", "Giáp từ vảy rồng."),
    ("tien_y_vo_phung", "Tiên Y Vô Phùng", "🥋", "Tiên y nhẹ như mây, cứng như thép."),
    ("de_vuong_chien_giap", "Đế Vương Chiến Giáp", "👑", "Giáp của bậc đế vương."),
    ("hon_don_ba_khi_giap", "Hỗn Độn Bá Khí Giáp", "🌌", "Giáp tối thượng nhuốm bá khí hỗn độn."),
]
for _i, (_id, _n, _e, _d) in enumerate(_ARMORS):
    _add(id=_id, name=_n, emoji=_e, desc=_d, cat="armor", slot="armor", stack=1,
         stats={"def": round(4 * 1.5 ** _i), "hp": round(40 * 1.6 ** _i)},
         price=nice(70 * 2.6 ** _i), rarity=min(5, _i // 2 + (1 if _i == 8 else 0)), req=_ARMOR_REQ[_i])

# ----------------------------------------------------------------------------------------------
# Phụ kiện
# ----------------------------------------------------------------------------------------------
_ACCS = [
    ("vong_ho_than", "Vòng Hộ Thân", "📿", "Tăng sinh lực.", 5, lambda r: {"hp": r * 15, "def": round(r * 0.3)}),
    ("ngoc_boi_phong_linh", "Ngọc Bội Phong Linh", "🪬", "Tăng tốc độ và né tránh.", 18, lambda r: {"spd": round(r * 0.5), "dodge": 0.04}),
    ("nhan_bao_kich", "Nhẫn Bạo Kích", "💍", "Tăng công và bạo kích.", 30, lambda r: {"atk": round(r * 1.2), "crit": 0.05}),
    ("day_chuyen_huyet_ma", "Dây Chuyền Huyết Ma", "🧿", "Hút máu khi tấn công.", 50, lambda r: {"hp": r * 12, "lifesteal": 0.04}),
    ("phu_an_tinh_than", "Phù Ấn Tinh Thần", "🔮", "Tăng phòng thủ và né tránh.", 70, lambda r: {"def": round(r * 0.8), "dodge": 0.05}),
    ("ba_khi_an", "Bá Khí Ấn", "🌠", "Ấn tín của Bá Khí, tăng toàn diện.", 95,
     lambda r: {"atk": round(r * 1.2), "def": round(r * 0.6), "hp": r * 12, "crit": 0.05}),
]
for _i, (_id, _n, _e, _d, _r, _f) in enumerate(_ACCS):
    _add(id=_id, name=_n, emoji=_e, desc=_d, cat="accessory", slot="accessory", stack=1, stats=_f(_r),
         price=nice(100 + _r ** 2 * 12), rarity=min(5, 1 + _i), req=_r)

# ----------------------------------------------------------------------------------------------
# Đan dược
# ----------------------------------------------------------------------------------------------
def _pill(id, name, emoji, desc, price, req, use, daily=None, cd=5, rarity=0, cat="pill"):
    _add(id=id, name=name, emoji=emoji, desc=desc, cat=cat, price=price, rarity=rarity, req=req,
         use=use, daily=daily, cd=cd)


_pill("hoi_huyet_dan", "Hồi Huyết Đan", "🩹", "Hồi 30% sinh lực tối đa.", 80, 1, {"heal_pct": 0.30}, None)
_pill("dai_hoi_huyet_dan", "Đại Hồi Huyết Đan", "❤️‍🩹", "Hồi 60% sinh lực tối đa.", 600, 22, {"heal_pct": 0.60}, None, rarity=1)
_pill("cuu_chuyen_hoan_hon_dan", "Cửu Chuyển Hoàn Hồn Đan", "💖", "Hồi toàn bộ sinh lực.", 4000, 60, {"heal_pct": 1.0}, 30, rarity=3)
_pill("hoi_linh_dan", "Hồi Linh Đan", "🔹", "Hồi 50% linh lực tối đa.", 120, 1, {"qi_pct": 0.5}, None)
_pill("dai_hoi_linh_dan", "Đại Hồi Linh Đan", "🔷", "Hồi toàn bộ linh lực.", 1500, 31, {"qi_pct": 1.0}, None, rarity=2)
_pill("cuong_bao_dan", "Cuồng Bạo Đan", "🔥", "+20% ATK trong 30 phút.", 800, 10,
      {"buff": "atk", "value": 0.20, "secs": 1800}, 10, rarity=1)
_pill("kim_cang_dan", "Kim Cang Đan", "🪨", "+20% DEF trong 30 phút.", 800, 10,
      {"buff": "def", "value": 0.20, "secs": 1800}, 10, rarity=1)

# Vật phẩm tu luyện
_pill("tu_khi_dan", "Tụ Khí Đan", "🌀", "+50% EXP tu luyện trong 1 giờ.", 600, 1,
      {"buff": "exp", "value": 0.5, "secs": 3600}, 5, cat="cultivation")
_pill("ngo_dao_dan", "Ngộ Đạo Đan", "🧘", "+100% EXP tu luyện trong 2 giờ.", 6000, 31,
      {"buff": "exp", "value": 1.0, "secs": 7200}, 3, rarity=2, cat="cultivation")
_pill("thien_dia_tu_khi_dan", "Thiên Địa Tụ Khí Đan", "🌌", "+150% EXP tu luyện trong 3 giờ.", 50000, 67,
      {"buff": "exp", "value": 1.5, "secs": 10800}, 2, rarity=4, cat="cultivation")
_pill("dot_pha_dan", "Đột Phá Đan", "⚗️", "+15% tỉ lệ đột phá lần tới (hiệu lực 24 giờ).", 1500, 4,
      {"buff": "break", "value": 0.15, "secs": 86400}, 3, rarity=1, cat="cultivation")
_pill("dai_dot_pha_dan", "Đại Đột Phá Đan", "🧪", "+25% tỉ lệ đột phá lần tới (hiệu lực 24 giờ).", 20000, 31,
      {"buff": "break", "value": 0.25, "secs": 86400}, 3, rarity=3, cat="cultivation")
_pill("thien_dia_dot_pha_dan", "Thiên Địa Đột Phá Đan", "🏺", "+35% tỉ lệ đột phá lần tới (hiệu lực 24 giờ).", 150000, 67,
      {"buff": "break", "value": 0.35, "secs": 86400}, 2, rarity=4, cat="cultivation")
_pill("ho_dao_phu", "Hộ Đạo Phù", "📜", "Bảo vệ khi đột phá: thất bại không mất EXP/HP (hiệu lực 48 giờ).", 2500, 4,
      {"buff": "protect", "value": 1, "secs": 172800}, 3, rarity=2, cat="cultivation")

# ----------------------------------------------------------------------------------------------
# V2 — Chợ Thiên Kiếp: pháp bảo / đan dược hỗ trợ vượt kiếp, tiêu hao khi vượt kiếp
# ----------------------------------------------------------------------------------------------
_add(id="phap_bao_ho_the", name="Pháp Bảo Hộ Thể", emoji="🪭",
     desc="Vượt Kiếp: giảm 15% sát thương mỗi sóng lôi kiếp (tiêu hao khi bắt đầu kiếp).",
     cat="tribulation", price=15000, rarity=1, req=8)
_add(id="huyen_vu_linh_khi", name="Huyền Vũ Lĩnh Khí", emoji="🐢",
     desc="Vượt Kiếp: giảm 25% sát thương mỗi sóng lôi kiếp (tiêu hao khi bắt đầu kiếp).",
     cat="tribulation", price=40000, rarity=2, req=30)
_add(id="tu_tien_ky", name="Tử Tiên Kỳ", emoji="🚩",
     desc="Vượt Kiếp: giảm 35% sát thương mỗi sóng lôi kiếp — kỳ cờ của bậc tấn tiên (tiêu hao khi bắt đầu kiếp).",
     cat="tribulation", price=120000, rarity=4, req=80)
_add(id="hoi_nguyen_dan", name="Hồi Nguyên Đan", emoji="✴️",
     desc="Vượt Kiếp: dùng giữa kiếp, hồi 35% HP tối đa (bấm nút Đan trong lôi kiếp).",
     cat="tribulation", price=8000, rarity=1, req=8)
_add(id="cuu_chuyen_ho_kiep_dan", name="Cửu Chuyển Hộ Kiếp Đan", emoji="🌟",
     desc="Vượt Kiếp: dùng giữa kiếp, hồi 75% HP tối đa (bấm nút Đan trong lôi kiếp).",
     cat="tribulation", price=35000, rarity=3, req=40)
_add(id="bua_ho_menh", name="Bùa Hộ Mệnh", emoji="🎴",
     desc="Vượt Kiếp: khi HP về 0 sẽ tự kích hoạt — sống sót với 30% HP (mỗi kiếp tối đa 1 lá tự kích hoạt).",
     cat="tribulation", price=60000, rarity=3, req=15)
_add(id="kiep_van_tinh", name="Kiếp Vân Tinh", emoji="💫",
     desc="Tinh hoa còn lại sau lôi kiếp, tụ lại thành hạt. Vật phẩm hiếm — bán được giá cao.",
     cat="tribulation", price=60000, sell=60000, rarity=4, req=1, buyable=False)

# V2 — vật phẩm nuôi Linh Thú & Bế Quan
_add(id="linh_qua", name="Linh Quả", emoji="🍎",
     desc="Bồi dưỡng Linh Thú: +25 EXP thú mỗi quả (dùng trong panel Linh Thú).",
     cat="tribulation", price=3000, rarity=1, req=10)
_add(id="tien_lo", name="Tiên Lộ", emoji="🍀",
     desc="Tiến hóa Linh Thú: cần thú đạt cấp 10, tiến hóa tăng 1 sao (kỹ năng mạnh hơn 1.5x).",
     cat="tribulation", price=50000, rarity=3, req=30)
_add(id="ngung_than_huong", name="Ngưng Thần Hương", emoji="🕯️",
     desc="Bế Quan: đốt 1 nén để nhân đôi EXP nhận được (chọn khi bắt đầu bế quan).",
     cat="tribulation", price=6000, rarity=1, req=5)

# Vật phẩm hiếm: dùng 1 lần duy nhất (vĩnh viễn), và rương ngẫu nhiên
_add(id="thien_menh_thach", name="Thiên Mệnh Thạch", emoji="💠", desc="Dùng 1 lần: vĩnh viễn +3% ATK.", cat="rare",
     price=150000, rarity=4, req=50, use={"perm": {"atk": 0.03}}, stack=1)
_add(id="cuu_thien_linh_can", name="Cửu Thiên Linh Căn", emoji="🌿", desc="Dùng 1 lần: vĩnh viễn +5% HP.", cat="rare",
     price=300000, rarity=4, req=70, use={"perm": {"hp": 0.05}}, stack=1)
_add(id="hon_don_dao_qua", name="Hỗn Độn Đạo Quả", emoji="🍎", desc="Dùng 1 lần: vĩnh viễn +4% DEF và +2% ATK.", cat="rare",
     price=800000, rarity=5, req=90, use={"perm": {"def": 0.04, "atk": 0.02}}, stack=1)
_add(id="ruong_dong", name="Rương Đồng", emoji="📦", desc="Mở ra vật phẩm/tiền ngẫu nhiên.", cat="rare",
     price=400, rarity=1, req=1, use={"chest": "ruong_dong"}, daily=20, cd=2)
_add(id="ruong_bac", name="Rương Bạc", emoji="🎁", desc="Mở ra vật phẩm/tiền ngẫu nhiên (giá trị cao hơn).", cat="rare",
     price=2400, rarity=2, req=22, use={"chest": "ruong_bac"}, daily=20, cd=2)
_add(id="ruong_vang", name="Rương Vàng", emoji="🏆", desc="Mở ra vật phẩm/tiền ngẫu nhiên (giá trị lớn).", cat="rare",
     price=14000, rarity=3, req=55, use={"chest": "ruong_vang"}, daily=20, cd=2)

# Vật phẩm sự kiện (chỉ mua được khi admin mở sự kiện 'festival')
_add(id="den_long_ba_khi", name="Đèn Lồng Bá Khí", emoji="🏮", desc="Sự kiện: +100% EXP tu luyện trong 1 giờ.", cat="event",
     price=2000, rarity=2, req=1, use={"buff": "exp", "value": 1.0, "secs": 3600}, daily=3, event="festival", cd=5)
_add(id="hop_qua_ba_khi", name="Hộp Quà Bá Khí", emoji="🎊", desc="Sự kiện: mở ra phần thưởng ngẫu nhiên.", cat="event",
     price=5000, rarity=3, req=1, use={"chest": "hop_qua"}, daily=5, event="festival", cd=2)

# Trang bị bổ sung cho các cảnh giới cấp cao (tới cấp 444)
_EXTRA_WEAPONS = [
    ("bach_hong_kiem", "Bạch Hồng Kiếm", "🌈", "Kiếm quang xuyên mây, gia tăng bạo kích.", {"crit": 0.08, "spd": 5}),
    ("am_nguyet_dao", "Ám Nguyệt Đao", "🌙", "Đao khí âm hàn, tăng sát thương và hút máu.", {"atk_m": 1.12, "lifesteal": 0.04}),
    ("that_tinh_kiem", "Thất Tinh Kiếm", "⭐", "Kiếm trận thất tinh tăng công và né tránh.", {"crit": 0.07, "dodge": 0.06}),
    ("cuu_tieu_thuong", "Cửu Tiêu Thương", "🔱", "Trường thương phá thiên, tốc độ vượt trội.", {"atk_m": 1.15, "spd": 8}),
    ("huyet_nguc_phu", "Huyết Ngục Phủ", "🪓", "Cự phủ mang huyết sát, uy lực kinh người.", {"atk_m": 1.25, "crit": 0.06}),
    ("thanh_long_kich", "Thanh Long Kích", "🐉", "Thần binh long tộc cân bằng công thủ.", {"atk_m": 1.15, "def_r": 0.22, "hp_r": 5}),
    ("thien_phat_than_kiem", "Thiên Phạt Thần Kiếm", "⚡", "Lôi phạt hội tụ trên lưỡi kiếm.", {"atk_m": 1.2, "crit": 0.10, "spd": 6}),
    ("ma_than_chien_phu", "Ma Thần Chiến Phủ", "👹", "Chiến phủ của ma thần cổ đại.", {"atk_m": 1.3, "lifesteal": 0.05}),
    ("van_dao_than_binh", "Vạn Đạo Thần Binh", "☯️", "Hội tụ vạn đạo, tăng nhiều chỉ số.", {"atk_m": 1.2, "crit": 0.09, "dodge": 0.05, "def_r": 0.2}),
    ("hon_don_truong_mau", "Hỗn Độn Trường Mâu", "🌀", "Mũi mâu xé rách hỗn độn.", {"atk_m": 1.3, "crit": 0.11, "spd": 5}),
    ("sang_the_than_kiem", "Sáng Thế Thần Kiếm", "🌅", "Thần kiếm khai mở vạn giới.", {"atk_m": 1.3, "crit": 0.12, "lifesteal": 0.05, "hp_r": 6}),
    ("toi_thuong_ba_khi_de_binh", "Tối Thượng Bá Khí Đế Binh", "👑", "Đế binh tối cao chỉ Bá Khí Chi Chủ mới xứng đáng sử dụng.", {"atk_m": 1.35, "crit": 0.13, "lifesteal": 0.06, "dodge": 0.06, "def_r": 0.25, "hp_r": 8}),
]
for _i, (_id, _n, _e, _d, _x) in enumerate(_EXTRA_WEAPONS):
    _atk = round(5 * 1.40 ** (len(_WEAPONS) + _i) * _x.get("atk_m", 1.0))
    _st = {"atk": _atk}
    if "def_r" in _x: _st["def"] = round(_atk * _x["def_r"])
    if "hp_r" in _x: _st["hp"] = round(_atk * _x["hp_r"])
    for _k in ("crit", "dodge", "lifesteal", "spd"):
        if _k in _x: _st[_k] = _x[_k]
    _add(id=_id, name=_n, emoji=_e, desc=_d, cat="weapon", slot="weapon", stats=_st, stack=1,
         price=nice(80 * 1.9 ** (len(_WEAPONS) + _i)), rarity=min(5, 3 + _i // 2), req=min(444, 115 + _i * 28))

_EXTRA_ARMORS = [
    ("bach_ngoc_than_giap", "Bạch Ngọc Thần Giáp", "🤍", "Thần giáp bạch ngọc bảo vệ kinh mạch."),
    ("huyet_ma_chien_giap", "Huyết Ma Chiến Giáp", "🩸", "Chiến giáp hấp thu sát khí."),
    ("thien_lôi_bao_y", "Thiên Lôi Bảo Y", "⚡", "Bảo y kháng lôi kiếp."),
    ("van_long_than_giap", "Vạn Long Thần Giáp", "🐲", "Vảy vạn long kết thành thần giáp."),
    ("tien_de_bao_giap", "Tiên Đế Bảo Giáp", "👑", "Giáp trụ của Tiên Đế."),
    ("hon_don_bat_hoai_giap", "Hỗn Độn Bất Hoại Giáp", "🌀", "Thân giáp bất hoại giữa hỗn độn."),
    ("sang_the_than_y", "Sáng Thế Thần Y", "🌅", "Thần y được dệt từ ánh sáng khai thiên."),
    ("vo_thuong_ba_khi_giap", "Vô Thượng Bá Khí Giáp", "🌠", "Bá khí hộ thể áp chế vạn địch."),
]
for _i, (_id, _n, _e, _d) in enumerate(_EXTRA_ARMORS):
    _j = len(_ARMORS) + _i
    _add(id=_id, name=_n, emoji=_e, desc=_d, cat="armor", slot="armor", stack=1,
         stats={"def": round(4 * 1.5 ** _j), "hp": round(40 * 1.6 ** _j)},
         price=nice(70 * 2.6 ** _j), rarity=min(5, 3 + _i // 2), req=min(444, 112 + _i * 40))

_EXTRA_ACCS = [
    ("ngoc_tam_ba_khi", "Ngọc Tâm Bá Khí", "💠", "Ngọc tâm gia tăng sinh lực và sức mạnh.", {"atk": 60, "hp": 900, "crit": 0.04}),
    ("long_hon_chau", "Long Hồn Châu", "🔮", "Châu chứa long hồn cổ đại.", {"atk": 90, "def": 45, "hp": 1200}),
    ("hon_don_gioi_chi", "Hỗn Độn Giới Chỉ", "💍", "Nhẫn không gian mang sức mạnh hỗn độn.", {"atk": 120, "dodge": 0.06, "lifesteal": 0.04}),
    ("thien_menh_de_an", "Thiên Mệnh Đế Ấn", "👑", "Đế ấn trấn áp khí vận.", {"atk": 160, "def": 80, "crit": 0.08}),
    ("van_dao_phu", "Vạn Đạo Phù", "📜", "Phù văn vạn đạo bảo vệ chủ nhân.", {"def": 130, "hp": 1800, "dodge": 0.07}),
    ("ba_khi_than_cot", "Bá Khí Thần Cốt", "🦴", "Thần cốt rèn luyện thân thể Bá Khí.", {"atk": 200, "def": 100, "hp": 2500, "lifesteal": 0.05}),
]
for _i, (_id, _n, _e, _d, _st) in enumerate(_EXTRA_ACCS):
    _add(id=_id, name=_n, emoji=_e, desc=_d, cat="accessory", slot="accessory", stack=1, stats=_st,
         price=nice(180_000 + _i * 90_000), rarity=min(5, 3 + _i // 2), req=min(444, 120 + _i * 55))

# Đan dược bổ sung: hồi phục, tăng chỉ số và hỗ trợ đột phá cảnh giới cao.
_pill("thien_nguyen_hoi_huyet_dan", "Thiên Nguyên Hồi Huyết Đan", "💗", "Hồi 100% sinh lực tối đa.", 18000, 90, {"heal_pct": 1.0}, 15, rarity=3)
_pill("bat_chuyen_linh_dan", "Bát Chuyển Linh Đan", "🔷", "Hồi 50% linh lực tối đa.", 12000, 80, {"qi_pct": 0.5}, 20, rarity=3)
_pill("hon_don_linh_dan", "Hỗn Độn Linh Đan", "🌀", "Hồi toàn bộ linh lực tối đa.", 80000, 180, {"qi_pct": 1.0}, 10, rarity=4)
_pill("ba_khi_bao_the_dan", "Bá Khí Bạo Thể Đan", "🔥", "+35% ATK trong 30 phút.", 45000, 150, {"buff": "atk", "value": 0.35, "secs": 1800}, 5, rarity=4)
_pill("kim_than_hodan", "Kim Thân Hộ Đan", "🛡️", "+35% DEF trong 30 phút.", 45000, 150, {"buff": "def", "value": 0.35, "secs": 1800}, 5, rarity=4)
_pill("van_dao_ngo_dao_dan", "Vạn Đạo Ngộ Đạo Đan", "☯️", "+200% EXP tu luyện trong 2 giờ.", 120000, 220, {"buff": "exp", "value": 2.0, "secs": 7200}, 2, rarity=5, cat="cultivation")
_pill("ba_khi_dot_pha_dan", "Bá Khí Đột Phá Đan", "🌠", "+40% tỉ lệ đột phá lần tới (hiệu lực 24 giờ).", 180000, 250, {"buff": "break", "value": 0.40, "secs": 86400}, 2, rarity=5, cat="cultivation")
_pill("vo_thuong_ho_dao_phu", "Vô Thượng Hộ Đạo Phù", "📜", "Bảo vệ khi đột phá: thất bại không mất EXP/HP.", 90000, 200, {"buff": "protect", "value": 1, "secs": 172800}, 3, rarity=5, cat="cultivation")
_pill("than_toc_dan", "Thần Tốc Đan", "💨", "+15 SPD trong 30 phút.", 22000, 100, {"buff": "spd", "value": 15, "secs": 1800}, 5, rarity=3)
_pill("bat_tu_dan", "Bất Tử Đan", "✨", "Hồi 70% sinh lực và 70% linh lực.", 60000, 160, {"heal_pct": 0.70, "qi_pct": 0.70}, 5, rarity=4)
_pill("thien_menh_than_dan", "Thiên Mệnh Thần Đan", "💎", "Dùng một lần: vĩnh viễn +5% ATK và +5% DEF.", 450000, 280, {"perm": {"atk": 0.05, "def": 0.05}}, 1, rarity=5)

# Bảo vật hiếm bổ sung.
_add(id="ba_khi_chi_tam", name="Bá Khí Chi Tâm", emoji="❤️‍🔥", desc="Dùng một lần: vĩnh viễn +5% ATK.", cat="rare", price=350000, rarity=5, req=180, use={"perm": {"atk": 0.05}}, stack=1)
_add(id="hon_don_than_cach", name="Hỗn Độn Thần Cách", emoji="🌌", desc="Dùng một lần: vĩnh viễn +5% HP và +3% DEF.", cat="rare", price=500000, rarity=5, req=240, use={"perm": {"hp": 0.05, "def": 0.03}}, stack=1)
_add(id="ruong_ba_khi", name="Rương Bá Khí", emoji="🌠", desc="Rương cao cấp chứa tiền và bảo vật hiếm.", cat="rare", price=250000, rarity=5, req=180, use={"chest": "ruong_ba_khi"}, daily=10, cd=2)

# Nguyên liệu (rơi từ quái, bán hoặc chế tạo)
for _id, _n, _e, _v in [("linh_thao", "Linh Thảo", "🌱", 25), ("yeu_dan", "Yêu Đan", "🔴", 50),
                        ("huyen_thiet_khoang", "Huyền Thiết Khoáng", "⛏️", 120), ("long_lan", "Long Lân", "🐲", 300),
                        ("loi_tinh", "Lôi Tinh", "⚡", 700), ("tien_tinh", "Tiên Tinh", "💎", 1600),
                        ("de_tinh", "Đế Tinh", "👑", 3600), ("hon_don_tinh", "Hỗn Độn Tinh Hoa", "🌌", 8000),
                         ("ba_khi_tinh_thach", "Bá Khí Tinh Thạch", "🌠", 12000), ("thien_menh_ngoc", "Thiên Mệnh Ngọc", "💠", 18000),
                         ("than_long_huyet", "Thần Long Huyết", "🩸", 25000), ("hon_don_co_tinh", "Hỗn Độn Cổ Tinh", "🌀", 40000)]:
    _add(id=_id, name=_n, emoji=_e, desc="Nguyên liệu chế tạo, có thể bán.", cat="material", price=_v, sell=_v,
         rarity=min(5, sum(_v >= threshold for threshold in [50, 300, 1600, 8000, 25000])), req=1, buyable=False)

# Công thức chế tạo: item -> {nguyên liệu: số lượng}
RECIPES = {
    "hoi_huyet_dan": {"linh_thao": 2},
    "dot_pha_dan": {"linh_thao": 4, "yeu_dan": 2},
    "ho_dao_phu": {"huyen_thiet_khoang": 3, "yeu_dan": 2},
    "dai_dot_pha_dan": {"long_lan": 2, "loi_tinh": 2, "yeu_dan": 5},
    "hon_don_linh_dan": {"hon_don_tinh": 3, "ba_khi_tinh_thach": 2},
    "ba_khi_dot_pha_dan": {"ba_khi_tinh_thach": 4, "thien_menh_ngoc": 2},
    "vo_thuong_ho_dao_phu": {"thien_menh_ngoc": 3, "than_long_huyet": 2},
}

# Bảng rương: (trọng số, "money", min, max) | (trọng số, "item", item_id, min, max)
CHESTS = {
    "ruong_dong": [(40, "money", 150, 350), (25, "item", "linh_thao", 2, 4), (15, "item", "hoi_huyet_dan", 1, 1),
                   (12, "item", "yeu_dan", 1, 1), (6, "item", "tu_khi_dan", 1, 1), (2, "item", "dot_pha_dan", 1, 1)],
    "ruong_bac": [(40, "money", 900, 2000), (22, "item", "yeu_dan", 2, 4), (15, "item", "huyen_thiet_khoang", 1, 3),
                  (12, "item", "dai_hoi_huyet_dan", 1, 1), (8, "item", "tu_khi_dan", 1, 2), (3, "item", "dot_pha_dan", 1, 1)],
    "ruong_vang": [(40, "money", 5000, 12000), (20, "item", "long_lan", 1, 3), (15, "item", "loi_tinh", 1, 2),
                   (12, "item", "ngo_dao_dan", 1, 1), (8, "item", "dai_hoi_linh_dan", 1, 2), (4, "item", "dot_pha_dan", 1, 2),
                   (1, "item", "dai_dot_pha_dan", 1, 1)],
    "hop_qua": [(40, "money", 1500, 4500), (25, "item", "tu_khi_dan", 1, 2), (20, "item", "hoi_huyet_dan", 2, 4),
                (10, "item", "dot_pha_dan", 1, 1), (5, "item", "ho_dao_phu", 1, 1)],
}
CHESTS["ruong_ba_khi"] = [(35, "money", 50000, 120000), (20, "item", "ba_khi_tinh_thach", 2, 5),
                           (15, "item", "hon_don_tinh", 2, 4), (12, "item", "hon_don_linh_dan", 1, 2),
                           (10, "item", "ba_khi_chi_tam", 1, 1), (8, "item", "ba_khi_dot_pha_dan", 1, 1)]
CHEST_ITEM_PRICE = {"ruong_dong": 400, "ruong_bac": 2400, "ruong_vang": 14000, "hop_qua": 5000, "ruong_ba_khi": 250000}

# kiểm tra tham chiếu
for _c, _rows in CHESTS.items():
    for _r in _rows:
        if _r[1] == "item":
            assert _r[2] in CATALOG, _r
for _k, _r in RECIPES.items():
    assert _k in CATALOG and all(m in CATALOG for m in _r)


def get(item_id: str) -> Optional[Item]:
    return CATALOG.get(item_id)


def stat_text(stats: dict) -> str:
    names = [("atk", "ATK", False), ("def", "DEF", False), ("hp", "HP", False), ("spd", "SPD", False),
             ("crit", "Bạo kích", True), ("dodge", "Né", True), ("lifesteal", "Hút máu", True)]
    parts = []
    for k, label, pct in names:
        v = stats.get(k)
        if v:
            parts.append(f"{label} {v * 100:+.0f}%" if pct else f"{label} {v:+d}")
    return " • ".join(parts) or "—"


def short_info(it: Item) -> str:
    if it.stats:
        return stat_text(it.stats)
    return it.desc
