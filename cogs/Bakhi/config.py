"""Cấu hình & công thức cân bằng của Luyện Bá Khí. Muốn chỉnh game chỉ cần sửa số ở file này."""
from __future__ import annotations

import os
from datetime import timedelta, timezone

try:  # tôn trọng ECONOMY_DB mà wallet.py đang dùng
    from wallet import DB_PATH as ECONOMY_DB
except Exception:  # pragma: no cover
    ECONOMY_DB = os.getenv("ECONOMY_DB", "economy.db")

# DB của game nằm cạnh DB tiền (khác file để tránh khoá lẫn nhau). Có thể đổi bằng biến môi trường BAKHI_DB.
GAME_DB = os.getenv("BAKHI_DB") or os.path.join(os.path.dirname(os.path.abspath(ECONOMY_DB)), "bakhi.db")

VN = timezone(timedelta(hours=7))
MONEY = "<:Money:1555101675985834054>"
MAX_MONEY_OP = 10 ** 12          # trần cho một giao dịch tiền (chống tràn số / lỗi logic)
MAX_STACK = 99                   # tối đa mỗi loại vật phẩm tiêu hao trong túi

# ----------------------------------------------------------------------------------------------
# Cảnh giới
# ----------------------------------------------------------------------------------------------
REALM_NAMES = [
    "Phàm Nhân",
    "Luyện Khí",
    "Trúc Cơ",
    "Kim Đan",
    "Nguyên Anh",
    "Hóa Thần",
    "Luyện Hư",
    "Hợp Thể",
    "Đại Thừa",
    "Độ Kiếp",
    "Chân Tiên",
    "Thiên Tiên",
    "Kim Tiên",
    "Thái Ất Kim Tiên",
    "Đại La Kim Tiên",
    "Tiên Vương",
    "Tiên Hoàng",
    "Tiên Đế",
    "Đạo Tôn",
    "Đạo Quân",
    "Đạo Đế",
    "Hỗn Nguyên",
    "Hỗn Độn Chúa Tể",
    "Vạn Cổ Chí Tôn",
    "Bá Khí Sơ Thành",
    "Bá Khí Tiểu Thành",
    "Bá Khí Đại Thành",
    "Bá Khí Viên Mãn",
    "Bá Khí Chúa Tể",
    "Bá Khí Chi Chủ",
    "Bá Khí Vương Giả",
    "Bá Khí Hoàng Giả",
    "Bá Khí Đế Tôn",
    "Bá Khí Thánh Nhân",
    "Bá Khí Thánh Vương",
    "Bá Khí Thánh Đế",
    "Bá Khí Thiên Tôn",
    "Bá Khí Thần Chủ",
    "Bá Khí Thần Đế",
    "Bá Khí Đạo Chủ",
    "Bá Khí Đạo Tổ",
    "Bá Khí Chí Thánh",
    "Bá Khí Chí Tôn",
    "Bá Khí Vô Thượng",
    "Bá Khí Bất Diệt",
    "Bá Khí Vĩnh Hằng",
    "Bá Khí Khai Thiên",
    "Bá Khí Sáng Thế",
    "Bá Khí Siêu Thoát",
    "Bá Khí Tối Thượng",
    "Hư Không Chi Cảnh",
    "Không Gian Chúa Tể",
    "Thời Gian Chúa Tể",
    "Luân Hồi Chúa Tể",
    "Nhân Quả Đạo Chủ",
    "Vận Mệnh Đạo Chủ",
    "Tinh Hà Đế Quân",
    "Vũ Trụ Đế Quân",
    "Vạn Giới Chi Vương",
    "Chư Thiên Chí Tôn",
    "Hỗn Độn Đạo Tổ",
    "Hồng Mông Đạo Tổ",
    "Thái Sơ Chân Chủ",
    "Thái Cổ Thần Hoàng",
    "Thượng Cổ Thánh Đế",
    "Vô Cực Đạo Quân",
    "Vô Lượng Thiên Tôn",
    "Vĩnh Sinh Chân Tổ",
    "Bất Hủ Thần Đế",
    "Bất Diệt Đạo Tôn",
    "Siêu Phàm Thánh Chủ",
    "Tạo Hóa Thần Chủ",
    "Khai Nguyên Đạo Đế",
    "Diễn Sinh Chúa Tể",
    "Nguyên Sơ Chi Vương",
    "Chí Cao Thần Vương",
    "Thần Khư Chi Chủ",
    "Thiên Khung Đế Tôn",
    "Tinh Thần Đạo Tổ",
    "Thần Ma Chí Tôn",
    "Vạn Đạo Chi Chủ",
    "Đại Đạo Chưởng Khống",
    "Thiên Đạo Hóa Thân",
    "Đạo Ngoại Chi Cảnh",
    "Vô Thượng Đạo Tổ",
    "Hỗn Nguyên Vô Cực",
    "Hồng Mông Chí Cao",
    "Vạn Tượng Sáng Thế",
    "Chư Giới Sáng Thế Chủ",
    "Vũ Trụ Khởi Nguyên",
    "Vạn Vật Quy Nhất",
    "Bất Tận Thần Cảnh",
    "Vĩnh Hằng Đạo Chủ",
    "Siêu Thoát Đạo Tổ",
    "Cực Đạo Chân Thần",
    "Tối Sơ Chi Thần",
    "Nguyên Điểm Chúa Tể",
    "Vô Hạn Sáng Thế Thần",
    "Toàn Tri Toàn Năng",
    "Ngoại Đạo Chi Chủ",
    "Chung Cực Chưởng Khống Giả",
]

REALM_EMOJI = [
    "🧑", "🌱", "🏛️", "🔮", "👶",
    "✨", "🌀", "🔱", "🌌", "⚡",
    "☁️", "🌤️", "💎", "🌟", "🌠",
    "👑", "🔥", "💫", "📜", "🗡️",
    "🌑", "🪐", "♾️", "🌌", "💠",
    "🔷", "🔹", "🔶", "👁️", "🌠",
    "⚔️", "🛡️", "👑", "🙏", "🌈",
    "💥", "☀️", "🌌", "🔥", "🌀",
    "📿", "🌟", "💫", "♾️", "💎",
    "🌠", "🌍", "🌌", "🚀", "👑",
    "🕳️", "🌀", "⏳", "♻️", "⚖️", "🔮", "🌌", "🌠", "🌐", "👑",
    "☯️", "🌌", "🌅", "🐉", "🏯", "♾️", "✨", "🌳", "💠", "🛡️",
    "⚡", "🌟", "🔥", "🌱", "🪐", "🌌", "💫", "☀️", "🌙", "💎",
    "🌈", "🔱", "🗝️", "📜", "🌠", "🌍", "🌌", "🚀", "👁️", "♾️",
    "🌀", "🔷", "💥", "🌌", "👑", "🌟", "🪐", "✨", "☯️", "💫", "🌌"
]

