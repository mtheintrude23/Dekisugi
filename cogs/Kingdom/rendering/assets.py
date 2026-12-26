from pathlib import Path
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont
from ..config import ASSETS_DIR, CACHE_DIR
def ensure_dirs():
    for p in (ASSETS_DIR/"fonts",ASSETS_DIR/"icons",ASSETS_DIR/"terrain",ASSETS_DIR/"buildings",ASSETS_DIR/"units",ASSETS_DIR/"effects",ASSETS_DIR/"backgrounds",CACHE_DIR/"images"): p.mkdir(parents=True,exist_ok=True)
    prune_image_cache()

def prune_image_cache(max_files=250, max_bytes=80*1024*1024):
    """Keep the render cache bounded by deleting the oldest generated images first."""
    folder=CACHE_DIR/"images"
    if not folder.exists(): return
    files=sorted((p for p in folder.iterdir() if p.is_file() and p.name != ".gitkeep"),key=lambda p:p.stat().st_mtime)
    total=sum(p.stat().st_size for p in files)
    while files and (len(files)>max_files or total>max_bytes):
        old=files.pop(0)
        try:
            total-=old.stat().st_size
            old.unlink()
        except OSError:
            continue
@lru_cache(maxsize=32)
def font(size=18):
    candidates=[ASSETS_DIR/"fonts"/"DejaVuSans.ttf",Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf")]
    for p in candidates:
        if p.exists():
            try:return ImageFont.truetype(str(p),size)
            except OSError:pass
    return ImageFont.load_default()
@lru_cache(maxsize=64)
def load_image(path):
    try:return Image.open(path).convert("RGBA")
    except Exception:return None
def rounded(draw,box,radius,fill,outline=None,width=1):
    draw.rounded_rectangle(box,radius=radius,fill=fill,outline=outline,width=width)
def safe_text(text, fallback=""):
    """Bỏ emoji/ký tự mà DejaVu Sans không vẽ được (sẽ hiện thành ô vuông) khỏi ảnh PNG."""
    out="".join(ch for ch in str(text) if ord(ch)<0x1F000 and ord(ch) not in (0x200D,0xFE0F,0x26D3))
    out=" ".join(out.split())
    return out or fallback
def fit_text(draw,text,xy,max_width,font_obj,fill):
    text=str(text)
    while len(text)>1 and draw.textbbox(xy,text,font=font_obj)[2]-xy[0]>max_width:
        text=text[:-2].rstrip()+"…"
    draw.text(xy,text,font=font_obj,fill=fill)


def composite_layer(base, layer, xy=(0, 0), mask=None):
    """Alpha-composite a sprite layer without mutating the cached source image."""
    result = base.copy().convert("RGBA")
    if mask is None:
        result.alpha_composite(layer.convert("RGBA"), dest=xy)
    else:
        result.paste(layer.convert("RGBA"), xy, mask)
    return result

def resize_image(image, size):
    """Resize with a high-quality filter and preserve alpha transparency."""
    return image.resize(size, Image.Resampling.LANCZOS)

def load_sprite(path, size=(96, 96), color=(110, 122, 118, 255)):
    """Load a local sprite or return a generated, visibly distinct fallback tile."""
    image = load_image(str(path))
    if image is not None:
        return resize_image(image, size)
    fallback = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(fallback)
    draw.rounded_rectangle((3, 3, size[0]-4, size[1]-4), radius=max(4, size[0]//10), fill=color, outline=(235, 215, 170, 255), width=2)
    draw.line((size[0]//4, size[1]//2, size[0]*3//4, size[1]//2), fill=(245, 235, 210, 255), width=2)
    return fallback
