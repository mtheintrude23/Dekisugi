from PIL import Image, ImageDraw
from .assets import font, safe_text
from ..config import IMAGE_CACHE_DIR
from ..constants import BUILDINGS
from . import pixel_art as pa
import hashlib, random


def render_building(kind, level):
    """Ảnh một công trình theo cùng phong cách pixel-art với bản đồ vương quốc."""
    spec = BUILDINGS.get(kind, {"name": kind})
    key = f"{kind}-{level}-pixel-v2"
    IMAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = IMAGE_CACHE_DIR / f"building-{hashlib.sha256(key.encode()).hexdigest()[:20]}.png"
    if path.exists():
        return path
    scale, ww, wh = 3, 140, 107
    world = Image.new("RGB", (ww, wh), pa.GRASS[0])
    pa.paint_grass(world, random.Random(hashlib.sha256(kind.encode()).digest()[0]))
    d = ImageDraw.Draw(world)
    for x, y, k in [(10, 36, 0), (130, 40, 2), (122, 100, 1), (14, 98, 3)]:
        pa.tree(d, x, y, k)
    pa.draw_building(d, ww // 2, 92, kind, level)
    im = world.resize((ww * scale, wh * scale), Image.Resampling.NEAREST).convert("RGBA")
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    o = ImageDraw.Draw(ov)
    o.rounded_rectangle((12, 8, 408, 70), radius=8, fill=(22, 30, 40, 225), outline=(224, 184, 96, 255), width=2)
    o.text((24, 11), safe_text(spec["name"], kind), font=font(26), fill=(255, 230, 175))
    lvl = int(level)
    o.text((24, 42), f"Cấp {lvl} • {'Cổ kính' if lvl >= 5 else 'Đang phát triển' if lvl >= 3 else 'Sơ khai'}", font=font(16), fill="white")
    o.rounded_rectangle((12, 282, 408, 312), radius=6, fill=(22, 30, 40, 225), outline=(224, 184, 96, 255), width=2)
    o.text((22, 288), safe_text(spec.get("effect", "")), font=font(14), fill=(210, 220, 210))
    Image.alpha_composite(im, ov).convert("RGB").save(path, optimize=True)
    return path