# Phàm Nhân giữ 3 cấp mở đầu; Luyện Khí dùng hệ thống tầng.
# Các cảnh giới còn lại dùng 8 giai đoạn tu luyện.
REALM_STAGES = [3, 9] + [8] * (len(REALM_NAMES) - 2)

STAGE_NAMES = [
    "Hậu Kỳ",
    "Trung Kỳ",
    "Viên Mãn",
    "Đại Viên Mãn",
    "Đỉnh Phong Hậu Kỳ",
    "Đỉnh Phong Trung Kỳ",
    "Đỉnh Phong Viên Mãn",
    "Cực Hạn Hậu Kỳ",
    "Cực Hạn Trung Kỳ",
    "Cực Hạn Viên Mãn",
    "Cực Hạn Đỉnh Phong",
    "Bán Bộ Đại Thành",
    "Bán Bộ Viên Mãn",
    "Chuẩn Đế Hậu Kỳ",
    "Chuẩn Đế Viên Mãn",
    "Vô Hạn Đỉnh Phong",
    "Siêu Thoát Sơ Thành",
    "Siêu Thoát Đại Thành",
    "Vô Thượng Viên Mãn",
    "Đột Phá",
]

MAX_LEVEL = sum(REALM_STAGES)
_STARTS = [
    1 + sum(REALM_STAGES[:i])
    for i in range(len(REALM_STAGES))
]


def realm_of(level: int) -> int:
    level = max(1, min(level, MAX_LEVEL))
    r = 0
    for i, s in enumerate(_STARTS):
        if level >= s:
            r = i
    return r


def stage_of(level: int) -> int:
    level = max(1, min(level, MAX_LEVEL))
    return level - _STARTS[realm_of(level)] + 1


def level_for(realm: int, stage: int) -> int:
    return _STARTS[realm] + stage - 1


def is_last_stage(level: int) -> bool:
    return stage_of(level) == REALM_STAGES[realm_of(level)]


def realm_label(level: int) -> str:
    r = realm_of(level)
    stage = stage_of(level)
    if r == 1:  # Luyện Khí vẫn hiển thị theo tầng
        return f"{REALM_NAMES[r]} tầng {stage}"
    if r == 0:  # Phàm Nhân là giai đoạn nhập môn, hiển thị dễ hiểu
        return f"{REALM_NAMES[r]} tầng {stage}"
    return f"{REALM_NAMES[r]} - {STAGE_NAMES[min(stage - 1, len(STAGE_NAMES) - 1)]}"


def realm_min_level(realm: int) -> int:
    return _STARTS[realm]


# ----------------------------------------------------------------------------------------------
# Công thức EXP / chỉ số
# ----------------------------------------------------------------------------------------------
def exp_req(level: int) -> int:
    """EXP cần để qua tầng `level`. Tầng cuối của cảnh giới nặng hơn 1.5 lần (điều kiện đột phá)."""
    base = int(120 * max(1, level) ** 1.55)
    return int(base * 1.5) if is_last_stage(level) else base


def base_stats(level: int) -> dict:
    r = realm_of(level)
    return {
        "hp": int(120 + level * 45 + r * r * 40),
        "atk": int(12 + level * 4.5 + r * 12),
        "df": int(6 + level * 2.2 + r * 6),
        "spd": int(10 + level * 0.4 + r * 2),
        "crit": 0.05, "dodge": 0.03, "lifesteal": 0.0, "crit_dmg": 1.5,
    }


def max_qi(level: int) -> int:
    """Linh lực tăng liên tục theo từng level, không chặn ở MAX_LEVEL hay 5.000.000."""
    level = max(1, int(level))
    # Tăng chậm ở đầu game, tăng dần về sau; không có trần cứng.
    return 100 + int(35 * level + 2.5 * (level ** 1.35))


QI_REGEN_SECS = 1200          # hồi đầy linh lực sau 20 phút
HP_REGEN_SECS = 600           # hồi đầy HP sau 10 phút
CULT_QI_COST = 0.30           # mỗi lần tu luyện tốn 15% linh lực tối đa
CULT_EXP_PCT = 0.10           # mỗi lần tu luyện được ~10% EXP của tầng
STAT_PCT_CAP = 0.60           # tổng % cộng thêm tối đa từ đan dược / vật phẩm hiếm
CRIT_CAP, DODGE_CAP, LIFESTEAL_CAP = 0.60, 0.40, 0.25

# Đột phá
BREAK_BASE = 0.75
BREAK_PER_REALM = 0.04
BREAK_MIN = 0.30
BREAK_PITY_STEP = 0.05
BREAK_PITY_CAP = 0.20
BREAK_MAX = 0.95
BREAK_QI_COST = 0.50
BREAK_FAIL_EXP_LOSS = 0.25    # mất 25% EXP tầng hiện tại khi thất bại (không có Hộ Đạo Phù)
BREAK_FAIL_HP_LOSS = 0.30


def break_chance(level: int, pity: int, bonus: float = 0.0) -> float:
    r = realm_of(level)
    c = max(BREAK_MIN, BREAK_BASE - r * BREAK_PER_REALM)
    c += min(BREAK_PITY_CAP, pity * BREAK_PITY_STEP) + bonus
    return max(0.05, min(BREAK_MAX, c))


# Cooldown (giây)
CD = {"cult": 5, "break": 10, "pve": 6, "pvp": 180, "wboss": 5, "boss": 3600, "use": 3}
MIN_HP_TO_FIGHT = 0.30
DEFEAT_HP_PCT = 0.10

# ----------------------------------------------------------------------------------------------
# Chiến đấu
# ----------------------------------------------------------------------------------------------
MAX_ROUNDS = 45


def sk(name: str, kind: str, chance: float, power: float = 1.0) -> dict:
    return {"name": name, "kind": kind, "chance": chance, "power": power}


