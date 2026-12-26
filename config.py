from typing import Set, Optional
import discord
import os
from dotenv import load_dotenv

load_dotenv()

INTENTS = discord.Intents.all()
ALLOWED_MENTIONS = discord.AllowedMentions(everyone=False, replied_user=False, roles=False)

# Người chủ sở hữu bot
# Chỉ định ID của người dùng Discord mà bạn muốn cấp quyền sở hữu cho bot của mình.
OWNER_IDS: Set[int] = {1219514896778133594}
LOTTERY_CHANNEL_ID = 0
LOTTERY_INTERVAL_HOURS = 0
DRAW_INTERVAL_SECONDS = 15
TIMEZONE = "Asia/Ho_Chi_Minh"

TICKET_PRICE = 100000
MAX_TICKETS_PER_PURCHASE = 20
TICKET_LENGTH = 6

PRIZE_STRUCTURE = [
    {"key": "giai_8", "name": "Giải tám", "count": 1, "digits": 2},
    {"key": "giai_7", "name": "Giải bảy", "count": 1, "digits": 3},
    {"key": "giai_6", "name": "Giải sáu", "count": 3, "digits": 4},
    {"key": "giai_5", "name": "Giải năm", "count": 1, "digits": 4},
    {"key": "giai_4", "name": "Giải tư", "count": 7, "digits": 5},
    {"key": "giai_3", "name": "Giải ba", "count": 2, "digits": 5},
    {"key": "giai_2", "name": "Giải nhì", "count": 1, "digits": 5},
    {"key": "giai_1", "name": "Giải nhất", "count": 1, "digits": 5},
    {"key": "dac_biet", "name": "Giải đặc biệt", "count": 1, "digits": 6},
]

PRIZES = {
    "giai_8": 200000, "giai_7": 300000, "giai_6": 500000,
    "giai_5": 1000000, "giai_4": 3000000, "giai_3": 10000000,
    "giai_2": 20000000, "giai_1": 30000000, "dac_biet": 2000000000,
}

DATABASE_PATH = "Soxo/data/lottery.db"
# Bot sẽ chơi gì?
ACTIVITY_NAME = "A little knowledge can solve a big problem"


# Style tên hiển thị của bot trong từng server (font / hiệu ứng / màu).
# LƯU Ý: đây là tính năng KHÔNG có trong tài liệu chính thức của Discord (endpoint
# PATCH /guilds/{id}/members/@me nhận thêm display_name_*), có thể bị Discord đổi/chặn bất cứ lúc nào.
# Bot chỉ log cảnh báo nếu lỗi, không ảnh hưởng hoạt động chính.
# font_id  : 1 Tempo, 3 Sakura, 4 Jellybean, 6 Modern, 7 Medieval, 8 8bit, 10 Vampyre, 11 Default
# effect_id: 1 Solid, 2 Gradient (2 màu), 3 Neon, 4 Toon, 5 Pop, 6 Glow
# colors   : ghi dạng hex, ví dụ "#FFCF67" (bot tự đổi sang số thập phân)
DISPLAY_NAME_STYLE_ENABLED: bool = True

# ID font chữ (xem bảng font_id ở trên)
DISPLAY_NAME_FONT_ID: int = 3

# ID hiệu ứng (xem bảng effect_id ở trên)
DISPLAY_NAME_EFFECT_ID: int = 3

# Màu chữ, ghi dạng hex như "#FFE0E7" (Gradient cần 2 màu, các hiệu ứng khác dùng 1 màu)
DISPLAY_NAME_COLORS: list = ["#FFCF67", "#D3321D"]

# Payload gửi lên Discord (tự đổi hex -> số thập phân, không cần sửa)
DISPLAY_NAME_STYLE = {
    "display_name_font_id": DISPLAY_NAME_FONT_ID,
    "display_name_effect_id": DISPLAY_NAME_EFFECT_ID,
    "display_name_colors": [int(c.lstrip("#"), 16) for c in DISPLAY_NAME_COLORS],
}

# Emoji biểu thị "thành công" trong các câu lệnh!
GREEN_TICK = "✅"

# Emoji biểu thị "thất bại" trong các câu lệnh!
RED_TICK = "❌"


## Format cho giá cả
# name: str = tên hàng hóa
# price: int = giá bình thường
# sale: int | None = giá khuyến mãi nếu có
# last_price: giá cuối cùng (giá sau khi giảm giá)

