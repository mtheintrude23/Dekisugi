"""Công Pháp: giết quái nhận Điểm Chiến Đấu → tích đủ thì Roll công pháp (5 bậc) → trang bị 1 công pháp để dùng khi đánh nhau.

Công pháp tự thi triển trong mọi trận (PvE, PvP, Boss, Tháp, Bí Cảnh) mỗi khi hết hồi chiêu.
Roll trùng công pháp đã có = tăng cấp (tối đa cấp 5, mỗi cấp +12% hiệu lực); đã max cấp thì hoàn 50% điểm.
Toàn bộ số liệu nằm ở đầu file này — muốn cân bằng chỉ cần sửa số.
"""
from __future__ import annotations

import random

from .database import GameError, connect, guard, many, now as _now, one, tx

# ---------------------------------------------------------------- số liệu
POINTS_BY_RARITY = [3, 8, 20, 50]       # điểm chiến đấu khi hạ quái: Thường / Hiếm / Tinh Anh / Thủ Lĩnh
POINTS_PER_ZONE = 1                     # cộng thêm theo thứ tự khu vực (khu càng sâu càng nhiều)
ROLL_COST = 100                         # điểm cho 1 lần roll
MAX_ART_LEVEL = 5
LEVEL_BONUS = 0.12                      # mỗi cấp +12% sát thương/hồi máu/hộ thể
DUP_REFUND = 0.5                        # trùng ở cấp tối đa: hoàn 50% điểm

TIER_NAMES = {1: "Phàm Phẩm", 2: "Huyền Phẩm", 3: "Địa Phẩm", 4: "Thiên Phẩm", 5: "Thần Phẩm",
    6: "Tiên Phẩm",
    7: "Thánh Phẩm",
    8: "Đế Phẩm",
    9: "Hỗn Độn Phẩm",
    10: "Hồng Mông Phẩm",
    11: "Vô Thượng Phẩm",
    12: "Chí Tôn Phẩm",
    13: "Thái Cổ Phẩm",
    14: "Nguyên Thủy Phẩm",
    15: "Đại Đạo Phẩm",
    16: "Thiên Đạo Phẩm",
    17: "Vĩnh Hằng Phẩm",
    18: "Bất Hủ Phẩm",
    19: "Vô Cực Phẩm",
    20: "Thái Cực Phẩm",
    21: "Vạn Cổ Phẩm",
    22: "Luân Hồi Phẩm",
    23: "Hư Không Phẩm",
    24: "Tạo Hóa Phẩm",
    25: "Chung Cực Phẩm",
}
TIER_EMOJI = {1: "⚪", 2: "🟢", 3: "🔵", 4: "🟣", 5: "🟠",
    6: "🔴",
    7: "🟡",
    8: "🟤",
    9: "⚫",
    10: "💠",
    11: "🔶",
    12: "🔷",
    13: "⭐",
    14: "🌟",
    15: "💫",
    16: "✴️",
    17: "🔱",
    18: "⚜️",
    19: "🌈",
    20: "💎",
    21: "🔮",
    22: "🧿",
    23: "☯️",
    24: "👑",
    25: "🏵️",
}
TIER_RATES = [(1, 55.0), (2, 28.0), (3, 12.0), (4, 4.5), (5, 0.5)]   # % mỗi lần roll
PITY_T4 = 50                            # sau 50 lần không ra bậc 4+ thì chắc chắn ra bậc 4 (có thể trúng bậc 5)