RARITY_NAMES = ["Phàm", "Hiếm", "Quý", "Sử Thi", "Truyền Thuyết", "Thần Thoại"]
RARITY_EMOJI = ["⚪", "🟢", "🔵", "🟣", "🟠", "🔴"]
MON_RARITY = ["Thường", "Hiếm", "Tinh Anh", "Thủ Lĩnh"]

# (tên, emoji, sức mạnh tương đối, độ hiếm, kỹ năng)
ZONES = [
    {"key": "rung", "name": "Rừng Tân Thủ", "emoji": "🌲", "req": 1, "drop": "linh_thao", "chest": None, "monsters": [
        ("Thỏ Điên", "🐇", 0.70, 0, []),
        ("Sói Hoang", "🐺", 0.90, 0, [sk("Cắn Xé", "bleed", 0.25, 0.08)]),
        ("Heo Rừng Dữ", "🐗", 1.05, 1, [sk("Húc Mạnh", "strike", 0.25, 1.6)]),
        ("Hùm Xám", "🐅", 1.25, 2, [sk("Vồ Choáng", "stun", 0.15, 0.8)])]},
    {"key": "hang", "name": "Hang Yêu Thú", "emoji": "🕳️", "req": 10, "drop": "yeu_dan", "chest": None, "monsters": [
        ("Dơi Yêu", "🦇", 0.75, 0, []),
        ("Nhện Độc", "🕷️", 0.95, 0, [sk("Tơ Độc", "weaken", 0.25, 0.75)]),
        ("Xà Yêu", "🐍", 1.10, 1, [sk("Nanh Độc", "bleed", 0.30, 0.09)]),
        ("Hùng Yêu", "🐻", 1.30, 2, [sk("Chưởng Gấu", "strike", 0.2, 1.7), sk("Gầm Thét", "stun", 0.12, 0.8)])]},
    {"key": "bicanh", "name": "Bí Cảnh Huyền Thiết", "emoji": "⛏️", "req": 22, "drop": "huyen_thiet_khoang", "chest": "ruong_dong", "monsters": [
        ("Khôi Lỗi Thiết", "🤖", 0.80, 0, []),
        ("Thạch Nhân", "🗿", 1.00, 0, [sk("Đấm Đá", "strike", 0.2, 1.5)]),
        ("Giáp Trùng", "🪲", 1.15, 1, [sk("Bào Mòn", "weaken", 0.3, 0.75)]),
        ("Thiết Long Thú", "🦖", 1.35, 2, [sk("Long Trảo", "strike", 0.25, 1.8), sk("Rống Chấn", "stun", 0.12, 0.8)])]},
    {"key": "mavuc", "name": "Ma Vực", "emoji": "🌑", "req": 35, "drop": "long_lan", "chest": "ruong_dong", "monsters": [
        ("Ma Hồn", "👻", 0.85, 0, [sk("Nguyền Rủa", "weaken", 0.25, 0.75)]),
        ("Huyết Ma", "🧛", 1.05, 1, [sk("Hút Máu", "heal", 0.2, 0.12)]),
        ("Ma Tướng", "👹", 1.20, 1, [sk("Cuồng Ma", "enrage", 0.2, 1.25)]),
        ("Ma Vương Phân Thân", "😈", 1.40, 3, [sk("Ma Kích", "strike", 0.25, 1.8), sk("Ma Âm", "stun", 0.12, 0.8)])]},
    {"key": "loison", "name": "Thiên Lôi Sơn", "emoji": "⛈️", "req": 50, "drop": "loi_tinh", "chest": "ruong_bac", "monsters": [
        ("Lôi Điểu", "🦅", 0.85, 0, []),
        ("Lôi Thú", "🦁", 1.05, 1, [sk("Lôi Trảo", "strike", 0.25, 1.6)]),
        ("Lôi Linh", "🌩️", 1.20, 1, [sk("Tê Liệt", "stun", 0.2, 0.8)]),
        ("Lôi Long", "🐲", 1.40, 3, [sk("Lôi Long Tức", "strike", 0.25, 2.0), sk("Sét Đánh", "stun", 0.15, 0.8)])]},
    {"key": "tiengioi", "name": "Tiên Giới", "emoji": "☁️", "req": 65, "drop": "tien_tinh", "chest": "ruong_bac", "monsters": [
        ("Tiên Hạc", "🦢", 0.85, 0, []),
        ("Thiên Binh", "💂", 1.05, 1, [sk("Trường Thương", "strike", 0.25, 1.6)]),
        ("Thiên Tướng", "⚔️", 1.25, 2, [sk("Chiến Ý", "enrage", 0.2, 1.25)]),
        ("Kỳ Lân Tiên Thú", "🦄", 1.45, 3, [sk("Phục Hồi", "heal", 0.2, 0.12), sk("Kỳ Lân Đạp", "strike", 0.25, 1.9)])]},
    {"key": "devuc", "name": "Đế Vực", "emoji": "🏯", "req": 80, "drop": "de_tinh", "chest": "ruong_vang", "monsters": [
        ("Đế Vệ", "🛡️", 0.90, 0, []),
        ("Hắc Long Kỵ", "🐉", 1.10, 1, [sk("Long Kích", "strike", 0.25, 1.7)]),
        ("Đế Quân", "🤴", 1.30, 2, [sk("Đế Uy", "stun", 0.15, 0.8), sk("Bá Ý", "enrage", 0.2, 1.25)]),
        ("Thái Cổ Hung Thú", "🦣", 1.50, 3, [sk("Dẫm Nát", "strike", 0.25, 2.0), sk("Xé Xác", "bleed", 0.3, 0.10)])]},
    {"key": "vocuc", "name": "Vô Cực Chiến Trường", "emoji": "🌌", "req": 95, "drop": "hon_don_tinh", "chest": "ruong_vang", "monsters": [
        ("Hư Không Ma", "🕳️", 0.95, 0, [sk("Hư Vô", "weaken", 0.25, 0.75)]),
        ("Hỗn Độn Thú", "🐙", 1.15, 1, [sk("Xúc Tu", "bleed", 0.3, 0.10)]),
        ("Vô Cực Chiến Thần", "🗡️", 1.35, 2, [sk("Chiến Thần Nộ", "enrage", 0.2, 1.3), sk("Thần Kích", "strike", 0.25, 1.9)]),
        ("Bá Khí Hóa Thân", "🌠", 1.55, 3, [sk("Bá Khí Chấn", "stun", 0.15, 0.8), sk("Bá Thiên", "strike", 0.25, 2.1), sk("Phế Võ", "weaken", 0.2, 0.7)])]},

    {"key": "thien_kiep", "name": "Cấm Địa Thiên Kiếp", "emoji": "🌩️", "req": 110, "drop": "hon_don_tinh", "chest": "ruong_vang", "monsters": [
        ("Thiên Kiếp Lôi Linh", "⚡", 1.00, 1, [sk("Lôi Phạt", "strike", 0.25, 2.0)]),
        ("Lôi Kiếp Cự Nhân", "🗿", 1.20, 2, [sk("Thiên Chấn", "stun", 0.18, 0.8)]),
        ("Cửu Trọng Lôi Thú", "🐲", 1.45, 3, [sk("Cửu Lôi Diệt Thế", "strike", 0.3, 2.2)])]},
    {"key": "huyet_hai", "name": "U Minh Huyết Hải", "emoji": "🩸", "req": 130, "drop": "long_lan", "chest": "ruong_vang", "monsters": [
        ("Huyết Hải Ngạ Quỷ", "👹", 1.05, 1, [sk("Huyết Trảo", "bleed", 0.3, 0.12)]),
        ("Huyết Giáp Ma Binh", "💀", 1.25, 2, [sk("Huyết Sát", "weaken", 0.25, 0.65)]),
        ("Huyết Hải Ma Tướng", "🧛", 1.50, 3, [sk("Thôn Huyết", "heal", 0.25, 0.18)])]},
    {"key": "kiem_trung", "name": "Vạn Kiếm Kiếm Trủng", "emoji": "⚔️", "req": 150, "drop": "huyen_thiet_khoang", "chest": "ruong_vang", "monsters": [
        ("Kiếm Linh Tàn Khuyết", "🗡️", 1.05, 1, [sk("Kiếm Khí", "strike", 0.25, 2.0)]),
        ("Bạch Cốt Kiếm Vệ", "💀", 1.30, 2, [sk("Vạn Kiếm Xuyên Tâm", "strike", 0.3, 2.2)]),
        ("Kiếm Ma Cổ Đại", "👺", 1.55, 3, [sk("Ma Kiếm Trảm", "bleed", 0.3, 0.13)])]},
    {"key": "long_cung", "name": "Thái Cổ Long Cung", "emoji": "🐉", "req": 170, "drop": "tien_tinh", "chest": "ruong_vang", "monsters": [
        ("Giao Long Tuần Hải", "🐊", 1.10, 1, [sk("Thủy Long Kích", "strike", 0.25, 2.0)]),
        ("Long Cung Chiến Tướng", "🛡️", 1.35, 2, [sk("Long Uy", "stun", 0.18, 0.8)]),
        ("Thái Cổ Long Vệ", "🐲", 1.60, 3, [sk("Long Viêm", "strike", 0.3, 2.3)])]},
    {"key": "than_moc", "name": "Bất Tử Thần Mộc", "emoji": "🌳", "req": 190, "drop": "linh_thao", "chest": "ruong_vang", "monsters": [
        ("Cổ Mộc Tinh", "🌿", 1.10, 1, [sk("Rễ Trói", "weaken", 0.25, 0.65)]),
        ("Thụ Yêu Bất Tử", "🌲", 1.35, 2, [sk("Sinh Mệnh Hút", "heal", 0.25, 0.18)]),
        ("Thần Mộc Thủ Hộ", "🪵", 1.65, 3, [sk("Vạn Mộc Trấn", "stun", 0.18, 0.8)])]},
    {"key": "tinh_khong", "name": "Tinh Không Cổ Lộ", "emoji": "🌌", "req": 210, "drop": "hon_don_tinh", "chest": "ruong_vang", "monsters": [
        ("Tinh Không Du Hồn", "👻", 1.15, 1, [sk("Hư Không Ăn Mòn", "weaken", 0.25, 0.6)]),
        ("Tinh Thú Nuốt Sao", "🦁", 1.40, 2, [sk("Tinh Quang Bạo", "strike", 0.25, 2.2)]),
        ("Hắc Động Ma Thú", "🕳️", 1.70, 3, [sk("Hắc Động Thôn Phệ", "bleed", 0.3, 0.13)])]},
    {"key": "thien_dinh", "name": "Cửu Trùng Thiên Đình", "emoji": "🏯", "req": 230, "drop": "de_tinh", "chest": "ruong_vang", "monsters": [
        ("Thiên Đình Tiên Tướng", "⚔️", 1.15, 1, [sk("Thiên Phạt", "strike", 0.25, 2.1)]),
        ("Kim Giáp Thần Vệ", "🛡️", 1.45, 2, [sk("Thần Giáp Phản Chấn", "strike", 0.25, 2.2)]),
        ("Cửu Trùng Thiên Soái", "👑", 1.75, 3, [sk("Thiên Uy Trấn Áp", "stun", 0.2, 0.8)])]},
    {"key": "vo_tan_ma_quoc", "name": "Vô Tận Ma Quốc", "emoji": "🏴‍☠️", "req": 250, "drop": "long_lan", "chest": "ruong_vang", "monsters": [
        ("Ma Quốc Trinh Sát", "👺", 1.20, 1, [sk("Ma Đao", "strike", 0.25, 2.1)]),
        ("Ma Quốc Đại Tướng", "😈", 1.50, 2, [sk("Ma Hỏa Thiêu Tâm", "bleed", 0.3, 0.13)]),
        ("Vô Tận Ma Chủ", "👿", 1.80, 3, [sk("Ma Quốc Diệt Thế", "strike", 0.3, 2.4)])]},
    {"key": "dao_nguyen", "name": "Vạn Đạo Đạo Nguyên", "emoji": "☯️", "req": 270, "drop": "tien_tinh", "chest": "ruong_vang", "monsters": [
        ("Đạo Văn Linh Thể", "🔹", 1.20, 1, [sk("Đạo Văn Trấn", "weaken", 0.25, 0.6)]),
        ("Vạn Đạo Hộ Pháp", "📿", 1.55, 2, [sk("Đạo Pháp Vô Biên", "strike", 0.25, 2.3)]),
        ("Đạo Nguyên Cổ Thú", "🐉", 1.85, 3, [sk("Vạn Đạo Quy Nhất", "strike", 0.3, 2.5)])]},
    {"key": "hon_don_hai", "name": "Hỗn Độn Hải", "emoji": "🌀", "req": 290, "drop": "hon_don_tinh", "chest": "ruong_vang", "monsters": [
        ("Hỗn Độn Dị Thể", "🌀", 1.25, 1, [sk("Hỗn Độn Ăn Mòn", "weaken", 0.25, 0.6)]),
        ("Hỗn Độn Cự Thú", "🐙", 1.60, 2, [sk("Hải Triều Hủy Diệt", "strike", 0.3, 2.3)]),
        ("Hỗn Độn Thôn Thiên", "🌑", 1.90, 3, [sk("Thôn Thiên Phệ Địa", "bleed", 0.3, 0.14)])]},
    {"key": "than_ma_chien_truong", "name": "Thần Ma Cổ Chiến Trường", "emoji": "⚔️", "req": 310, "drop": "de_tinh", "chest": "ruong_vang", "monsters": [
        ("Thần Ma Tàn Binh", "💀", 1.25, 1, [sk("Chiến Hồn", "enrage", 0.2, 1.3)]),
        ("Thần Ma Chiến Tướng", "🛡️", 1.65, 2, [sk("Diệt Hồn Kích", "strike", 0.3, 2.4)]),
        ("Bất Diệt Chiến Thần", "👹", 1.95, 3, [sk("Thần Ma Loạn Vũ", "strike", 0.3, 2.6)])]},
    {"key": "thoi_khong", "name": "Thời Không Cấm Vực", "emoji": "⏳", "req": 330, "drop": "hon_don_tinh", "chest": "ruong_vang", "monsters": [
        ("Thời Không Lữ Khách", "⌛", 1.30, 1, [sk("Thời Gian Ngưng Đọng", "stun", 0.18, 0.8)]),
        ("Không Gian Liệt Thú", "🦖", 1.65, 2, [sk("Không Gian Trảm", "strike", 0.3, 2.4)]),
        ("Thời Không Thủ Hộ", "🪐", 2.00, 3, [sk("Vạn Giới Phá Toái", "strike", 0.3, 2.7)])]},
    {"key": "sang_the", "name": "Sáng Thế Thần Điện", "emoji": "🌅", "req": 350, "drop": "de_tinh", "chest": "ruong_vang", "monsters": [
        ("Sáng Thế Linh Sứ", "✨", 1.30, 1, [sk("Thần Quang", "strike", 0.25, 2.3)]),
        ("Sáng Thế Hộ Vệ", "🗿", 1.70, 2, [sk("Thần Điện Trấn Áp", "stun", 0.18, 0.8)]),
        ("Sáng Thế Cổ Thần", "🌞", 2.05, 3, [sk("Khai Thiên Thần Chưởng", "strike", 0.3, 2.8)])]},
    {"key": "ba_khi", "name": "Bá Khí Thánh Địa", "emoji": "🌠", "req": 370, "drop": "hon_don_tinh", "chest": "ruong_vang", "monsters": [
        ("Bá Khí Chiến Binh", "⚔️", 1.35, 1, [sk("Bá Khí Trảm", "strike", 0.25, 2.4)]),
        ("Bá Khí Thánh Tướng", "👑", 1.75, 2, [sk("Thánh Uy", "stun", 0.2, 0.8)]),
        ("Bá Khí Hộ Đạo Giả", "🔱", 2.10, 3, [sk("Bá Thiên Chấn", "strike", 0.3, 2.8), sk("Bất Khuất", "enrage", 0.2, 1.35)])]},
    {"key": "ba_khi_thien_mon", "name": "Bá Khí Thiên Môn", "emoji": "🚪", "req": 390, "drop": "de_tinh", "chest": "ruong_vang", "monsters": [
        ("Thiên Môn Thủ Vệ", "🛡️", 1.40, 1, [sk("Thiên Môn Kích", "strike", 0.25, 2.5)]),
        ("Bá Khí Thiên Tướng", "⚡", 1.80, 2, [sk("Bá Lôi", "strike", 0.3, 2.6)]),
        ("Thiên Môn Cổ Thần", "🌌", 2.15, 3, [sk("Thiên Môn Diệt Đạo", "strike", 0.3, 2.9)])]},
    {"key": "vo_thuong_dao", "name": "Vô Thượng Bá Đạo", "emoji": "👑", "req": 410, "drop": "hon_don_tinh", "chest": "ruong_vang", "monsters": [
        ("Vô Thượng Đạo Binh", "🗡️", 1.45, 1, [sk("Vô Thượng Trảm", "strike", 0.25, 2.5)]),
        ("Bất Diệt Bá Chủ", "🔥", 1.90, 2, [sk("Bất Diệt Chi Nộ", "enrage", 0.2, 1.4)]),
        ("Vô Thượng Chúa Tể", "👁️", 2.20, 3, [sk("Bá Đạo Tuyệt Diệt", "strike", 0.3, 3.0)])]},
    {"key": "toi_thuong", "name": "Tối Thượng Chi Cảnh", "emoji": "♾️", "req": 430, "drop": "hon_don_tinh", "chest": "ruong_vang", "monsters": [
        ("Tối Thượng Linh Thể", "💠", 1.50, 1, [sk("Tối Thượng Thần Quang", "strike", 0.25, 2.6)]),
        ("Vĩnh Hằng Bá Thần", "🌠", 1.95, 2, [sk("Vĩnh Hằng Trấn Áp", "stun", 0.2, 0.8)]),
        ("Bá Khí Tối Thượng", "👑", 2.25, 3, [sk("Bá Khí Chung Cực", "strike", 0.3, 3.0), sk("Vạn Đạo Quy Tịch", "weaken", 0.25, 0.55)])]},
]
ZONE_BY_KEY = {z["key"]: z for z in ZONES}

