from PIL import Image, ImageDraw, ImageFilter
from .assets import font
from ..config import IMAGE_CACHE_DIR, MAX_GIF_BYTES
from .kingdom_renderer import render_kingdom_image
import hashlib, math, random


def _save_frames(frames, path, duration=130):
    if not frames:
        raise ValueError('GIF cần ít nhất một khung hình')
    working = list(frames)
    while True:
        palette_frames = [f.convert('RGB').quantize(colors=128, method=Image.Quantize.MEDIANCUT) for f in working]
        palette_frames[0].save(path, save_all=True, append_images=palette_frames[1:], duration=duration,
                               loop=0, optimize=True, disposal=2)
        if path.stat().st_size <= MAX_GIF_BYTES or len(working) <= 4:
            return path
        working = working[::2]
        duration *= 2


def render_citadel_gif(data, resources, buildings, frames_count=16):
    frames_count = max(8, int(frames_count) // 2 * 2)  # số chẵn để nhịp chân/cuốc lặp khít
    signature = repr((data, resources, [(b.get('kind'), b.get('level')) for b in buildings], 'realm-gif-walk-v6'))
    key = hashlib.sha256(signature.encode()).hexdigest()[:20]
    IMAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = IMAGE_CACHE_DIR / f'citadel-{key}.gif'
    if path.exists():
        return path
    frames = []
    rng = random.Random(int(key[:8], 16))
    particles = [(rng.randrange(30, 870), rng.randrange(120, 500), rng.randrange(8, 30), rng.random()*math.tau) for _ in range(28)]
    for i in range(frames_count):
        # mỗi khung vẽ lại làng với dân làng ở vị trí/nhịp khác nhau (đi qua đi lại, vung cuốc, rìu...)
        frame = render_kingdom_image(data, resources, buildings, size=(900, 585), phase=i / frames_count, tick=i).convert('RGBA')
        glow = Image.new('RGBA', frame.size, (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        # Fireflies and warm window glints drift gently across the realm.
        for x, y, speed, phase in particles:
            px = int(x + math.sin(i * .23 + phase) * 5)
            py = int(y - ((i * speed / 8) % 35))
            alpha = 90 + int(100 * (0.5 + 0.5 * math.sin(i * .55 + phase)))
            r = 2 + (i % 3 == 0)
            gd.ellipse((px-r, py-r, px+r, py+r), fill=(255, 218, 117, alpha))
        # Animated sweep across the top gold border.
        shine_x = 20 + (i * 63) % 860
        gd.line((shine_x, 17, min(shine_x + 70, 880), 17), fill=(255, 238, 177, 190), width=3)
        frame = Image.alpha_composite(frame, glow.filter(ImageFilter.GaussianBlur(1.2)))
        frames.append(frame.convert('RGB').resize((800, 520), Image.Resampling.LANCZOS))
    return _save_frames(frames, path, 125)


def render_effect_gif(kind='upgrade', frames_count=12):
    key = hashlib.sha256(f'{kind}-{frames_count}'.encode()).hexdigest()[:20]
    IMAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = IMAGE_CACHE_DIR / f'{kind}-{key}.gif'
    if path.exists(): return path
    frames=[]
    for i in range(frames_count):
        im=Image.new('RGB',(500,300),(18,30,43)); d=ImageDraw.Draw(im)
        d.text((22,18),{'construction':'CÔNG TRÌNH ĐANG XÂY','upgrade':'NÂNG CẤP','combat':'GIAO TRANH','chest':'MỞ RƯƠNG','event':'LỄ HỘI'}.get(kind,kind),font=font(24),fill=(250,224,160))
        if kind in ('construction','upgrade'):
            d.rectangle((150,220,350,245),fill=(103,91,69)); h=30+min(i,frames_count-1)*9
            d.rectangle((200,220-h,300,220),fill=(143,130,106),outline=(230,206,155),width=3)
            d.line((190,220-h,310,220-h),fill=(245,194,91),width=4)
        elif kind=='combat':
            d.ellipse((70+i*12,130,150+i*12,210),fill=(158,61,48));d.ellipse((300-i*8,130,380-i*8,210),fill=(65,101,159))
            d.ellipse((215-(i%3)*8,140,255+(i%3)*8,180),fill=(255,204,94))
        elif kind=='chest':
            d.rectangle((175,150,325,240),fill=(126,74,36),outline=(244,193,79),width=5)
            d.rectangle((175,150,325,175+(i%4)*5),fill=(174,111,43),outline=(244,193,79),width=4)
            for j in range(i%4): d.ellipse((205+j*24,100-j*7,222+j*24,117-j*7),fill=(255,219,83))
        else:
            for j in range(18):
                x=(j*37+i*13)%500;y=(j*59+i*17)%270
                d.ellipse((x,y,x+6,y+6),fill=((j*17)%255,(180+j*5)%255,(90+j*9)%255))
        frames.append(im)
    return _save_frames(frames,path,100)


def render_construction_gif(frames_count=12): return render_effect_gif('construction',frames_count)
def render_upgrade_gif(frames_count=12): return render_effect_gif('upgrade',frames_count)
def render_combat_gif(frames_count=12): return render_effect_gif('combat',frames_count)
def render_chest_gif(frames_count=12): return render_effect_gif('chest',frames_count)
def render_event_gif(frames_count=12): return render_effect_gif('event',frames_count)