# id: (tên, emoji, bậc, hồi chiêu (lượt), mô tả, hiệu ứng)
# hiệu ứng: dmg x ATK • drain hút máu % sát thương • heal % HP • ward (lượt, % giảm) • enrage (lượt, x ATK)
#           lock (lượt khoá mana) • bleed (lượt, x ATK) • weaken (lượt, x ATK địch) • cdr (lượt, % giảm hồi chiêu)
ARTS: dict[str, tuple] = {
    "thiet_quyen":   ("Thiết Quyền", "👊", 1, 4, "Một quyền nặng như núi.", {"dmg": 1.6}),
    "ho_the_quyet":  ("Hộ Thể Quyết", "🛡️", 1, 5, "Linh khí bao quanh thân, giảm 20% sát thương trong 2 lượt.", {"ward": (2, 0.20)}),
    "hoi_xuan_quyet": ("Hồi Xuân Quyết", "🌿", 1, 5, "Hồi 12% HP tối đa.", {"heal": 0.12}),
    "liet_phong_tram": ("Liệt Phong Trảm", "🌪️", 2, 4, "Kiếm phong xé gió.", {"dmg": 1.9}),
    "huyet_sat_chi": ("Huyết Sát Chỉ", "🩸", 2, 5, "Gây sát thương và chảy máu 3 lượt.", {"dmg": 0.9, "bleed": (3, 0.35)}),
    "nhuoc_hon_chu": ("Nhược Hồn Chú", "📉", 2, 5, "Làm đối thủ yếu đi (ATK x0.75) trong 3 lượt.", {"weaken": (3, 0.75)}),
    "pha_thien_kiem": ("Phá Thiên Kiếm", "🗡️", 3, 5, "Một kiếm phá trời.", {"dmg": 2.3}),
    "cuong_long_cong": ("Cuồng Long Công", "🐲", 3, 6, "Sức mạnh x1.35 trong 3 lượt.", {"enrage": (3, 1.35)}),
    "kim_chung_trao": ("Kim Chung Tráo", "🔔", 3, 6, "Giảm 40% sát thương trong 3 lượt.", {"ward": (3, 0.40)}),
    "xich_diem": ("Xích Diễm", "🔥", 4, 6,
                  "Lửa đỏ thiêu đốt: **khoá mana** đối thủ (không thể đánh thường hay dùng chiêu), "
                  "đồng thời **giảm 15% thời gian hồi chiêu** của bạn.",
                  {"dmg": 1.4, "lock": 1, "cdr": (99, 0.15)}),
    "cuu_u_hap_huyet": ("Cửu U Hấp Huyết", "🦇", 4, 5, "Hút 50% sát thương gây ra.", {"dmg": 2.0, "drain": 0.5}),
    "thien_loi_chan": ("Thiên Lôi Chấn", "⚡", 4, 6, "Lôi đình giáng thế.", {"dmg": 2.8}),
    "hon_don_than_cong": ("Hỗn Độn Thần Công", "🌌", 5, 7, "Sát thương khủng khiếp và khoá mana 1 lượt.", {"dmg": 3.5, "lock": 1}),
    "bat_diet_kim_than": ("Bất Diệt Kim Thân", "🏆", 5, 8, "Hồi 35% HP, giảm 50% sát thương trong 2 lượt.", {"heal": 0.35, "ward": (2, 0.50)}),
    "thai_cuc_dao_kinh": ("Thái Cực Đạo Kinh", "☯️", 5, 7, "Sát thương, hút máu, tăng sức mạnh và giảm 15% hồi chiêu.",
                          {"dmg": 2.0, "drain": 0.4, "enrage": (3, 1.25), "cdr": (99, 0.15)}),

    # ==================== 45 VÕ KỸ MỚI ====================

    # CẢNH GIỚI 1
    "thanh_phong_chuong": ("Thanh Phong Chưởng", "🍃", 1, 4, "Xuất chưởng nhanh như gió, gây sát thương nhẹ.", {"dmg": 1.3}),
    "bach_hac_quyen": ("Bạch Hạc Quyền", "🕊️", 1, 4, "Quyền pháp Bạch Hạc, tăng sức mạnh đòn đánh.", {"dmg": 1.5}),
    "hoa_son_chi": ("Hỏa Sơn Chỉ", "🌋", 1, 5, "Ngưng tụ linh lực vào đầu ngón tay, gây sát thương.", {"dmg": 1.4, "burn": (2, 0.20)}),
    "linh_khi_ho_than": ("Linh Khí Hộ Thân", "✨", 1, 5, "Tạo lá chắn linh khí giảm 15% sát thương trong 3 lượt.", {"ward": (3, 0.15)}),
    "tieu_dao_bo": ("Tiêu Dao Bộ", "👣", 1, 4, "Thân pháp nhẹ nhàng, né tránh và phản kích.", {"dmg": 0.8, "counter": (2, 0.3)}),
    "nhat_khi_quyen": ("Nhất Khí Quyền", "💨", 1, 4, "Dồn toàn bộ khí lực vào một quyền.", {"dmg": 1.7}),
    "thanh_tam_chu": ("Thanh Tâm Chú", "🧘", 1, 5, "Thanh lọc tâm thần, hồi phục sinh lực.", {"heal": 0.18}),
    "doc_xa_chuong": ("Độc Xà Chưởng", "🐍", 1, 5, "Chưởng mang độc tính, khiến đối thủ trúng độc 3 lượt.", {"dmg": 0.8, "poison": (3, 0.25)}),
    "kim_cuong_chi": ("Kim Cương Chỉ", "💎", 1, 4, "Chỉ lực xuyên thấu, bỏ qua một phần phòng thủ.", {"dmg": 1.6, "pierce": 0.2}),

    # CẢNH GIỚI 2
    "cuong_phong_kiem": ("Cuồng Phong Kiếm", "🌪️", 2, 5, "Kiếm khí cuồng phong liên tiếp tấn công.", {"dmg": 2.0}),
    "bang_phach_chuong": ("Băng Phách Chưởng", "❄️", 2, 5, "Hàn khí xâm nhập kinh mạch, làm chậm đối thủ.", {"dmg": 1.2, "slow": (2, 0.3)}),
    "xuyen_tam_chi": ("Xuyên Tâm Chỉ", "🎯", 2, 5, "Chỉ lực xuyên phá phòng ngự.", {"dmg": 1.8, "pierce": 0.3}),
    "huyet_anh_bo": ("Huyết Ảnh Bộ", "👤", 2, 5, "Di chuyển thần tốc, tăng sức mạnh trong 2 lượt.", {"enrage": (2, 1.2)}),
    "thien_tam_kiem": ("Thiên Tâm Kiếm", "⚔️", 2, 5, "Kiếm xuất từ tâm, gây sát thương lớn.", {"dmg": 2.1}),
    "am_sat_thuat": ("Ám Sát Thuật", "🌑", 2, 5, "Ẩn mình rồi tung đòn chí mạng.", {"dmg": 2.2, "crit": 0.2}),
    "hoa_van_chuong": ("Hỏa Vân Chưởng", "🔥", 2, 5, "Hỏa diễm thiêu đốt đối thủ.", {"dmg": 1.4, "burn": (3, 0.3)}),
    "thien_linh_quyet": ("Thiên Linh Quyết", "🌟", 2, 5, "Hấp thu linh khí trời đất để hồi phục.", {"heal": 0.25}),
    "pha_giap_tram": ("Phá Giáp Trảm", "🗡️", 2, 5, "Một kiếm phá giáp, làm suy yếu phòng thủ đối phương.", {"dmg": 1.5, "shred": (3, 0.25)}),

    # CẢNH GIỚI 3
    "long_tuong_bat_nha": ("Long Tượng Bát Nhã", "🐘", 3, 6, "Sức mạnh Long Tượng bùng nổ.", {"dmg": 2.5}),
    "van_kiem_quy_tong": ("Vạn Kiếm Quy Tông", "⚔️", 3, 6, "Vạn đạo kiếm khí đồng loạt xuất kích.", {"dmg": 2.7}),
    "huyen_bang_phong_an": ("Huyền Băng Phong Ấn", "🧊", 3, 6, "Băng phong kinh mạch, khiến đối thủ mất lượt.", {"dmg": 0.8, "stun": 1}),
    "thien_ma_giai_the": ("Thiên Ma Giải Thể", "👹", 3, 6, "Thiêu đốt tiềm năng, tăng 50% sức mạnh trong 2 lượt.", {"enrage": (2, 1.5)}),
    "cuu_chuyen_hoi_hon": ("Cửu Chuyển Hồi Hồn", "💚", 3, 6, "Vận chuyển sinh cơ, hồi 35% HP.", {"heal": 0.35}),
    "loi_than_no": ("Lôi Thần Nộ", "⚡", 3, 6, "Lôi điện bùng nổ, gây sát thương và choáng.", {"dmg": 2.0, "stun": 1}),
    "thien_dia_kiem_vuc": ("Thiên Địa Kiếm Vực", "🌌", 3, 6, "Kiếm vực bao phủ chiến trường, gây sát thương liên tục.", {"dmg": 1.8, "bleed": (2, 0.4)}),
    "huyet_hai_vo_bien": ("Huyết Hải Vô Biên", "🩸", 3, 6, "Huyết khí trùng thiên, hút sinh lực đối thủ.", {"dmg": 2.0, "drain": 0.45}),
    "bat_quai_ho_the": ("Bát Quái Hộ Thể", "☯️", 3, 6, "Bát quái hộ thân, giảm 45% sát thương trong 3 lượt.", {"ward": (3, 0.45)}),

    # CẢNH GIỚI 4
    "thien_hoa_phan_thien": ("Thiên Hỏa Phần Thiên", "☄️", 4, 7, "Thiên hỏa thiêu đốt đối thủ trong 4 lượt.", {"dmg": 2.0, "burn": (4, 0.45)}),
    "van_ly_truy_hon": ("Vạn Lý Truy Hồn", "👻", 4, 6, "Truy sát linh hồn, gây sát thương xuyên giáp.", {"dmg": 2.6, "pierce": 0.4}),
    "tu_la_huyet_tram": ("Tu La Huyết Trảm", "🩸", 4, 7, "Huyết kiếm chém xuống, gây trọng thương.", {"dmg": 3.0, "bleed": (3, 0.5)}),
    "thien_menh_ho_the": ("Thiên Mệnh Hộ Thể", "🔰", 4, 7, "Thiên mệnh gia trì, giảm 55% sát thương trong 3 lượt.", {"ward": (3, 0.55)}),
    "cuc_quang_than_toc": ("Cực Quang Thần Tốc", "⚡", 4, 6, "Tốc độ tăng vọt, cường hóa sức mạnh trong 3 lượt.", {"enrage": (3, 1.45)}),
    "vong_xuyen_chu": ("Vong Xuyên Chú", "💀", 4, 6, "Nguyền rủa đối thủ, làm suy yếu sức mạnh.", {"weaken": (4, 0.6)}),
    "thien_luan_huyet_an": ("Thiên Luân Huyết Ấn", "🔴", 4, 7, "Huyết ấn bùng nổ, hút máu đối thủ.", {"dmg": 2.5, "drain": 0.6}),
    "van_co_linh_hoa": ("Vạn Cổ Linh Hỏa", "🔥", 4, 7, "Linh hỏa bất diệt thiêu đốt sinh mệnh.", {"dmg": 2.2, "burn": (4, 0.5)}),
    "thien_khong_bien": ("Thiên Không Biến", "🌀", 4, 6, "Linh lực xoay chuyển, giảm hồi chiêu và hồi phục.", {"heal": 0.2, "cdr": (99, 0.2)}),

    # CẢNH GIỚI 5
    "vo_thuong_thien_kiem": ("Vô Thượng Thiên Kiếm", "🌠", 5, 8, "Thiên kiếm giáng thế, xuyên phá mọi phòng ngự.", {"dmg": 3.8, "pierce": 0.5}),
    "bat_phuong_diệt_the": ("Bát Phương Diệt Thế", "💥", 5, 8, "Sức mạnh hủy diệt bát phương.", {"dmg": 4.0}),
    "luan_hoi_chuyen_sinh": ("Luân Hồi Chuyển Sinh", "♻️", 5, 8, "Luân hồi sinh cơ, hồi phục 60% HP.", {"heal": 0.6}),
    "thien_phat_than_lôi": ("Thiên Phạt Thần Lôi", "🌩️", 5, 8, "Thần lôi giáng phạt, gây sát thương và choáng.", {"dmg": 3.0, "stun": 1}),
    "vo_cuc_than_the": ("Vô Cực Thần Thể", "🔱", 5, 8, "Thần thể bất hoại, giảm 65% sát thương trong 3 lượt.", {"ward": (3, 0.65)}),
    "ma_than_hang_the": ("Ma Thần Hàng Thế", "😈", 5, 8, "Ma thần nhập thể, sức mạnh tăng gấp đôi trong 2 lượt.", {"enrage": (2, 2.0)}),
    "tinh_than_vo_tan": ("Tinh Thần Vô Tận", "🌌", 5, 8, "Hấp thu tinh thần lực, hồi phục và giảm hồi chiêu.", {"heal": 0.4, "cdr": (99, 0.25)}),
    "hon_don_huyet_te": ("Hỗn Độn Huyết Tế", "🩸", 5, 8, "Tế luyện huyết khí, gây sát thương và hút sinh lực.", {"dmg": 3.2, "drain": 0.7}),
    "van_gioi_phong_than": ("Vạn Giới Phong Thần", "👑", 5, 8, "Uy áp vạn giới, khóa năng lực đối thủ và gây sát thương cực mạnh.", {"dmg": 3.5, "lock": 2}),

    # ==================== ĐỢT VÕ KỸ MỚI (15) ====================

    # CẢNH GIỚI 1
    "toai_thach_quyen": ("Toái Thạch Quyền", "🪨", 1, 4, "Quyền lực đập nát đá tảng, xuyên một phần phòng thủ.", {"dmg": 1.6, "pierce": 0.15}),
    "thanh_lien_ho_the": ("Thanh Liên Hộ Thể", "🪷", 1, 5, "Hoa sen xanh bao bọc, giảm 25% sát thương trong 2 lượt.", {"ward": (2, 0.25)}),
    "xich_duoc_chi": ("Xích Dược Chỉ", "🧪", 1, 5, "Chỉ lực mang độc, độc phát 3 lượt.", {"dmg": 0.9, "poison": (3, 0.3)}),

    # CẢNH GIỚI 2
    "luu_van_kiem": ("Lưu Vân Kiếm", "☁️", 2, 5, "Kiếm như mây trôi, dễ gây chí mạng.", {"dmg": 1.7, "crit": 0.15}),
    "han_bang_tram": ("Hàn Băng Trảm", "🧊", 2, 5, "Kiếm khí băng giá, làm chậm đối thủ.", {"dmg": 1.6, "slow": (2, 0.35)}),
    "nghich_mach_quyet": ("Nghịch Mạch Quyết", "🔄", 2, 5, "Đảo ngược kinh mạch, hồi 22% HP và tăng sức mạnh 2 lượt.", {"heal": 0.22, "enrage": (2, 1.15)}),

    # CẢNH GIỚI 3
    "kim_cang_phan_no": ("Kim Cang Phẫn Nộ", "🦁", 3, 6, "Kim Cang nổi giận, gây sát thương và phản đòn.", {"dmg": 1.8, "counter": (2, 0.4)}),
    "tram_hon_kiem": ("Trảm Hồn Kiếm", "🌙", 3, 6, "Kiếm chém vào hồn phách, xuyên giáp và gây chảy máu.", {"dmg": 2.2, "pierce": 0.3, "bleed": (2, 0.35)}),
    "huyen_vu_phong_toa": ("Huyền Vụ Phong Tỏa", "🌫️", 3, 6, "Sương mù huyền bí khóa mana và làm đối thủ yếu đi.", {"dmg": 1.2, "lock": 1, "weaken": (2, 0.8)}),

    # CẢNH GIỚI 4
    "liet_duong_than_chuong": ("Liệt Dương Thần Chưởng", "☀️", 4, 7, "Chưởng lực như mặt trời, thiêu đốt dữ dội.", {"dmg": 2.4, "burn": (3, 0.5)}),
    "huyen_vu_pha_giap": ("Huyền Vũ Phá Giáp", "🐢", 4, 6, "Phá nát phòng thủ đối phương.", {"dmg": 2.0, "shred": (3, 0.4)}),
    "cuu_thien_ho_phap": ("Cửu Thiên Hộ Pháp", "🛐", 4, 7, "Hồi 25% HP và giảm 45% sát thương trong 2 lượt.", {"heal": 0.25, "ward": (2, 0.45)}),

    # CẢNH GIỚI 5
    "thai_so_kiem_quyet": ("Thái Sơ Kiếm Quyết", "🌅", 5, 8, "Kiếm ý nguyên thủy, xuyên phá phòng ngự và gây chảy máu.", {"dmg": 3.4, "pierce": 0.4, "bleed": (3, 0.5)}),
    "chung_yen_dai_phap": ("Chung Yên Đại Pháp", "🌑", 5, 8, "Đại pháp chung kết, gây sát thương lớn và choáng đối thủ.", {"dmg": 3.2, "stun": 1}),
    "van_dao_quy_nhat": ("Vạn Đạo Quy Nhất", "🔆", 5, 8, "Vạn đạo hội tụ, hồi 30% HP, tăng sức mạnh và giảm hồi chiêu.", {"heal": 0.3, "enrage": (3, 1.3), "cdr": (99, 0.2)}),
}
BY_TIER = {t: [k for k, v in ARTS.items() if v[2] == t] for t in range(1, 6)}