# Quái mạnh hơn người chơi cùng cấp nhưng người chơi có vũ khí/giáp. Chỉnh MON_* để cân bằng.
MON_HP_MULT, MON_ATK_MULT, MON_DEF_MULT = 1.0, 0.8, 0.85
MON_POWER_EXP = 0.40         # chỉ số quái tăng mềm theo "sức mạnh" (thưởng thì tăng tuyến tính)


def monster_ref_level(zone: dict, power: float) -> int:
    return max(1, zone["req"] + int(round((power - 0.7) * 6)))


def monster_stats(zone: dict, power: float) -> dict:
    L = monster_ref_level(zone, power)
    b = base_stats(L)
    k = power ** MON_POWER_EXP
    return {"hp": int(b["hp"] * MON_HP_MULT * k), "atk": int(b["atk"] * MON_ATK_MULT * k),
            "df": int(b["df"] * MON_DEF_MULT * k), "spd": int(b["spd"] * (0.8 + power * 0.2)),
            "crit": 0.05, "dodge": 0.03, "level": L}


def pve_exp(zone: dict, power: float) -> int:
    return max(1, int(exp_req(monster_ref_level(zone, power)) * 0.012 * power))


def pve_money(zone_idx: int, power: float) -> int:
    return max(1, int(14 * 1.8 ** zone_idx * power))


