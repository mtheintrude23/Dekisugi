"""Cấu hình hệ thống Virtual Stock Market. Không hardcode token: dùng biến môi trường."""
import os
from decimal import Decimal

# Dùng chung bank.db với bank.py (cùng file => nạp/rút chạy trong MỘT transaction SQLite).
BANK_DB = os.environ.get("BANK_DB", "/home/container/bank.db")

# Tỉ giá quy đổi: 1 ZenCash = ? VND (giá cổ phiếu tính bằng VND, ví ngân hàng tính bằng ZenCash).
ZEN_TO_VND = Decimal(os.environ.get("TRADING_ZEN_TO_VND", "10000000"))
USDT_TO_VND = Decimal(os.environ.get("TRADING_USDT_TO_VND", "27986"))

FEE_PERCENT_STOCK = Decimal(os.environ.get("TRADING_FEE_STOCK", "0.10"))   # % mỗi lệnh
FEE_PERCENT_CRYPTO = Decimal(os.environ.get("TRADING_FEE_CRYPTO", "0.10"))
DEPOSIT_MIN = 1_000          # ZenCash
OWNER_IDS_ENV = "1219514896778133594"   # danh sách user id admin, cách nhau bởi dấu phẩy

# Nguồn giá: "yahoo" (mặc định, giá thật có thể trễ) | "http" (API riêng) | "simulated" (chỉ để thử, luôn gắn nhãn).
DATA_SOURCE = os.environ.get("TRADING_DATA_SOURCE", "yahoo")
API_URL = os.environ.get("TRADING_API_URL", "")
API_TOKEN = os.environ.get("TRADING_API_TOKEN", "")
CACHE_TTL = 20               # giây
STALE_AFTER = 180            # quá số giây này thì khóa đặt lệnh
RETRY_AFTER_FAIL = 30        # sau khi lỗi, không gọi lại mã đó trong N giây
HTTP_TIMEOUT = 8
MIN_FETCH_INTERVAL = 10      # giây giữa 2 lần gọi API

# Lô giao dịch theo sàn (cấu hình được; kiểm tra lại theo quy định hiện hành).
LOT_SIZE = {"HOSE": 100, "HNX": 100, "UPCOM": 100}
PRICE_LIMIT_PCT = {"HOSE": Decimal("7"), "HNX": Decimal("10"), "UPCOM": Decimal("15")}

# Danh mục mẫu: (mã, tên, sàn, giá tham chiếu VND). Sàn phải được xác minh từ nguồn dữ liệu thật.
STOCKS = [
    # Cổ phiếu doanh nghiệp
    ("SSI", "SSI Securities", "HOSE", 34000),
    ("MWG", "Thế Giới Di Động", "HOSE", 75000),
    ("VIC", "Vingroup", "HOSE", 180000),
    ("VHM", "Vinhomes", "HOSE", 95000),

    # Ngân hàng giữ lại
    ("MBB", "MB Bank", "HOSE", 27000),
    ("VPB", "VPBank", "HOSE", 25000),
    ("TCB", "Techcombank", "HOSE", 34000),

    # Dầu thô - Yahoo Finance
    ("CL=F", "Dầu thô chuẩn Mỹ", "NYMEX", 65.0),
    ("BZ=F", "Dầu thô thế giới", "ICE", 70.0),
]

BANK_SYMBOLS = {"MBB", "VPB", "TCB"}
DEFAULT_SYMBOL = "SSI"          # tối đa 25 mã tổng cộng (giới hạn ô chọn của Discord): 20 cổ phiếu + 5 crypto
# (mã, tên, giá tham chiếu USDT)
CRYPTOS = [
    ("BTC", "Bitcoin", 65000),
    ("ETH", "Ethereum", 3200),
    ("BNB", "BNB", 580),
    ("SOL", "Solana", 150),
    ("XRP", "XRP", 0.55),
    ("LTC", "Litecoin", 85),
]