SCHEMA = """
CREATE TABLE IF NOT EXISTS bk_cp_state(uid INTEGER PRIMARY KEY, points INTEGER DEFAULT 0, total_points INTEGER DEFAULT 0,
    rolls INTEGER DEFAULT 0, pity INTEGER DEFAULT 0, equipped TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS bk_cp_owned(uid INTEGER, art_id TEXT, level INTEGER DEFAULT 1, PRIMARY KEY(uid, art_id));
"""


async def init() -> None:
    async with connect() as db:
        await db.executescript(SCHEMA)


def art_label(art_id: str, level: int | None = None) -> str:
    n, e, t, *_ = ARTS[art_id]
    return f"{TIER_EMOJI[t]} {e} **{n}**" + (f" (Cấp {level})" if level else "")


def scaled_fx(fx: dict, level: int) -> dict:
    k = 1 + LEVEL_BONUS * (level - 1)
    out = dict(fx)
    if "dmg" in out:
        out["dmg"] = out["dmg"] * k
    if "heal" in out:
        out["heal"] = min(0.9, out["heal"] * k)
    if "ward" in out:
        out["ward"] = (out["ward"][0], min(0.8, out["ward"][1] * k))
    return out


def art_for_fighter(art_id: str, level: int) -> dict:
    n, e, t, cd, _desc, fx = ARTS[art_id]
    return {"id": art_id, "name": n, "emoji": e, "tier": t, "cd": cd, "fx": scaled_fx(fx, level)}