def pve_drop_chance(power: float) -> float:
    return min(0.8, 0.35 * power)


CHEST_DROP_CHANCE = 0.03

# ----------------------------------------------------------------------------------------------
# Boss
# ----------------------------------------------------------------------------------------------
NORMAL_BOSSES = [
    {"key": "lang_vuong", "name": "Hắc Phong Lang Vương", "emoji": "🐺", "zone": 0, "req": 6, "power": 1.3,
     "skills": [sk("Phong Trảo", "bleed", 0.3, 0.09), sk("Tru Dài", "stun", 0.15, 0.8)]},
    {"key": "thiet_ma", "name": "Huyền Thiết Cự Ma", "emoji": "🗿", "zone": 2, "req": 26, "power": 1.3,
     "skills": [sk("Thiết Quyền", "strike", 0.3, 2.0), sk("Địa Chấn", "stun", 0.15, 0.8)]},
    {"key": "loi_giao", "name": "Thiên Lôi Giao Long", "emoji": "🐲", "zone": 4, "req": 54, "power": 1.3,
     "skills": [sk("Lôi Long Tức", "strike", 0.3, 2.2), sk("Lôi Phạt", "weaken", 0.25, 0.7)]},
    {"key": "de_ma_ton", "name": "Đế Vực Ma Tôn", "emoji": "👹", "zone": 6, "req": 84, "power": 1.3,
     "skills": [sk("Ma Tôn Nộ", "enrage", 0.25, 1.3), sk("Diệt Thế", "strike", 0.25, 2.3), sk("Ma Ấn", "stun", 0.15, 0.8)]},
]
BOSS_NORMAL_MONEY_MULT = 10      # thưởng = tiền quái cùng khu * hệ số
BOSS_NORMAL_EXP_MULT = 10

