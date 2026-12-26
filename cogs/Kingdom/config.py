from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
ASSETS_DIR = BASE_DIR / "assets"
CACHE_DIR = BASE_DIR / "cache"
DB_PATH = DATA_DIR / "kingdom.db"
IMAGE_CACHE_DIR = CACHE_DIR / "images"
MAX_GIF_BYTES = 7_500_000
OFFLINE_CAP_SECONDS = 72 * 3600
PREFIX = "z"
# Chỉ còn một lệnh mở menu (`kingdom`, hoặc /kingdom); mọi thao tác khác là nút bấm.
COMMAND_PREFIX = ""