def art_text(art_id: str, level: int = 1) -> str:
    n, e, t, cd, desc, _fx = ARTS[art_id]
    return f"{art_label(art_id, level)} • {TIER_NAMES[t]} • hồi chiêu {cd} lượt\n-# {desc}"


# ---------------------------------------------------------------- điểm chiến đấu
def kill_points(rarity: int, zone_index: int) -> int:
    r = max(0, min(len(POINTS_BY_RARITY) - 1, int(rarity)))
    return POINTS_BY_RARITY[r] + POINTS_PER_ZONE * max(0, zone_index)


async def award(db, uid: int, points: int) -> int:
    """Cộng điểm chiến đấu trong transaction đang mở."""
    if points <= 0:
        return 0
    await db.execute(
        "INSERT INTO bk_cp_state(uid, points, total_points) VALUES (?,?,?) "
        "ON CONFLICT(uid) DO UPDATE SET points=points+excluded.points, total_points=total_points+excluded.total_points",
        (uid, points, points))
    return points


# ---------------------------------------------------------------- truy vấn
async def get_state(uid: int) -> dict:
    async with connect() as db:
        st = await one(db, "SELECT * FROM bk_cp_state WHERE uid=?", (uid,))
        owned = await many(db, "SELECT art_id, level FROM bk_cp_owned WHERE uid=?", (uid,))
    st = dict(st) if st else {"uid": uid, "points": 0, "total_points": 0, "rolls": 0, "pity": 0, "equipped": ""}
    own = {r["art_id"]: r["level"] for r in owned if r["art_id"] in ARTS}
    order = sorted(own, key=lambda k: (-ARTS[k][2], ARTS[k][0]))
    return {**st, "owned": own, "order": order}