WORLD_BOSSES = [
    {"key": "cuu_u_ma_long", "name": "Cửu U Ma Long", "emoji": "🐉", "zone": 1, "req": 15, "power": 1.2,
     "skills": [sk("Long Tức", "strike", 0.3, 2.0), sk("Ma Hỏa", "bleed", 0.3, 0.1), sk("Long Uy", "stun", 0.15, 0.8)]},
    {"key": "thien_ma", "name": "Thiên Ma Chân Thân", "emoji": "👹", "zone": 3, "req": 40, "power": 1.2,
     "skills": [sk("Thiên Ma Kích", "strike", 0.3, 2.1), sk("Nguyền Hồn", "weaken", 0.25, 0.7), sk("Cuồng Hóa", "enrage", 0.2, 1.3)]},
    {"key": "hon_don_co_than", "name": "Hỗn Độn Cổ Thần", "emoji": "🌌", "zone": 6, "req": 85, "power": 1.2,
     "skills": [sk("Hỗn Độn Chấn", "strike", 0.3, 2.3), sk("Hư Vô", "weaken", 0.25, 0.7), sk("Thần Uy", "stun", 0.15, 0.8)]},
]
BOSS_BY_KEY = {b["key"]: b for b in NORMAL_BOSSES + WORLD_BOSSES}

WORLD_BOSS_HITS = 60                 # số đòn "trung bình" để hạ boss thế giới
WORLD_BOSS_ROUNDS = 6                # mỗi đòn boss thế giới tối đa 6 hiệp
WORLD_BOSS_MAX_HITS = 10             # tối đa số đòn của 1 người / 1 lần boss xuất hiện
WORLD_BOSS_DURATION = 2 * 3600       # boss tồn tại 2 giờ
WORLD_BOSS_RESPAWN = 4 * 3600        # hồi sinh sau khi bị hạ / hết hạn
WORLD_BOSS_MIN_SHARE = 0.01          # cần gây ≥1% HP boss mới được chia thưởng đầy đủ
WORLD_BOSS_MAX_SHARE = 0.40          # không ai nhận quá 40% quỹ thưởng
WORLD_BOSS_LAST_HIT = 0.05           # thưởng đòn kết liễu
WORLD_BOSS_CONSOLATION = 0.005       # an ủi cho người gây <1%
WORLD_BOSS_EXPIRE_FACTOR = 0.25      # boss hết giờ chưa chết: chỉ phát 25% quỹ


def boss_stats(boss: dict) -> dict:
    zone = ZONES[boss["zone"]]
    return monster_stats(zone, boss["power"])


def world_boss_hp(boss: dict) -> int:
    ref_atk = base_stats(boss["req"])["atk"] * 1.5        # người chơi cùng cấp có trang bị
    per_hit = max(1, int(ref_atk * WORLD_BOSS_ROUNDS * 0.5))
    return per_hit * WORLD_BOSS_HITS


def world_boss_pool(boss: dict) -> tuple[int, int]:
    """(quỹ tiền, quỹ EXP) toàn boss."""
    z = ZONES[boss["zone"]]
    L = z["req"] + 3
    return pve_money(boss["zone"], 1.0) * 250, int(exp_req(L) * 4)


# ----------------------------------------------------------------------------------------------
# PvP
# ----------------------------------------------------------------------------------------------
PVP_ACCEPT_SECS = 60
PVP_PAIR_LIMIT = 3          # 1 cặp người chơi chỉ được tính thưởng/Elo tối đa 3 trận / 24h
PVP_MAX_LEVEL_GAP = 20
PVP_K = 24


