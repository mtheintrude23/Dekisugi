from PIL import Image, ImageDraw
from .assets import font, safe_text
from ..config import IMAGE_CACHE_DIR
import hashlib
def render_card(title,lines,size=(700,400)):
    """Vẽ thẻ thông tin, lưu PNG vào cache và trả về đường dẫn file."""
    title=safe_text(title); lines=[safe_text(l) for l in lines[:12]]
    key=hashlib.sha256(repr((title,lines,size)).encode()).hexdigest()[:24]
    IMAGE_CACHE_DIR.mkdir(parents=True,exist_ok=True); path=IMAGE_CACHE_DIR/f"card-{key}.png"
    if path.exists():return path
    im=Image.new("RGB",size,(22,34,42));d=ImageDraw.Draw(im)
    d.rounded_rectangle((12,12,size[0]-12,size[1]-12),radius=22,fill=(35,51,57),outline=(197,161,89),width=3)
    d.text((32,28),title,font=font(30),fill=(255,225,159))
    y=85
    for line in lines:
        d.text((35,y),line[:70],font=font(19),fill=(231,235,224));y+=26
    im.save(path,optimize=True);return path