async def attach(db, uid: int, fighter) -> None:
    """Gắn công pháp đang trang bị của người chơi vào Fighter (gọi ngay sau fighter_from_profile)."""
    r = await one(db, "SELECT s.equipped AS eq, o.level AS lv FROM bk_cp_state s "
                      "LEFT JOIN bk_cp_owned o ON o.uid=s.uid AND o.art_id=s.equipped WHERE s.uid=?", (uid,))
    if r and r["eq"] in ARTS and r["lv"]:
        fighter.art = art_for_fighter(r["eq"], r["lv"])
        fighter.art_cd = 1.0


# ---------------------------------------------------------------- roll
def _pick_tier(rng: random.Random, pity: int) -> int:
    if pity + 1 >= PITY_T4:
        # đến ngưỡng bảo đảm: bậc 4, vẫn có cơ hội trúng bậc 5 theo tỉ lệ tương đối
        return 5 if rng.random() < TIER_RATES[4][1] / (TIER_RATES[3][1] + TIER_RATES[4][1]) else 4
    x = rng.random() * sum(w for _, w in TIER_RATES)
    for tier, w in TIER_RATES:
        x -= w
        if x < 0:
            return tier
    return 1


async def roll(uid: int, n: int = 1, rng: random.Random | None = None) -> dict:
    if n not in (1, 10):
        raise GameError("Chỉ roll 1 hoặc 10 lần.")
    rng = rng or random.Random()
    now = _now()
    cost = ROLL_COST * n
    async with guard(uid):
        async with tx() as db:
            st = await one(db, "SELECT * FROM bk_cp_state WHERE uid=?", (uid,))
            have = st["points"] if st else 0
            if have < cost:
                raise GameError(f"Không đủ điểm chiến đấu (cần **{cost:,}**, có **{have:,}**). Hãy đi giết quái!")
            pity = st["pity"]
            equipped = st["equipped"]
            results, refund = [], 0
            for _ in range(n):
                tier = _pick_tier(rng, pity)
                pity = 0 if tier >= 4 else pity + 1
                art_id = rng.choice(BY_TIER[tier])
                cur = await one(db, "SELECT level FROM bk_cp_owned WHERE uid=? AND art_id=?", (uid, art_id))
                if not cur:
                    await db.execute("INSERT INTO bk_cp_owned(uid, art_id, level) VALUES (?,?,1)", (uid, art_id))
                    results.append((art_id, "new", 1))
                    if not equipped:
                        equipped = art_id
                elif cur["level"] < MAX_ART_LEVEL:
                    await db.execute("UPDATE bk_cp_owned SET level=level+1 WHERE uid=? AND art_id=?", (uid, art_id))
                    results.append((art_id, "up", cur["level"] + 1))
                else:
                    refund += int(ROLL_COST * DUP_REFUND)
                    results.append((art_id, "max", cur["level"]))
            await db.execute("UPDATE bk_cp_state SET points=points-?+?, rolls=rolls+?, pity=?, equipped=? WHERE uid=?",
                             (cost, refund, n, pity, equipped, uid))
    return {"results": results, "refund": refund, "cost": cost}