def pvp_exp(level: int, won: bool) -> int:
    return int(exp_req(level) * (0.015 if won else 0.005))


# ----------------------------------------------------------------------------------------------
# Nhiệm vụ
# ----------------------------------------------------------------------------------------------
def quest_money(level: int, mult: float) -> int:
    return int((60 + level * 9) * mult)


def quest_exp(level: int, mult: float) -> int:
    return int(exp_req(level) * 0.02 * mult)


def checkin_exp(level: int, streak: int) -> int:
    return int(exp_req(level) * 0.02 * (1 + min(streak, 30) / 30))


SELL_RATE = 0.3

# ----------------------------------------------------------------------------------------------
# V2 — THIÊN KIẾP (Cửu Cửu Thiên Kiếp): 9 tầng tùy chỉnh, tầng càng cao càng ác, thưởng càng lớn.
# (tầng, tên, emoji, số sóng, sát thương/sóng theo % HP, hệ số thưởng tiền, hệ số EXP luyện kiếp, tiền thưởng nền)
# ----------------------------------------------------------------------------------------------
TRIBULATION_TIERS = [
    (1, "Lôi Kiếp · Sơ Cửu", "🌩️", 3, 0.38, 1.00, 0.05, 25_000),
    (2, "Lôi Kiếp · Trùng Cửu", "⚡", 4, 0.385, 1.15, 0.06, 40_000),
    (3, "Hỏa Kiếp", "🔥", 4, 0.39, 1.30, 0.08, 60_000),
    (4, "Phong Kiếp", "🌀", 5, 0.395, 1.50, 0.10, 90_000),
    (5, "Băng Kiếp", "❄️", 5, 0.4, 1.75, 0.12, 130_000),
    (6, "Địa Kiếp", "🌋", 6, 0.405, 2.00, 0.14, 190_000),
    (7, "Tâm Ma Kiếp", "👹", 6, 0.41, 2.40, 0.16, 280_000),
    (8, "Diệt Thế Lôi Kiếp", "☄️", 7, 0.415, 2.90, 0.18, 400_000),
    (9, "Hỗn Độn Thần Lôi", "🐉", 8, 0.42, 3.50, 0.20, 600_000),
]
TRIB_BY_TIER = {t[0]: t for t in TRIBULATION_TIERS}

TRI_DODGE_CAP = 0.15            # né tối đa trong lôi kiếp (không né hết được)
TRI_DEF_SOFTCAP = 0.15          # DEF kháng tối đa 15% sát thương kiếp (muốn dễ hơn: dùng pháp bảo/đan/bùa)
TRI_DMG_RANGE = (0.7, 1.3)      # độ dao động sát thương mỗi đòn (rộng hơn = nhiều may rủi hơn)
TRI_DEF_DIV = 160               # mitigation = df / (df + TRI_DEF_DIV)
TRI_GUARDIAN_REDUCE = 0.15      # NPC Hộ Pháp giảm 15% sát thương mỗi sóng
TRI_GUARDIAN_REVIVE_HP = 0.30   # Hộ Pháp cứu: sống lại với 30% HP kiếp
TRI_TIER_BONUS_CHANCE = 0.02    # mỗi tầng chọn cao hơn mức chuẩn: +2% tỉ lệ đột phá
TRI_TIER_SPAN = 2               # được chọn cao hơn mức chuẩn tối đa 2 tầng
TRI_KIEP_TINH_CHANCE = 0.12     # rơi Kiếp Vân Tinh nền khi vượt kiếp thành công (đột phá)
TRI_KIEP_TINH_PER_TIER = 0.03   # +3% mỗi tầng
TRI_PRACTICE_CD = 900           # Luyện Kiếp: hồi chiêu 15 phút
TRI_PRACTICE_TURNS = 4          # lượt Luyện Kiếp mỗi ngày
TRI_PRACTICE_MONEY = 0.60       # Luyện Kiếp nhận 60% tiền thưởng nền của tầng
TRI_PRACTICE_DROP = 0.05        # rơi Kiếp Vân Tinh khi luyện kiếp (+ theo tầng)
TRI_PRACTICE_HP_LOSS = 0.10     # luyện kiếp thất bại chỉ mất 10% HP (không mất EXP)