# Format được sử dụng khi không có khuyến mãi
PRICE_FORMAT_NOT_SALE = "> `{name}` **{last_price:,} VNĐ**"

# Format được sử dụng khi có khuyến mãi
PRICE_FORMAT_SALE = "> `{name}` <:emoji_53:1554128200760823818> ~~**{price:,} VNĐ**~~ <:emoji_53:1554128200760823818> **{sale:,} VNĐ**"

# Màu sắc của embed (trắng)
EMBED_COLOR = discord.Color.from_rgb(255, 255, 255)


## ==================== HỆ THỐNG TICKET ==================== ##

# ID category chứa các channel ticket mua hàng (bắt buộc, điền trong file .env)
TICKET_CATEGORY_ID: Optional[int] = int(os.getenv('TICKET_CATEGORY_ID')) if os.getenv('TICKET_CATEGORY_ID') else None

# ID role của nhân viên/admin được tự động thêm vào ticket để xác nhận thanh toán (không bắt buộc)
TICKET_STAFF_ROLE_ID: Optional[int] = int(os.getenv('TICKET_STAFF_ROLE_ID')) if os.getenv('TICKET_STAFF_ROLE_ID') else None

# Thời gian (giây) một ticket chưa thanh toán sẽ tự động bị đóng, None = không tự đóng
TICKET_TIMEOUT: Optional[int] = 30 * 60

# Tên channel ticket, {id} sẽ được thay bằng ID đơn hàng
TICKET_CHANNEL_NAME = "ticket-{id}"

# Số giây giữa mỗi lần bot tự động gọi API PayOS/SePay để kiểm tra xem đơn hàng
# đã được thanh toán hay chưa (chạy nền trong mỗi ticket, không cần khách/staff bấm nút).
# Đừng đặt quá thấp để tránh bị cổng thanh toán giới hạn tần suất gọi API (rate limit).
PAYMENT_AUTO_CHECK_INTERVAL: int = int(os.getenv('PAYMENT_AUTO_CHECK_INTERVAL') or 15)


## ==================== CỔNG THANH TOÁN (PAYOS / SEPAY) ==================== ##
# Bot sẽ tự động dùng PayOS nếu đủ 3 biến PAYOS_*, nếu không sẽ dùng SePay nếu đủ biến SEPAY_*.
# Chỉ cần điền 1 trong 2 bộ biến môi trường bên dưới (trong file .env).

PAYOS_CLIENT_ID: Optional[str] = os.getenv('PAYOS_CLIENT_ID') or None
PAYOS_API_KEY: Optional[str] = os.getenv('PAYOS_API_KEY') or None
PAYOS_CHECKSUM_KEY: Optional[str] = os.getenv('PAYOS_CHECKSUM_KEY') or None

SEPAY_API_TOKEN: Optional[str] = os.getenv('SEPAY_API_TOKEN') or None
SEPAY_ACCOUNT_NUMBER: Optional[str] = os.getenv('SEPAY_ACCOUNT_NUMBER') or None
SEPAY_ACCOUNT_NAME: Optional[str] = os.getenv('SEPAY_ACCOUNT_NAME') or None
# Mã ngân hàng theo chuẩn SePay/Napas, ví dụ: MBBank -> "MB", Vietcombank -> "VCB"
SEPAY_BANK_CODE: Optional[str] = os.getenv('SEPAY_BANK_CODE') or None


def get_payment_provider_name() -> Optional[str]:
    """Tự động chọn cổng thanh toán (payos/sepay) dựa trên biến môi trường đã cấu hình.
    Trả về ``None`` nếu chưa cấu hình cổng thanh toán nào."""
    payos_ok = bool(PAYOS_CLIENT_ID and PAYOS_API_KEY and PAYOS_CHECKSUM_KEY)
    sepay_ok = bool(SEPAY_ACCOUNT_NUMBER and SEPAY_BANK_CODE)

    # Nếu cấu hình đủ cả hai, có thể ép chọn bằng PAYMENT_PROVIDER=payos|sepay
    forced = (os.getenv('PAYMENT_PROVIDER') or '').strip().lower()
    if forced == 'payos' and payos_ok:
        return 'payos'
    if forced == 'sepay' and sepay_ok:
        return 'sepay'

    # Mặc định: có PayOS thì dùng PayOS, không thì dùng SePay nếu có
    if payos_ok:
        return 'payos'

    if sepay_ok:
        return 'sepay'

    return None