def roll_text(res: dict) -> str:
    tag = {"new": "🆕 MỚI", "up": "⬆️ lên cấp", "max": "♻️ trùng (hoàn điểm)"}
    rs = sorted(res["results"], key=lambda r: -ARTS[r[0]][2])
    lines = [f"{art_label(a, lv)} — {tag[k]}" for a, k, lv in rs]
    if len(lines) > 6:                      # x10: chỉ liệt kê các món đáng chú ý
        top = [l for l, (a, _, _) in zip(lines, rs) if ARTS[a][2] >= 3]
        counts = {}
        for a, _, _ in rs:
            counts[ARTS[a][2]] = counts.get(ARTS[a][2], 0) + 1
        summary = " • ".join(f"{TIER_EMOJI[t]} {counts[t]}" for t in sorted(counts, reverse=True))
        lines = [f"Kết quả: {summary}"] + top
    head = f"🎲 Roll x{len(res['results'])} (−{res['cost']:,} điểm" + (f", hoàn +{res['refund']:,}" if res["refund"] else "") + ")"
    return head + "\n" + "\n".join(lines)


async def equip(uid: int, art_id: str) -> str:
    if art_id not in ARTS:
        raise GameError("Công pháp không tồn tại.")
    async with guard(uid):
        async with tx() as db:
            if not await one(db, "SELECT 1 FROM bk_cp_owned WHERE uid=? AND art_id=?", (uid, art_id)):
                raise GameError("Bạn chưa sở hữu công pháp này.")
            await db.execute("INSERT INTO bk_cp_state(uid, equipped) VALUES (?,?) "
                             "ON CONFLICT(uid) DO UPDATE SET equipped=excluded.equipped", (uid, art_id))
    return f"📖 Đã trang bị công pháp {art_label(art_id)}."