def tribulation_base_tier(level: int) -> int:
    """Tầng kiếp chuẩn theo cảnh giới: Phàm Nhân→Luyện Khí = tầng 1, mỗi 5 cảnh giới cộng 1 (tối đa 9)."""
    return 1 + min(8, realm_of(level) // 5)


def tribulation_range(level: int) -> tuple[int, int]:
    base = tribulation_base_tier(level)
    return max(1, base - 1), min(9, base + TRI_TIER_SPAN)


def tribulation_damage(tier: int, wave: int) -> float:
    """Sát thương % HP của một sóng (tăng nhẹ dần theo sóng để tạo áp lực cuối kiếp)."""
    base = TRIB_BY_TIER[tier][4]
    return base * (1.0 + 0.06 * max(0, wave - 1))


# ----------------------------------------------------------------------------------------------
# V2 — CHỢ NGƯỜI CHƠI (Chợ Dân)
# ----------------------------------------------------------------------------------------------
MARKET_FEE = 0.05               # phí sàn 5%, người bán nhận 95%
MARKET_MIN_PRICE = 1_000        # giá rao tối thiểu / món
MARKET_MAX_PRICE = 500_000_000
MARKET_MAX_LISTINGS = 10        # mỗi người tối đa 10 lượt rao đang mở

# ----------------------------------------------------------------------------------------------
# V2 — LINH THÚ
# ----------------------------------------------------------------------------------------------
PET_TAME_FREE = True            # lần thu phục đầu miễn phí
PET_TAME_COST = 100_000         # các lần sau (thay thú)
PET_RARITY = [(1, 45), (2, 30), (3, 17), (4, 7), (5, 1)]      # Phàm/Linh/Địa/Thiên/Thần
PET_RARITY_NAMES = {1: "Phàm Thú", 2: "Linh Thú", 3: "Địa Thú", 4: "Thiên Thú", 5: "Thần Thú"}
PET_SKILLS = ["exp", "hunt", "break", "heal"]
PET_SKILL_INFO = {
    "exp": ("Trợ Tu", "🌀", "+EXP mỗi lần tu luyện"),
    "hunt": ("Sát Thú", "⚔️", "+tiền & EXP khi hạ quái"),
    "break": ("Trợ Đạo", "⚗️", "+tỉ lệ đột phá"),
    "heal": ("Hộ Mệnh", "💚", "hồi HP mỗi 2 sóng lôi kiếp"),
}
PET_FEED_EXP = 25               # mỗi Linh Quả +25 EXP thú
PET_LEVEL_NEED = lambda lv: int(40 * lv ** 1.35)   # noqa: E731
PET_EVOLVE_LEVEL = 10           # cần cấp 10 + Tiên Lộ để tiến hóa (tăng sao)
PET_MAX_STARS = 5
PET_STAR_MULT = 1.5             # mỗi sao: hiệu ứng kỹ năng x1.5
PET_BUFF_CAPS = {"exp": 0.60, "hunt": 0.60, "break": 0.20, "heal": 0.45}

def pet_buff(skill: str, level: int, stars: int) -> float:
    base = {"exp": 0.03, "hunt": 0.025, "break": 0.015, "heal": 0.03}[skill]
    val = base * level * (PET_STAR_MULT ** (stars - 1))
    return round(min(PET_BUFF_CAPS[skill], val), 4)

# ----------------------------------------------------------------------------------------------
# V2 — BẾ QUAN
# ----------------------------------------------------------------------------------------------
SECLUSION_DURATIONS = [(3600, "1 giờ", "🕐"), (4 * 3600, "4 giờ", "🕓"),
                       (8 * 3600, "8 giờ", "🕗"), (24 * 3600, "24 giờ", "🗓️")]
SECLUSION_EXP_PER_HOUR = 0.065  # EXP/tầng mỗi giờ bế quan
SECLUSION_MONEY_BASE = 150      # tiền/giờ nền (cộng theo level)
SECLUSION_MONEY_PER_LEVEL = 12
SECLUSION_INCENSE_MULT = 2.0    # Ngưng Thần Hương: x2 EXP bế quan
SECLUSION_EARLY_PENALTY = 0.6   # bế quan dở: chỉ nhận 60% theo giờ đã ngồi

# ----------------------------------------------------------------------------------------------
# V2 — BÍ CẢNH
# ----------------------------------------------------------------------------------------------
REALM_DAILY_TURNS = 4           # lượt khám phá mỗi ngày
REALM_CD = 60                   # giây giữa 2 lượt
REALM_MONEY_PCT = 0.10          # kho báu: tiền = 10% EXP tầng
REALM_EXP_PCT = 0.06
REALM_MENTOR_EXP = 0.04
REALM_MENTOR_BUFF = 0.50        # tiền bối: +50% EXP 1 giờ
REALM_LEGACY_EXP = 0.25         # truyền thừa bí cảnh: EXP lớn
REALM_LEGACY_KIEP_TINH = 0.10
REALM_TRAP_HP = 0.06            # bẫy: mất 6% HP
REALM_LOSE_HP = 0.08            # thua quái trong bí cảnh

# ----------------------------------------------------------------------------------------------
# V2 — THÁP VÔ TẬN
# ----------------------------------------------------------------------------------------------
TOWER_MONEY_BASE = 4_000        # tiền tầng 1, nhân 1.13^tầng (trần 600k)
TOWER_MONEY_GROWTH = 1.13
TOWER_MONEY_CAP = 600_000
TOWER_EXP_PCT = 0.045           # EXP tầng = % EXP tầng hiện tại, nhân theo tầng
TOWER_BOSS_EVERY = 10           # mỗi 10 tầng có Boss
TOWER_BOSS_POWER = 1.35         # boss mạnh hơn thường
TOWER_BOSS_REWARD_MULT = 2.5
TOWER_BOSS_DROP = ["dai_hoi_huyet_dan", "dot_pha_dan", "ruong_bac", "linh_qua", "cuu_chuyen_ho_kiep_dan"]
TOWER_DROP_CHANCE = 0.18
TOWER_LOSE_CD = 600             # thua tầng: nghỉ 10 phút
TOWER_WEEKLY_MONEY_PER_FLOOR = 3_000
TOWER_WEEKLY_CAP = 500_000
TOWER_WEEKLY_EXP_PCT = 0.02     # EXP thưởng tuần = % EXP tầng * tầng cao nhất

def tower_money(floor: int, boss: bool) -> int:
    m = min(TOWER_MONEY_CAP, int(TOWER_MONEY_BASE * TOWER_MONEY_GROWTH ** max(0, floor - 1)))
    return int(m * (TOWER_BOSS_REWARD_MULT if boss else 1.0))

def tower_exp(level: int, floor: int, boss: bool) -> int:
    return int(exp_req(level) * TOWER_EXP_PCT * min(3.0, 0.5 + floor * 0.05) * (TOWER_BOSS_REWARD_MULT if boss else 1.0))

def tower_ref_level(floor: int) -> int:
    return max(1, min(MAX_LEVEL, 2 + floor * 2))

# ----------------------------------------------------------------------------------------------
# V2 — TÔNG MÔN / TRUYỀN THỪA / ĐỘNG PHỦ / MA TÔN
# ----------------------------------------------------------------------------------------------
SECT_LEVEL_UP_FUND = 2_000_000  # quỹ cần để tông môn lên 1 cấp
SECT_CONTRIB_MIN = 10_000
SECT_EXP_BUFF_PER_LEVEL = 0.02  # +2% EXP tu luyện / cấp tông môn
SECT_EXP_BUFF_CAP = 0.20
INHERITANCE_EXP = 0.08          # mỗi nhánh truyền thừa: +8% EXP tu luyện
INHERITANCE_BREAK = 0.02        # và +2% tỉ lệ đột phá
CAVE_UPGRADE_BASE = 200_000     # giá nâng cấp động phủ = base * cấp
CAVE_CLAIM_CD = 6 * 3600        # thu hoạch tối thiểu sau 6 giờ
CAVE_MONEY_PER_HOUR = 1_500     # x cấp động phủ, trần 24 giờ
CAVE_MAX_HOURS = 24
DEMON_DAILY_HITS = 3            # đòn đánh Ma Tôn mỗi ngày
DEMON_HIT_CD = 300              # 5 phút giữa các đòn
DEMON_MONEY_PER_ATK = 8         # thưởng mỗi đòn = ATK * hệ số
