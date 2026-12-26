from PIL import Image, ImageDraw
from .assets import font, safe_text
from ..config import IMAGE_CACHE_DIR
import hashlib
COLORS={"plains":(123,157,91),"forest":(48,99,61),"mountain":(130,132,132),"river":(63,132,175),"lake":(47,111,160),"ruins":(140,104,82),"coast":(79,137,129),"unknown":(45,55,58)}
def render_map(tiles, kingdom_name="Vương quốc", size=(800,650), buildings=None):
    key=hashlib.sha256(repr((kingdom_name,tiles,buildings)).encode()).hexdigest()[:20]; IMAGE_CACHE_DIR.mkdir(parents=True,exist_ok=True)
    path=IMAGE_CACHE_DIR/f"map-{key}.png"
    if path.exists():return path
    im=Image.new("RGB",size,(23,35,42)); d=ImageDraw.Draw(im)
    d.text((20,14),f"BẢN ĐỒ • {safe_text(kingdom_name,'Vương quốc')}",font=font(24),fill=(245,223,167))
    if not tiles:
        d.text((20,65),"Chưa có dữ liệu bản đồ",font=font(18),fill=(225,225,215)); im.save(path,optimize=True); return path
    min_x=min(int(t["x"]) for t in tiles); max_x=max(int(t["x"]) for t in tiles)
    min_y=min(int(t["y"]) for t in tiles); max_y=max(int(t["y"]) for t in tiles)
    cols=max_x-min_x+1; rows=max_y-min_y+1
    cell=max(12,min(44,(size[0]-80)//max(1,cols),(size[1]-100)//max(1,rows)))
    origin_x=(size[0]-cols*cell)//2; origin_y=65+(size[1]-80-rows*cell)//2
    for t in tiles:
        x=origin_x+(int(t["x"])-min_x)*cell; y=origin_y+(int(t["y"])-min_y)*cell
        terrain=t["terrain"] if t["explored"] else "unknown"
        color=COLORS.get(terrain,COLORS["plains"])
        d.rectangle((x,y,x+cell-2,y+cell-2),fill=color,outline=(26,39,38),width=2)
        if t["explored"] and cell >= 26:
            glyph={"forest":"♣","mountain":"▲","river":"≈","lake":"~","ruins":"⌂"}.get(terrain,"·")
            d.text((x+12,y+8),glyph,font=font(20),fill=(236,232,201))
            if t.get("resource"):d.ellipse((x+29,y+28,x+37,y+36),fill=(255,213,92))
    for building in buildings or []:
        if (int(building.get("x",0)),int(building.get("y",0))) not in {(int(t["x"]),int(t["y"])) for t in tiles if t.get("explored")}:
            continue
        bx=origin_x+(int(building.get("x",0))-min_x)*cell; by=origin_y+(int(building.get("y",0))-min_y)*cell
        if cell >= 22:
            d.rectangle((bx+cell//3,by+cell//3,bx+2*cell//3,by+2*cell//3),fill=(235,204,124),outline=(45,43,35),width=1)
    im.save(path,optimize=True);return path
