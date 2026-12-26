"""Thư viện vẽ pixel-art (kiểu làng nông trại Stardew / Kingdom) bằng Pillow thuần.

Mọi hàm vẽ trực tiếp lên ảnh "thế giới" độ phân giải thấp (1 px = 1 pixel game).
Ảnh sẽ được phóng to bằng NEAREST ở kingdom_renderer để ra pixel rõ nét.
Không cần file sprite ngoài – toàn bộ được sinh bằng code.
"""
from PIL import Image, ImageDraw, ImageFilter
import math
import random

# Trạng thái hoạt hoạ toàn cục: renderer đặt trước khi vẽ mỗi khung (phase 0..1 lặp khít, tick là số khung)
ANIM = {"phase": 0.0, "tick": 0}

# ───────────────────────── màu ─────────────────────────
OUT = (40, 27, 33)            # viền nâu đen
SHADOW = (62, 110, 52)        # bóng đổ trên cỏ
GRASS = [(86, 150, 68), (80, 142, 63), (92, 156, 72)]
GRASS_DARK = (62, 118, 52)
GRASS_LIGHT = (112, 176, 84)
DIRT = (216, 170, 114)
DIRT_DARK = (188, 140, 90)
DIRT_EDGE = (140, 98, 62)
COBBLE = (228, 196, 150)
COBBLE_LINE = (190, 152, 108)
WATER_DEEP = (49, 134, 205)
WATER_MID = (72, 164, 224)
WATER_EDGE = (27, 82, 142)
WATER_HI = (166, 222, 247)
WOOD = (150, 98, 58)
WOOD_DARK = (101, 64, 40)
WOOD_LIGHT = (190, 134, 82)
STONE = (150, 152, 158)
STONE_DARK = (101, 105, 116)
STONE_LIGHT = (196, 198, 202)
SKIN = (240, 193, 150)


def shade(c, amt):
    return tuple(max(0, min(255, int(v + amt))) for v in c[:3])


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# ───────────────────────── primitive an toàn ─────────────────────────
def px(d, x, y, c):
    d.point((int(x), int(y)), fill=c)


def rect(d, x0, y0, x1, y1, fill=None, outline=None):
    x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    d.rectangle((x0, y0, x1, y1), fill=fill, outline=outline)


def ell(d, x0, y0, x1, y1, fill=None, outline=None):
    x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    d.ellipse((x0, y0, x1, y1), fill=fill, outline=outline)


def line(d, x0, y0, x1, y1, c, w=1):
    d.line((int(x0), int(y0), int(x1), int(y1)), fill=c, width=w)


def poly(d, pts, fill=None, outline=None):
    d.polygon([(int(x), int(y)) for x, y in pts], fill=fill, outline=outline)


def shadow(d, cx, base, w, h=5):
    ell(d, cx - w // 2 - 2, base - h // 2, cx + w // 2 + 3, base + h // 2 + 1, fill=SHADOW)


# ───────────────────────── cây cối ─────────────────────────
TREE_PAL = [
    ((22, 68, 44), (34, 108, 56), (62, 156, 70), (132, 202, 92)),
    ((20, 60, 46), (28, 94, 60), (50, 140, 74), (112, 188, 98)),
]


def tree(d, x, y, kind=0):
    """x = giữa thân, y = gốc cây."""
    if kind == 2:  # thông
        shadow(d, x, y, 14, 4)
        rect(d, x - 1, y - 6, x + 1, y, fill=WOOD_DARK, outline=OUT)
        out, dk, md, lt = TREE_PAL[1]
        for apex, base, hw in [(y - 15, y - 3, 10), (y - 21, y - 9, 8), (y - 28, y - 15, 6)]:
            poly(d, [(x, apex), (x - hw, base), (x + hw, base)], fill=dk, outline=out)
            poly(d, [(x, apex + 3), (x - hw + 2, base - 1), (x, base - 1)], fill=md)
            px(d, x - 1, apex + 4, lt)
        return
    if kind == 3:  # bạch dương lá vàng
        shadow(d, x, y, 12, 4)
        rect(d, x - 1, y - 10, x + 1, y, fill=(228, 218, 196), outline=OUT)
        px(d, x, y - 6, OUT)
        px(d, x, y - 3, OUT)
        ell(d, x - 8, y - 32, x + 8, y - 8, fill=(206, 160, 46), outline=(128, 84, 28))
        ell(d, x - 6, y - 30, x + 3, y - 14, fill=(236, 200, 84))
        px(d, x - 3, y - 27, (255, 236, 150))
        px(d, x + 3, y - 18, (170, 120, 36))
        return
    out, dk, md, lt = TREE_PAL[kind % 2]
    shadow(d, x, y, 18, 5)
    rect(d, x - 2, y - 9, x + 1, y, fill=WOOD, outline=OUT)
    px(d, x - 1, y - 6, WOOD_LIGHT)
    ell(d, x - 10, y - 27, x + 10, y - 6, fill=dk, outline=out)
    ell(d, x - 9, y - 26, x + 7, y - 10, fill=md)
    ell(d, x - 7, y - 25, x + 1, y - 17, fill=lt)
    for dx, dy in [(-4, -23), (-1, -21), (3, -23), (5, -15), (-6, -15)]:
        px(d, x + dx, y + dy, shade(lt, 18))
    px(d, x + 4, y - 11, out)
    px(d, x - 3, y - 10, out)


def bush(d, x, y):
    ell(d, x - 5, y - 6, x + 5, y, fill=(44, 118, 60), outline=(22, 70, 44))
    ell(d, x - 4, y - 5, x + 1, y - 2, fill=(98, 178, 88))
    px(d, x + 2, y - 4, (150, 214, 110))


def rock(d, x, y, s=1):
    poly(d, [(x - 5 * s, y), (x - 4 * s, y - 4 * s), (x, y - 6 * s), (x + 4 * s, y - 4 * s), (x + 5 * s, y)],
         fill=(138, 142, 150), outline=(70, 72, 84))
    line(d, x - 2 * s, y - 4 * s, x + 1 * s, y - 5 * s, (190, 194, 200))
    line(d, x + 1 * s, y - 1, x + 4 * s, y - 1, (100, 104, 116))


def flowers(d, x, y, rng):
    c = rng.choice([(255, 255, 255), (240, 90, 100), (250, 214, 80), (140, 170, 250), (230, 140, 230)])
    for dx, dy in [(0, 0), (3, 1), (-2, 2)]:
        px(d, x + dx, y + dy, c)
        px(d, x + dx, y + dy + 1, (60, 120, 50))


def mushroom(d, x, y):
    px(d, x, y, (240, 230, 210))
    rect(d, x - 1, y - 2, x + 1, y - 1, fill=(220, 60, 56))
    px(d, x, y - 2, (255, 255, 255))


# ───────────────────────── đồ vật nhỏ ─────────────────────────
def barrel(d, x, y):
    shadow(d, x, y, 8, 3)
    rect(d, x - 3, y - 8, x + 3, y, fill=WOOD, outline=OUT)
    line(d, x - 3, y - 6, x + 3, y - 6, WOOD_DARK)
    line(d, x - 3, y - 2, x + 3, y - 2, WOOD_DARK)
    px(d, x - 2, y - 7, WOOD_LIGHT)


def crate(d, x, y, fruit=None):
    shadow(d, x, y, 10, 3)
    rect(d, x - 4, y - 7, x + 4, y, fill=WOOD_LIGHT, outline=OUT)
    line(d, x - 3, y - 6, x + 3, y - 1, WOOD)
    if fruit:
        for dx in (-2, 0, 2):
            px(d, x + dx, y - 8, fruit)
            px(d, x + dx, y - 7, shade(fruit, -40))


def hay(d, x, y):
    shadow(d, x, y, 10, 3)
    rect(d, x - 4, y - 6, x + 4, y, fill=(232, 196, 84), outline=(150, 108, 36))
    line(d, x - 3, y - 3, x + 3, y - 3, (190, 150, 50))
    px(d, x - 2, y - 5, (255, 232, 140))


def log_pile(d, x, y, n=3):
    shadow(d, x, y, 14, 3)
    rows = [(0, 3), (-5, 2), (-10, 1)][: max(1, min(3, n))]
    for dy, cnt in rows:
        for i in range(cnt):
            cx = x - cnt * 3 + i * 6 + 3
            ell(d, cx - 3, y + dy - 5, cx + 3, y + dy, fill=WOOD, outline=OUT)
            px(d, cx, y + dy - 3, WOOD_LIGHT)


def stump(d, x, y):
    ell(d, x - 4, y - 4, x + 4, y + 1, fill=WOOD_DARK, outline=OUT)
    ell(d, x - 3, y - 5, x + 3, y - 1, fill=(214, 168, 106), outline=OUT)
    px(d, x, y - 3, WOOD)


def signpost(d, x, y):
    rect(d, x - 1, y - 10, x, y, fill=WOOD_DARK)
    rect(d, x - 5, y - 11, x + 5, y - 6, fill=WOOD_LIGHT, outline=OUT)
    line(d, x - 3, y - 9, x + 3, y - 9, WOOD_DARK)


def lamp(d, x, y):
    shadow(d, x, y, 6, 2)
    rect(d, x - 1, y - 14, x, y, fill=(60, 56, 64))
    rect(d, x - 2, y - 18, x + 1, y - 14, fill=(255, 224, 120), outline=OUT)
    px(d, x - 1, y - 17, (255, 250, 200))


def bench(d, x, y):
    shadow(d, x, y, 14, 3)
    rect(d, x - 6, y - 5, x + 6, y - 3, fill=WOOD_LIGHT, outline=OUT)
    rect(d, x - 5, y - 3, x - 4, y, fill=WOOD_DARK)
    rect(d, x + 4, y - 3, x + 5, y, fill=WOOD_DARK)


def tent(d, x, y):
    shadow(d, x, y, 22, 5)
    poly(d, [(x - 11, y), (x, y - 19), (x + 11, y)], fill=(236, 206, 150), outline=OUT)
    poly(d, [(x, y - 19), (x + 11, y), (x + 2, y)], fill=(204, 170, 114))
    poly(d, [(x - 3, y), (x, y - 8), (x + 3, y)], fill=(70, 46, 40))
    line(d, x, y - 19, x, y - 22, WOOD_DARK)


def campfire(d, x, y):
    for dx in (-3, 3):
        rect(d, x + dx - 1, y - 2, x + dx + 1, y, fill=WOOD_DARK)
    f = (0, 2, 1)[ANIM["tick"] % 3]  # lửa bập bùng
    poly(d, [(x - 2, y - 2), (x + (f - 1), y - 8 - f), (x + 2, y - 2)], fill=(255, 150, 50))
    poly(d, [(x - 1, y - 2), (x, y - 5 - f // 2), (x + 1, y - 2)], fill=(255, 226, 110))
    smoke(d, x + 1, y - 10)


def fountain(d, x, y):
    """Đài phun nước giữa quảng trường."""
    shadow(d, x, y + 2, 26, 6)
    ell(d, x - 13, y - 9, x + 13, y + 5, fill=STONE_LIGHT, outline=OUT)
    ell(d, x - 11, y - 7, x + 11, y + 3, fill=WATER_MID, outline=STONE_DARK)
    ell(d, x - 8, y - 5, x + 4, y, fill=WATER_HI)
    rect(d, x - 2, y - 15, x + 1, y - 3, fill=STONE_LIGHT, outline=OUT)
    ell(d, x - 5, y - 18, x + 4, y - 13, fill=STONE_LIGHT, outline=OUT)
    ell(d, x - 3, y - 17, x + 2, y - 14, fill=WATER_MID)
    k = ANIM["tick"] % 2
    for dx, dy in [(-1, -21 + k), (0, -23 + k), (1, -21 + k), (-4, -19 - k), (4, -19 - k), (-5, -16 + k), (5, -16 + k)]:
        px(d, x + dx, y + dy, WATER_HI)


def fence_h(d, x0, x1, y):
    if x1 < x0:
        x0, x1 = x1, x0
    line(d, x0, y - 3, x1, y - 3, WOOD_LIGHT)
    line(d, x0, y - 2, x1, y - 2, WOOD_DARK)
    line(d, x0, y - 0, x1, y - 0, WOOD_LIGHT)
    for xx in range(int(x0), int(x1) + 1, 7):
        rect(d, xx, y - 6, xx + 1, y + 1, fill=WOOD, outline=None)
        px(d, xx, y - 6, WOOD_LIGHT)
        px(d, xx + 1, y + 1, OUT)


def fence_v(d, x, y0, y1):
    if y1 < y0:
        y0, y1 = y1, y0
    line(d, x, y0, x, y1, WOOD_LIGHT)
    line(d, x + 1, y0, x + 1, y1, WOOD_DARK)
    for yy in range(int(y0), int(y1) + 1, 7):
        rect(d, x - 1, yy - 5, x + 2, yy, fill=WOOD)
        px(d, x - 1, yy - 5, WOOD_LIGHT)
        px(d, x + 2, yy, OUT)


def fence_box(d, x0, y0, x1, y1, gap=None):
    """Hàng rào hình chữ nhật. Trả về danh sách (y, hàm vẽ) để sắp xếp theo chiều sâu."""
    return [
        (y0, lambda: fence_h(d, x0, x1, y0)),
        (y1, lambda: fence_h(d, x0, x1, y1)),
        (y1, lambda: (fence_v(d, x0, y0, y1), fence_v(d, x1, y0, y1))),
    ]


# ───────────────────────── nông trại & chăn nuôi ─────────────────────────
def crop_field(d, x0, y0, x1, y1, rng):
    rect(d, x0, y0, x1, y1, fill=(140, 92, 58))
    for yy in range(int(y0) + 2, int(y1), 4):
        line(d, x0 + 1, yy, x1 - 1, yy, (112, 72, 46))
    for yy in range(int(y0) + 3, int(y1) - 1, 4):
        for xx in range(int(x0) + 3, int(x1) - 1, 5):
            px(d, xx, yy, (88, 168, 70))
            px(d, xx, yy - 1, (250, 214, 84) if rng.random() < .65 else (140, 210, 96))
            px(d, xx, yy - 2, (250, 214, 84))


def cow(d, x, y, brown=False):
    shadow(d, x, y, 12, 3)
    body = (150, 100, 66) if brown else (246, 242, 236)
    rect(d, x - 5, y - 7, x + 4, y - 2, fill=body, outline=OUT)
    if not brown:
        rect(d, x - 3, y - 6, x - 1, y - 4, fill=(60, 52, 56))
        rect(d, x + 1, y - 5, x + 2, y - 3, fill=(60, 52, 56))
    rect(d, x + 4, y - 8, x + 7, y - 4, fill=body, outline=OUT)
    px(d, x + 6, y - 7, OUT)
    for lx in (-4, -1, 2):
        rect(d, lx + x, y - 2, lx + x, y, fill=OUT)


def pig(d, x, y):
    shadow(d, x, y, 10, 3)
    rect(d, x - 4, y - 5, x + 3, y - 1, fill=(244, 176, 182), outline=OUT)
    rect(d, x + 3, y - 5, x + 5, y - 2, fill=(250, 190, 196), outline=OUT)
    rect(d, x - 3, y - 1, x - 3, y, fill=OUT)
    rect(d, x + 2, y - 1, x + 2, y, fill=OUT)


def chicken(d, x, y):
    rect(d, x - 2, y - 4, x + 1, y - 1, fill=(250, 250, 246), outline=OUT)
    px(d, x + 2, y - 4, (240, 70, 60))
    px(d, x + 2, y - 3, (250, 190, 60))
    px(d, x - 1, y, (250, 190, 60))


def trough(d, x, y):
    rect(d, x - 6, y - 3, x + 6, y, fill=WATER_MID, outline=(60, 90, 140))
    px(d, x - 3, y - 2, WATER_HI)


# ───────────────────────── người dân ─────────────────────────
def tri(p):
    """Sóng tam giác -1..1 (đi qua đi lại mượt, lặp khít cho GIF)."""
    return abs((p % 1.0) * 2 - 1) * 2 - 1


def coin(d, x, y):
    rect(d, x - 1, y - 1, x + 1, y + 1, fill=(255, 205, 60), outline=(150, 100, 20))
    px(d, x - 1, y - 1, (255, 244, 170))


def person(d, x, y, body=(61, 92, 174), hair=(70, 46, 34), hat=None, step=0, tool=None, carry=None, tick=0):
    """Dân làng ~16px (to hơn trước). step: nhịp chân; tool: dụng cụ cầm tay; carry: đồ mang theo."""
    ell(d, x - 4, y - 1, x + 4, y + 1, fill=SHADOW)
    leg = (58, 44, 44)
    rect(d, x - 2, y - 3 + (1 if step else 0), x - 1, y - (1 if step else 0), fill=leg, outline=None)
    rect(d, x + 1, y - 3 + (0 if step else 1), x + 2, y - (0 if step else 1), fill=leg, outline=None)
    px(d, x - 2, y - (1 if step else 0), OUT)
    px(d, x + 2, y - (0 if step else 1), OUT)
    rect(d, x - 3, y - 10, x + 3, y - 3, fill=body, outline=OUT)
    line(d, x - 2, y - 5, x + 2, y - 5, shade(body, -34))
    px(d, x - 1, y - 9, shade(body, 34))
    rect(d, x - 4, y - 9, x - 4, y - 6, fill=SKIN)
    rect(d, x + 4, y - 9, x + 4, y - 6, fill=SKIN)
    rect(d, x - 3, y - 16, x + 3, y - 10, fill=SKIN, outline=OUT)
    if hat:
        rect(d, x - 5, y - 16, x + 5, y - 15, fill=hat, outline=OUT)
        rect(d, x - 3, y - 20, x + 3, y - 16, fill=hat, outline=OUT)
        px(d, x - 1, y - 19, shade(hat, 40))
    else:
        rect(d, x - 3, y - 17, x + 3, y - 15, fill=hair, outline=OUT)
        px(d, x - 3, y - 14, hair)
        px(d, x + 3, y - 14, hair)
    px(d, x - 1, y - 13, OUT)
    px(d, x + 1, y - 13, OUT)
    px(d, x, y - 11, (214, 150, 120))
    up = tick % 2 == 0
    hx0, hy0 = x + 4, y - 8   # bàn tay
    if tool == "pick":      # cuốc chim
        hx, hy = (x + 8, y - 19) if up else (x + 8, y - 4)
        line(d, hx0, hy0, hx, hy, WOOD_DARK)
        line(d, hx - 3, hy, hx + 3, hy - 1, STONE_LIGHT, 2)
    elif tool == "axe":     # rìu
        hx, hy = (x + 8, y - 19) if up else (x + 9, y - 3)
        line(d, hx0, hy0, hx, hy, WOOD_DARK)
        rect(d, hx - 1, hy - 1, hx + 3, hy + 2, fill=STONE_LIGHT, outline=OUT)
    elif tool == "spear":   # giáo lính gác
        line(d, x + 5, y - 24, x + 5, y, WOOD_DARK)
        rect(d, x + 4, y - 27, x + 6, y - 24, fill=STONE_LIGHT, outline=OUT)
    elif tool == "sword":   # luyện kiếm
        ex, ey = (x + 9, y - 20) if up else (x + 10, y - 10)
        line(d, hx0, hy0, ex, ey, STONE_LIGHT)
        px(d, hx0, hy0, (240, 210, 96))
    elif tool == "rod":     # cần câu
        line(d, hx0, hy0, x + 13, y - 20, WOOD_DARK)
        line(d, x + 13, y - 20, x + 13, y - 7 + (1 if up else 0), (230, 230, 230))
    elif tool == "book":
        rect(d, x + 4, y - 10, x + 8, y - 6, fill=(250, 246, 226), outline=OUT)
        px(d, x + 6, y - 8, (150, 90, 70))
    elif tool == "hoe":     # cuốc đất
        hx, hy = (x + 8, y - 15) if up else (x + 9, y - 2)
        line(d, hx0, hy0, hx, hy, WOOD_DARK)
        line(d, hx - 2, hy, hx + 3, hy, STONE_DARK, 2)
    if carry == "basket":   # giỏ trái cây xách tay
        rect(d, x + 5, y - 8, x + 10, y - 4, fill=WOOD_LIGHT, outline=OUT)
        px(d, x + 6, y - 9, (226, 60, 52))
        px(d, x + 8, y - 9, (250, 190, 60))
        px(d, x + 9, y - 9, (226, 60, 52))
    elif carry == "tomato":  # đội cà chua trên đầu như ảnh mẫu
        ell(d, x - 3, y - 25, x + 3, y - 19, fill=(226, 58, 52), outline=(110, 24, 28))
        px(d, x - 1, y - 23, (255, 170, 160))
        px(d, x, y - 26, (70, 160, 70))
    elif carry == "log":
        rect(d, x - 7, y - 14, x + 7, y - 11, fill=WOOD, outline=OUT)
        px(d, x + 7, y - 12, (214, 168, 106))
    elif carry == "sack":
        ell(d, x - 7, y - 15, x + 1, y - 6, fill=(214, 190, 140), outline=OUT)
        px(d, x - 5, y - 13, (240, 226, 190))
    elif carry == "crate":
        rect(d, x - 5, y - 26, x + 5, y - 20, fill=WOOD_LIGHT, outline=OUT)
        px(d, x - 3, y - 27, (226, 60, 52))
        px(d, x, y - 27, (250, 190, 60))
        px(d, x + 3, y - 27, (226, 60, 52))
    elif carry == "ore":
        rect(d, x + 5, y - 8, x + 10, y - 4, fill=(70, 78, 92), outline=OUT)
        px(d, x + 7, y - 7, (150, 220, 255))
    elif carry == "fish":
        rect(d, x + 5, y - 5, x + 10, y - 3, fill=(150, 190, 220), outline=OUT)


def kid(d, x, y, body=(210, 90, 80), hair=(190, 140, 60), step=0):
    """Trẻ con nhỏ hơn, chạy nhảy."""
    ell(d, x - 3, y - 1, x + 3, y + 1, fill=SHADOW)
    rect(d, x - 2, y - 3 + (1 if step else 0), x - 1, y - (1 if step else 0), fill=(58, 44, 44))
    rect(d, x + 1, y - 3 + (0 if step else 1), x + 2, y - (0 if step else 1), fill=(58, 44, 44))
    rect(d, x - 2, y - 7, x + 2, y - 3, fill=body, outline=OUT)
    rect(d, x - 3, y - 12 + (1 if step else 0), x + 3, y - 7 + (1 if step else 0), fill=SKIN, outline=OUT)
    rect(d, x - 3, y - 13 + (1 if step else 0), x + 3, y - 11 + (1 if step else 0), fill=hair, outline=OUT)
    px(d, x - 1, y - 9 + (1 if step else 0), OUT)
    px(d, x + 1, y - 9 + (1 if step else 0), OUT)
    px(d, x - 4, y - 8 - (1 if step else 0), SKIN)   # tay giơ lên
    px(d, x + 4, y - 8 - (0 if step else 1), SKIN)


def dog(d, x, y, step=0, tick=0, color=(168, 112, 68)):
    """Chó nhìn ngang, quay mặt sang phải, vẫy đuôi."""
    ell(d, x - 5, y - 1, x + 5, y + 1, fill=SHADOW)
    rect(d, x - 5, y - 7, x + 2, y - 3, fill=color, outline=OUT)
    rect(d, x + 2, y - 10, x + 6, y - 5, fill=color, outline=OUT)
    px(d, x + 6, y - 7, OUT)
    px(d, x + 4, y - 8, OUT)
    rect(d, x + 1, y - 11, x + 2, y - 9, fill=shade(color, -50), outline=OUT)
    ty = y - 9 if tick % 2 == 0 else y - 7
    line(d, x - 6, ty, x - 5, y - 6, color)
    px(d, x - 6, ty - 1, color)
    lift = 1 if step else 0
    for lx, l in [(-4, lift), (-2, 1 - lift), (0, lift), (2, 1 - lift)]:
        rect(d, x + lx, y - 3, x + lx, y - l, fill=shade(color, -40))
    px(d, x + 2, y - 4, (250, 240, 230))  # ức trắng


def cat(d, x, y, tick=0, color=(230, 150, 70)):
    """Mèo ngồi, vẫy đuôi, tai nhọn."""
    ell(d, x - 4, y - 1, x + 4, y + 1, fill=SHADOW)
    rect(d, x - 3, y - 6, x + 2, y, fill=color, outline=OUT)
    rect(d, x - 3, y - 11, x + 2, y - 6, fill=color, outline=OUT)
    px(d, x - 3, y - 12, color)
    px(d, x + 2, y - 12, color)
    px(d, x - 2, y - 12, OUT)
    px(d, x + 1, y - 12, OUT)
    px(d, x - 2, y - 9, (60, 180, 90))
    px(d, x + 1, y - 9, (60, 180, 90))
    px(d, x, y - 7, (240, 140, 150))
    for yy in (-5, -3):
        line(d, x - 2, y + yy, x + 1, y + yy, shade(color, -34))
    tx = x + 3
    if tick % 2 == 0:
        line(d, tx, y - 1, tx + 3, y - 3, color, 2)
        px(d, tx + 3, y - 5, color)
    else:
        line(d, tx, y - 1, tx + 4, y - 1, color, 2)
        px(d, tx + 4, y - 3, color)


def cart(d, x, y, tick=0, load=0):
    """Xe ngựa chở hàng chạy sang phải. x = giữa xe, y = mặt đất. Bánh xe quay, ngựa phi nước kiệu."""
    ell(d, x - 17, y - 2, x + 21, y + 2, fill=SHADOW)
    # xe
    rect(d, x - 15, y - 12, x + 3, y - 5, fill=WOOD, outline=OUT)
    for xx in range(int(x) - 12, int(x) + 3, 4):
        line(d, xx, y - 11, xx, y - 6, WOOD_DARK)
    line(d, x - 14, y - 11, x + 2, y - 11, WOOD_LIGHT)
    # hàng hoá
    load_kinds = [("sack", (214, 190, 140)), ("crate", WOOD_LIGHT), ("fruit", (226, 60, 52))]
    for i in range(3):
        kind, c = load_kinds[(load + i) % 3]
        bx = x - 13 + i * 6
        if kind == "sack":
            ell(d, bx - 1, y - 17, bx + 4, y - 11, fill=c, outline=OUT)
        elif kind == "crate":
            rect(d, bx - 1, y - 17, bx + 4, y - 12, fill=c, outline=OUT)
        else:
            rect(d, bx - 1, y - 15, bx + 4, y - 12, fill=WOOD_LIGHT, outline=OUT)
            px(d, bx, y - 16, c)
            px(d, bx + 2, y - 16, (250, 190, 60))
            px(d, bx + 3, y - 16, c)
    # bánh xe quay
    wx, wy = x - 6, y - 4
    ell(d, wx - 4, wy - 4, wx + 4, wy + 4, fill=(120, 86, 56), outline=OUT)
    ell(d, wx - 3, wy - 3, wx + 3, wy + 3, fill=(176, 130, 84))
    ang = tick * 0.9
    for k in range(2):
        a = ang + k * math.pi / 2
        line(d, wx - math.cos(a) * 3, wy - math.sin(a) * 3, wx + math.cos(a) * 3, wy + math.sin(a) * 3, WOOD_DARK)
    px(d, wx, wy, OUT)
    # càng xe + dây cương
    line(d, x + 3, y - 8, x + 8, y - 8, WOOD_DARK, 2)
    # ngựa
    g = tick % 2
    hc = (150, 100, 66)
    rect(d, x + 7, y - 14, x + 20, y - 7, fill=hc, outline=OUT)
    line(d, x + 8, y - 13, x + 19, y - 13, shade(hc, 26))
    rect(d, x + 17, y - 21, x + 22, y - 12, fill=hc, outline=OUT)          # cổ
    rect(d, x + 20, y - 21, x + 26, y - 17, fill=shade(hc, 14), outline=OUT)  # mõm
    px(d, x + 25, y - 19, OUT)
    px(d, x + 19, y - 22, OUT)
    rect(d, x + 16, y - 22, x + 17, y - 14, fill=(60, 40, 30))             # bờm
    line(d, x + 6, y - 13, x + 4, y - 8 + g, (60, 40, 30), 2)               # đuôi
    for lx, ph in [(8, 0), (11, 1), (16, 1), (19, 0)]:                      # chân phi
        up = 2 if (g + ph) % 2 else 0
        rect(d, x + lx, y - 7, x + lx + 1, y - up, fill=shade(hc, -30), outline=None)
        px(d, x + lx, y - up, OUT)
    # bình đeo cổ ngựa
    rect(d, x + 14, y - 13, x + 15, y - 8, fill=(190, 60, 52))
    # người đánh xe
    person(d, x - 3, y - 6, (196, 80, 60), (70, 46, 34), (226, 168, 70), 0, None, None)


# ───────────────────────── công trình: khối dựng ─────────────────────────
def roof_rows(d, cx, y_top, y_bot, hw_top, hw_bot, color, tile=3, outline=OUT, split=True):
    """Mái dốc hình thang vẽ từng hàng pixel: có ngói, nửa phải tối hơn, viền đen."""
    h = max(1, y_bot - y_top)
    dark = shade(color, -26)
    seam = shade(color, -42)
    light = shade(color, 26)
    for i in range(h + 1):
        y = y_top + i
        t = i / h
        hw = hw_top + (hw_bot - hw_top) * t
        l, r = int(round(cx - hw)), int(round(cx + hw))
        if r <= l:
            r = l + 1
        d.line((l, y, r, y), fill=color)
        if split:
            d.line((cx, y, r, y), fill=dark)
        if i % tile == tile - 1 and 0 < i < h:
            d.line((l + 1, y, r - 1, y), fill=seam)
            for xx in range(l + 1 + ((i // tile) % 2) * 2, r - 1, 4):
                px(d, xx, y - 1, seam)
        elif i % tile == 0 and 0 < i < h:
            d.line((l + 2, y, cx - 1, y), fill=light)
        px(d, l, y, outline)
        px(d, r, y, outline)
    d.line((int(round(cx - hw_top)), y_top, int(round(cx + hw_top)), y_top), fill=outline)
    d.line((int(round(cx - hw_bot)), y_bot, int(round(cx + hw_bot)), y_bot), fill=outline)


def window(d, x, y, w=5, h=5):
    rect(d, x, y, x + w, y + h, fill=(112, 214, 238), outline=OUT)
    px(d, x + 1, y + 1, (214, 250, 255))
    line(d, x + w // 2, y + 1, x + w // 2, y + h - 1, (60, 150, 190))


def door(d, cx, base, w=5, h=9, color=(96, 60, 38)):
    rect(d, cx - w // 2, base - h, cx + w // 2, base, fill=color, outline=OUT)
    px(d, cx + w // 2 - 1, base - h // 2, (240, 210, 96))
    line(d, cx, base - h + 1, cx, base - 1, shade(color, -22))


def smoke(d, x, y, t=0):
    """Khói bốc lên từ ống khói: 4 cụm khói trồi lên, nở ra, nhạt dần rồi tan (lặp khít theo phase)."""
    ph = ANIM["phase"]
    for i in range(4):
        u = (ph + i / 4.0) % 1.0
        yy = y + 4 - int(u * 26)
        xx = x + int(math.sin(u * 6.283 + i * 1.7) * 2 + u * 6)
        r = 1 + int(math.sin(math.pi * u) * 2.6)
        c = mix((248, 248, 250), (190, 198, 212), u)
        ell(d, xx - r, yy - r, xx + r, yy + r, fill=c)


def wall_texture(d, x0, y0, x1, y1, wall, kind="wood"):
    rect(d, x0, y0, x1, y1, fill=wall, outline=OUT)
    if kind == "wood":
        for xx in range(int(x0) + 3, int(x1), 4):
            line(d, xx, y0 + 1, xx, y1 - 1, shade(wall, -22))
    else:  # gạch / đá
        row = 0
        for yy in range(int(y0) + 3, int(y1), 4):
            line(d, x0 + 1, yy, x1 - 1, yy, shade(wall, -26))
            for xx in range(int(x0) + 3 + (row % 2) * 3, int(x1), 6):
                line(d, xx, yy, xx, min(yy + 3, y1 - 1), shade(wall, -26))
            row += 1
    line(d, x0 + 1, y1 - 1, x1 - 1, y1 - 1, shade(wall, -34))


def gable(d, cx, base, w, wall_h, roof_h, wall, roof, kind="wood", windows=1, chimney=True,
          door_color=(96, 60, 38), stone_base=True, smoking=True):
    """Ngôi nhà mái dốc nhìn chính diện – khối cơ bản của hầu hết công trình."""
    x0, x1 = cx - w // 2, cx + w // 2
    shadow(d, cx, base, w)
    wall_texture(d, x0, base - wall_h, x1, base, wall, kind)
    if stone_base:
        rect(d, x0 + 1, base - 3, x1 - 1, base - 1, fill=(138, 138, 134))
        for xx in range(int(x0) + 3, int(x1) - 1, 5):
            px(d, xx, base - 2, (104, 104, 102))
    top = base - wall_h - roof_h
    roof_rows(d, cx, top, base - wall_h + 1, max(3, w // 5), w // 2 + 4, roof)
    line(d, cx - max(3, w // 5), top + 1, cx + max(3, w // 5), top + 1, shade(roof, 36))
    if chimney:
        chx = cx + w // 5
        rect(d, chx, top - 5, chx + 4, top + 5, fill=(128, 98, 88), outline=OUT)
        line(d, chx + 1, top - 3, chx + 3, top - 3, (84, 62, 58))
        if smoking:
            smoke(d, chx + 2, top - 10)
    door(d, cx, base - 1, 5, min(10, wall_h - 3), door_color)
    if windows >= 1:
        window(d, x0 + 4, base - wall_h + 4)
    if windows >= 2:
        window(d, x1 - 9, base - wall_h + 4)
    if windows >= 3 and w >= 34:
        window(d, cx - 2, top + (roof_h * 2) // 3, 4, 3)
    return top


# ───────────────────────── từng loại công trình ─────────────────────────
ROOF_RED = (186, 66, 54)
ROOF_BLUE = (64, 110, 160)
ROOF_GOLD = (218, 172, 60)
ROOF_BROWN = (128, 84, 56)


def _lvl(level):
    return min(max(int(level or 1), 1), 6)


def b_house(d, cx, base, lv):
    w = 26 + lv * 2
    roof = ROOF_RED if lv < 3 else ROOF_BLUE if lv < 5 else ROOF_GOLD
    wall = (196, 150, 98) if lv < 3 else (170, 134, 98)
    gable(d, cx, base, w, 14 + lv // 2, 14 + lv, wall, roof, windows=1 + lv // 3, chimney=True)
    if lv >= 2:
        flowers(d, cx - w // 2 - 2, base + 1, random.Random(lv))
    if lv >= 4:
        bush(d, cx + w // 2 + 4, base)


def b_farm(d, cx, base, lv):
    cx0 = cx - 10
    w = 30 + lv
    gable(d, cx0, base, w, 16, 15, (168, 74, 56), (140, 48, 46), windows=0, chimney=False,
          door_color=(120, 70, 50))
    # cửa kho chữ X + trần hay
    dx0, dx1 = cx0 - 6, cx0 + 6
    rect(d, dx0, base - 12, dx1, base - 1, fill=(224, 214, 196), outline=OUT)
    line(d, dx0 + 1, base - 11, dx1 - 1, base - 2, (150, 70, 56))
    line(d, dx1 - 1, base - 11, dx0 + 1, base - 2, (150, 70, 56))
    rect(d, cx0 - 2, base - 24, cx0 + 2, base - 19, fill=(236, 202, 100), outline=OUT)
    # ruộng lúa bên cạnh
    fx0 = cx0 + w // 2 + 3
    rect(d, fx0, base - 12, fx0 + 17, base, fill=(140, 92, 58), outline=OUT)
    for yy in (base - 9, base - 5, base - 1):
        for xx in range(fx0 + 2, fx0 + 16, 4):
            px(d, xx, yy, (88, 168, 70))
            px(d, xx, yy - 1, (250, 214, 84))
            px(d, xx, yy - 2, (250, 214, 84))
    hay(d, cx0 - w // 2 - 5, base)


def b_lumber(d, cx, base, lv):
    w = 28 + lv * 2
    gable(d, cx + 3, base, w, 14, 13, (150, 104, 62), ROOF_BROWN, windows=1, chimney=True, smoking=False)
    log_pile(d, cx - w // 2 - 8, base, 3 if lv > 2 else 2)
    stump(d, cx + w // 2 + 9, base)
    line(d, cx + w // 2 + 8, base - 9, cx + w // 2 + 12, base - 3, WOOD_DARK, 1)
    poly(d, [(cx + w // 2 + 4, base - 11), (cx + w // 2 + 9, base - 10), (cx + w // 2 + 8, base - 7)], fill=STONE_LIGHT, outline=OUT)
    if lv >= 3:
        ell(d, cx + 4, base - 25, cx + 14, base - 15, fill=STONE_LIGHT, outline=OUT)  # lưỡi cưa
        px(d, cx + 9, base - 20, STONE_DARK)


def b_quarry(d, cx, base, lv):
    ell(d, cx - 30, base - 9, cx + 30, base + 5, fill=(188, 164, 118))
    ell(d, cx - 28, base - 8, cx + 28, base + 3, fill=(204, 180, 134))
    for (ox, oy, s) in [(-12, 0, 11), (6, -3, 14), (-2, -9, 9), (16, 1, 8)]:
        x, y = cx + ox, base + oy
        poly(d, [(x - s, y), (x - s + 3, y - s), (x + 2, y - s - 4), (x + s - 2, y - s + 1), (x + s, y)],
             fill=(142, 148, 156), outline=(62, 66, 78))
        poly(d, [(x + 2, y - s - 4), (x + s - 2, y - s + 1), (x + s, y), (x + 3, y)], fill=(112, 118, 130))
        line(d, x - s + 4, y - s + 1, x, y - s - 2, (206, 210, 216))
    for i in range(min(lv, 4)):  # khối đá đã đẽo xếp chồng
        bx = cx - 26 + (i % 2) * 7
        by = base + 3 - (i // 2) * 6
        rect(d, bx, by - 5, bx + 6, by, fill=STONE_LIGHT, outline=OUT)
        line(d, bx + 1, by - 3, bx + 5, by - 3, STONE)
    line(d, cx + 22, base - 14, cx + 28, base - 5, WOOD_DARK)  # cuốc
    line(d, cx + 19, base - 14, cx + 25, base - 16, STONE_DARK, 2)


def b_iron(d, cx, base, lv):
    shadow(d, cx, base, 46)
    poly(d, [(cx - 28, base), (cx - 22, base - 18), (cx - 8, base - 28), (cx + 10, base - 29),
             (cx + 24, base - 18), (cx + 30, base)], fill=(88, 98, 112), outline=(36, 40, 52))
    poly(d, [(cx + 10, base - 29), (cx + 24, base - 18), (cx + 30, base), (cx + 12, base)], fill=(70, 78, 92))
    for (x, y) in [(-14, -20), (4, -24), (16, -12), (-6, -10)]:
        px(d, cx + x, base + y, (160, 170, 186))
        px(d, cx + x + 1, base + y, (120, 192, 220))
    rect(d, cx - 8, base - 15, cx + 8, base, fill=(18, 16, 22), outline=OUT)
    rect(d, cx - 10, base - 17, cx - 8, base, fill=WOOD, outline=OUT)
    rect(d, cx + 8, base - 17, cx + 10, base, fill=WOOD, outline=OUT)
    rect(d, cx - 11, base - 18, cx + 11, base - 15, fill=WOOD_LIGHT, outline=OUT)
    line(d, cx - 4, base + 2, cx - 14, base + 7, (96, 100, 110))
    line(d, cx + 4, base + 2, cx - 6, base + 7, (96, 100, 110))
    rect(d, cx + 16, base + 1, cx + 26, base + 6, fill=(120, 76, 56), outline=OUT)
    rect(d, cx + 17, base - 2, cx + 25, base + 1, fill=(60, 66, 80), outline=OUT)
    px(d, cx + 20, base - 2, (150, 220, 255))
    ell(d, cx + 17, base + 5, cx + 20, base + 8, fill=STONE_DARK, outline=OUT)
    ell(d, cx + 23, base + 5, cx + 26, base + 8, fill=STONE_DARK, outline=OUT)


def b_barracks(d, cx, base, lv):
    w = 34 + lv * 2
    gable(d, cx, base, w, 16, 14, (156, 156, 164), (170, 60, 52), kind="stone", windows=2, chimney=False)
    for sx in (-1, 1):  # cờ hiệu
        x = cx + sx * (w // 2 + 3)
        line(d, x, base - 30, x, base, WOOD_DARK)
        poly(d, [(x, base - 30), (x + sx * 9, base - 27), (x, base - 23)], fill=(196, 44, 44), outline=OUT)
    # bù nhìn tập võ
    x = cx - w // 2 - 7
    line(d, x, base - 12, x, base, WOOD_DARK)
    line(d, x - 4, base - 9, x + 4, base - 9, WOOD_DARK)
    ell(d, x - 2, base - 15, x + 2, base - 11, fill=(236, 200, 100), outline=OUT)
    rect(d, x - 2, base - 9, x + 2, base - 5, fill=(214, 170, 80), outline=OUT)
    # giá vũ khí
    x = cx + w // 2 + 8
    rect(d, x - 5, base - 7, x + 5, base - 6, fill=WOOD_DARK)
    for i in range(-4, 5, 3):
        line(d, x + i, base - 14, x + i, base - 6, STONE_LIGHT)
        px(d, x + i, base - 15, (240, 240, 250))


def b_academy(d, cx, base, lv):
    w = 30 + lv * 2
    gable(d, cx + 6, base, w, 16, 14, (212, 206, 190), ROOF_BLUE, kind="stone", windows=1, chimney=False)
    tx = cx - w // 2 - 4
    rect(d, tx - 6, base - 36, tx + 6, base, fill=(212, 206, 190), outline=OUT)
    for yy in range(base - 33, base, 4):
        line(d, tx - 5, yy, tx + 5, yy, (184, 178, 164))
    poly(d, [(tx - 9, base - 36), (tx, base - 52), (tx + 9, base - 36)], fill=ROOF_BLUE, outline=OUT)
    poly(d, [(tx, base - 52), (tx + 9, base - 36), (tx, base - 36)], fill=shade(ROOF_BLUE, -26))
    window(d, tx - 2, base - 30, 4, 5)
    window(d, tx - 2, base - 20, 4, 5)
    line(d, tx, base - 52, tx, base - 57, WOOD_DARK)
    px(d, tx + 1, base - 56, (255, 214, 90))
    px(d, tx + 2, base - 56, (255, 214, 90))
    rect(d, cx + w // 2 + 4, base - 6, cx + w // 2 + 9, base - 3, fill=(255, 250, 230), outline=OUT)  # cuốn sách
    line(d, cx + w // 2 + 6, base - 5, cx + w // 2 + 8, base - 5, (110, 80, 60))


def b_market(d, cx, base, lv):
    w = 40 + lv * 2
    x0, x1 = cx - w // 2, cx + w // 2
    shadow(d, cx, base, w)
    rect(d, x0 + 1, base - 14, x1 - 1, base - 5, fill=WOOD_DARK, outline=OUT)
    rect(d, x0, base - 7, x1, base - 4, fill=WOOD_LIGHT, outline=OUT)
    for xx in (x0 + 2, x1 - 2):
        rect(d, xx - 1, base - 26, xx, base, fill=WOOD, outline=OUT)
    # mái vải sọc
    for i, xx in enumerate(range(int(x0) - 2, int(x1) + 3, 5)):
        c = (206, 58, 54) if i % 2 == 0 else (248, 240, 224)
        poly(d, [(xx, base - 29), (xx + 5, base - 29), (xx + 6, base - 20), (xx + 1, base - 20)], fill=c)
        px(d, xx + 3, base - 19, c)
    line(d, x0 - 2, base - 30, x1 + 2, base - 30, OUT)
    line(d, x0 - 1, base - 20, x1 + 2, base - 20, OUT)
    # hàng hoá
    for i, c in enumerate([(224, 62, 52), (246, 160, 46), (110, 196, 80), (250, 214, 70)]):
        xx = x0 + 6 + i * (w - 12) // 4
        ell(d, xx, base - 11, xx + 4, base - 7, fill=c, outline=shade(c, -60))
    crate(d, x0 - 8, base + 1, (230, 70, 56))
    barrel(d, x1 + 8, base + 1)
    if lv >= 3:
        crate(d, x1 + 8, base - 8, (250, 200, 60))


def b_temple(d, cx, base, lv):
    w = 36 + lv * 2
    x0, x1 = cx - w // 2, cx + w // 2
    shadow(d, cx, base + 2, w + 6)
    for i in range(3):  # bậc thềm
        rect(d, x0 - 3 + i * 2, base - i * 2 - 2, x1 + 3 - i * 2, base - i * 2, fill=(222, 216, 200), outline=OUT)
    top_y = base - 6
    wall_h = 20
    rect(d, x0 + 3, top_y - wall_h, x1 - 3, top_y, fill=(236, 230, 214), outline=OUT)
    n = 4
    for i in range(n):
        xx = x0 + 5 + i * (w - 12) // (n - 1)
        rect(d, xx - 1, top_y - wall_h + 2, xx + 2, top_y - 1, fill=(250, 246, 236), outline=OUT)
        line(d, xx + 1, top_y - wall_h + 3, xx + 1, top_y - 2, (214, 206, 188))
    rect(d, cx - 3, top_y - 10, cx + 3, top_y, fill=(86, 70, 74), outline=OUT)
    rect(d, x0 - 1, top_y - wall_h - 3, x1 + 1, top_y - wall_h, fill=(222, 216, 200), outline=OUT)
    poly(d, [(x0 - 3, top_y - wall_h - 3), (cx, top_y - wall_h - 17), (x1 + 3, top_y - wall_h - 3)],
         fill=ROOF_GOLD if lv >= 3 else (210, 200, 176), outline=OUT)
    poly(d, [(cx, top_y - wall_h - 17), (x1 + 3, top_y - wall_h - 3), (cx, top_y - wall_h - 3)], fill=shade(ROOF_GOLD if lv >= 3 else (210, 200, 176), -26))
    ell(d, cx - 2, top_y - wall_h - 12, cx + 2, top_y - wall_h - 8, fill=(250, 230, 130), outline=OUT)
    line(d, cx, top_y - wall_h - 17, cx, top_y - wall_h - 22, (240, 210, 100))
    line(d, cx - 2, top_y - wall_h - 20, cx + 2, top_y - wall_h - 20, (240, 210, 100))


def b_wonder(d, cx, base, lv):
    shadow(d, cx, base + 2, 54)
    for i, (hw, h) in enumerate([(26, 7), (20, 7), (14, 7)]):
        y1 = base - i * 7
        rect(d, cx - hw, y1 - h, cx + hw, y1, fill=(224, 190, 100) if i % 2 == 0 else (236, 206, 120), outline=OUT)
        line(d, cx - hw + 1, y1 - h + 1, cx + hw - 1, y1 - h + 1, (255, 240, 170))
        for xx in range(int(cx - hw) + 4, int(cx + hw) - 2, 6):
            px(d, xx, y1 - 3, (160, 118, 50))
    ox = cx
    poly(d, [(ox - 6, base - 21), (ox - 4, base - 46), (ox, base - 54), (ox + 4, base - 46), (ox + 6, base - 21)],
         fill=(238, 206, 112), outline=OUT)
    poly(d, [(ox, base - 54), (ox + 4, base - 46), (ox + 6, base - 21), (ox, base - 21)], fill=(204, 164, 70))
    ell(d, ox - 4, base - 62, ox + 4, base - 55, fill=(130, 232, 255), outline=(40, 110, 160))
    px(d, ox - 2, base - 60, (240, 255, 255))
    for (dx, dy) in [(-12, -50), (11, -44), (-9, -34), (14, -58), (0, -68)]:
        px(d, ox + dx, base + dy, (255, 248, 190))
        px(d, ox + dx - 1, base + dy, (255, 226, 120))
        px(d, ox + dx + 1, base + dy, (255, 226, 120))
        px(d, ox + dx, base + dy - 1, (255, 226, 120))
        px(d, ox + dx, base + dy + 1, (255, 226, 120))


def b_watchtower(d, cx, base, lv):
    shadow(d, cx, base, 26)
    h = 36 + lv * 2
    rect(d, cx - 9, base - h, cx + 9, base, fill=(150, 152, 158), outline=OUT)
    rect(d, cx + 3, base - h + 1, cx + 8, base - 1, fill=(122, 124, 132))
    for yy in range(base - h + 4, base - 2, 4):
        line(d, cx - 8, yy, cx + 8, yy, (118, 120, 128))
        for xx in range(cx - 7 + ((yy // 4) % 2) * 3, cx + 8, 6):
            line(d, xx, yy, xx, yy + 3, (118, 120, 128))
    rect(d, cx - 12, base - h - 5, cx + 12, base - h, fill=(170, 172, 178), outline=OUT)
    for xx in range(cx - 12, cx + 12, 6):
        rect(d, xx, base - h - 9, xx + 3, base - h - 5, fill=(170, 172, 178), outline=OUT)
    rect(d, cx - 4, base - 12, cx + 4, base, fill=(86, 56, 40), outline=OUT)
    ell(d, cx - 4, base - 15, cx + 4, base - 9, fill=(86, 56, 40), outline=OUT)
    rect(d, cx - 1, base - h + 8, cx + 1, base - h + 14, fill=(30, 26, 34))
    line(d, cx, base - h - 9, cx, base - h - 20, WOOD_DARK)
    poly(d, [(cx, base - h - 20), (cx + 9, base - h - 17), (cx, base - h - 13)], fill=(196, 44, 44), outline=OUT)
    rect(d, cx - 4, base - h + 15, cx + 4, base - h + 21, fill=(190, 48, 44), outline=OUT)  # biểu ngữ


def b_port(d, cx, base, lv):
    ell(d, cx - 32, base - 20, cx + 32, base + 4, fill=WATER_EDGE)
    ell(d, cx - 31, base - 19, cx + 31, base + 3, fill=WATER_DEEP)
    ell(d, cx - 26, base - 16, cx + 6, base - 8, fill=WATER_MID)
    for xx in (cx - 20, cx - 8, cx + 8):
        line(d, xx, base - 6, xx + 4, base - 6, WATER_HI)
    # cầu tàu
    rect(d, cx - 30, base - 13, cx + 4, base - 6, fill=WOOD_LIGHT, outline=OUT)
    for xx in range(int(cx) - 27, int(cx) + 3, 4):
        line(d, xx, base - 12, xx, base - 7, WOOD)
    for xx in (cx - 29, cx - 15, cx + 3):
        rect(d, xx, base - 15, xx + 1, base - 4, fill=WOOD_DARK, outline=OUT)
    # thuyền
    bx = cx + 16
    poly(d, [(bx - 10, base - 12), (bx + 10, base - 12), (bx + 6, base - 6), (bx - 6, base - 6)], fill=WOOD, outline=OUT)
    line(d, bx, base - 12, bx, base - 28, WOOD_DARK)
    poly(d, [(bx + 1, base - 27), (bx + 10, base - 14), (bx + 1, base - 14)], fill=(246, 240, 226), outline=OUT)
    crate(d, cx - 18, base - 13, (240, 170, 60))
    barrel(d, cx - 10, base - 13)
    ell(d, cx - 36, base - 1, cx - 26, base + 4, fill=(220, 200, 150))
    crate(d, cx - 32, base + 3, None)


def b_observatory(d, cx, base, lv):
    shadow(d, cx, base, 32)
    rect(d, cx - 13, base - 18, cx + 13, base, fill=(150, 152, 168), outline=OUT)
    for yy in range(base - 15, base - 2, 4):
        line(d, cx - 12, yy, cx + 12, yy, (122, 124, 142))
    rect(d, cx - 4, base - 11, cx + 4, base, fill=(70, 50, 60), outline=OUT)
    ell(d, cx - 13, base - 36, cx + 13, base - 12, fill=(98, 108, 170), outline=OUT)
    ell(d, cx - 10, base - 34, cx + 4, base - 22, fill=(130, 140, 204))
    rect(d, cx - 12, base - 26, cx + 12, base - 18, fill=(150, 152, 168), outline=OUT)
    line(d, cx + 2, base - 35, cx + 2, base - 20, (30, 26, 52), 2)
    line(d, cx + 5, base - 30, cx + 15, base - 40, (190, 192, 200), 3)
    line(d, cx + 15, base - 40, cx + 17, base - 42, (240, 206, 110), 2)
    for dx, dy in [(-15, -40), (-18, -30), (17, -24)]:
        px(d, cx + dx, base + dy, (255, 240, 170))


def b_citadel(d, cx, base, lv):
    kw = 40 + lv * 2
    kh = 28 + lv * 2
    shadow(d, cx, base + 2, kw + 36, 7)
    # tháp hai bên khi cấp >= 2
    if lv >= 2:
        for sx in (-1, 1):
            tx = cx + sx * (kw // 2 + 2)
            th = kh + 12
            rect(d, tx - 8, base - th, tx + 8, base, fill=(160, 162, 170), outline=OUT)
            rect(d, tx + 2, base - th + 1, tx + 7, base - 1, fill=(128, 130, 140))
            for yy in range(base - th + 4, base - 2, 4):
                line(d, tx - 7, yy, tx + 7, yy, (128, 130, 140))
            roof = ROOF_GOLD if lv >= 5 else (190, 62, 52)
            roof_rows(d, tx, base - th - 14, base - th + 1, 1, 11, roof, tile=3)
            window(d, tx - 2, base - th + 8, 4, 5)
            line(d, tx, base - th - 14, tx, base - th - 21, WOOD_DARK)
            poly(d, [(tx, base - th - 21), (tx + 7, base - th - 18), (tx, base - th - 15)], fill=(200, 48, 48), outline=OUT)
    # tòa chính
    x0, x1 = cx - kw // 2, cx + kw // 2
    wall_texture(d, x0, base - kh, x1, base, (166, 168, 176), "stone")
    rect(d, x1 - 6, base - kh + 1, x1 - 1, base - 1, fill=(136, 138, 148))
    for xx in range(int(x0), int(x1) - 3, 8):
        rect(d, xx, base - kh - 5, xx + 4, base - kh, fill=(176, 178, 186), outline=OUT)
    # cổng vòm
    rect(d, cx - 7, base - 16, cx + 7, base, fill=(34, 26, 34), outline=OUT)
    ell(d, cx - 7, base - 22, cx + 7, base - 10, fill=(34, 26, 34), outline=OUT)
    rect(d, cx - 5, base - 14, cx + 5, base - 1, fill=(104, 66, 42))
    for xx in range(int(cx) - 4, int(cx) + 5, 3):
        line(d, xx, base - 14, xx, base - 2, WOOD_DARK)
    px(d, cx + 3, base - 7, (240, 210, 96))
    # biểu ngữ
    for sx in (-1, 1):
        bx = cx + sx * 16
        rect(d, bx - 3, base - kh + 4, bx + 3, base - kh + 17, fill=(190, 44, 44), outline=OUT)
        poly(d, [(bx - 3, base - kh + 17), (bx, base - kh + 20), (bx + 3, base - kh + 17)], fill=(190, 44, 44), outline=OUT)
        px(d, bx, base - kh + 9, (250, 214, 90))
    window(d, cx - 20, base - kh + 5, 4, 5)
    window(d, cx + 16, base - kh + 5, 4, 5)
    # chóp mái giữa
    roof = ROOF_GOLD if lv >= 4 else (176, 60, 52)
    roof_rows(d, cx, base - kh - 24, base - kh - 4, 2, 10, roof, tile=3)
    line(d, cx, base - kh - 24, cx, base - kh - 32, (240, 210, 100))
    poly(d, [(cx, base - kh - 32), (cx + 9, base - kh - 29), (cx, base - kh - 26)], fill=(230, 60, 60), outline=OUT)
    for sx in (-1, 1):
        bush(d, cx + sx * (kw // 2 + 18), base + 1)


BUILDERS = {
    "citadel": b_citadel, "house": b_house, "farm": b_farm, "lumber_mill": b_lumber, "quarry": b_quarry,
    "iron_mine": b_iron, "barracks": b_barracks, "academy": b_academy, "market": b_market,
    "temple": b_temple, "wonder": b_wonder, "watchtower": b_watchtower, "port": b_port,
    "observatory": b_observatory,
}


def draw_building(d, cx, base, kind, level=1):
    """Vẽ một công trình. cx = tâm ngang, base = đường chân công trình."""
    BUILDERS.get(str(kind), b_house)(d, int(cx), int(base), _lvl(level))


def construction_plot(d, cx, base):
    """Mảnh đất trống đánh dấu bằng cọc + biển – chỗ công trình kế tiếp sẽ mọc."""
    ell(d, cx - 20, base - 9, cx + 20, base + 3, fill=(150, 104, 66), outline=(108, 72, 46))
    for yy in (base - 6, base - 2):
        line(d, cx - 14, yy, cx + 14, yy, (122, 82, 52))
    for sx, sy in [(-19, -5), (19, -5), (-17, 1), (17, 1)]:
        rect(d, cx + sx, base + sy - 4, cx + sx + 1, base + sy, fill=WOOD, outline=OUT)
    line(d, cx - 19, base - 8, cx + 19, base - 8, (230, 214, 170))
    signpost(d, cx, base + 4)


# ───────────────────────── địa hình ─────────────────────────
def paint_grass(img, rng):
    d = ImageDraw.Draw(img)
    w, h = img.size
    t = 8
    for ty in range(0, h, t):
        for tx in range(0, w, t):
            rect(d, tx, ty, tx + t - 1, ty + t - 1, fill=GRASS[rng.randrange(len(GRASS))])
    for _ in range(max(6, w * h // 3500)):  # mảng cỏ sẫm/sáng lớn
        x, y = rng.randrange(w), rng.randrange(h)
        rw, rh = rng.randint(14, 34), rng.randint(8, 18)
        ell(d, x, y, x + rw, y + rh, fill=rng.choice([(78, 140, 62), (96, 160, 74)]))
    for _ in range(w * h // 70):  # cỏ tufts
        x, y = rng.randrange(w), rng.randrange(h)
        c = GRASS_DARK if rng.random() < .6 else GRASS_LIGHT
        px(d, x, y, c)
        px(d, x + 1, y - 1, c)
        if rng.random() < .5:
            px(d, x + 2, y, c)


def make_mask(size):
    m = Image.new("L", size, 0)
    return m, ImageDraw.Draw(m)


def paint_dirt(img, mask, rng, plaza_mask=None):
    """Tô đường đất từ mặt nạ: viền tối, chấm sỏi, quảng trường lát đá."""
    d = ImageDraw.Draw(img)
    edge = mask.filter(ImageFilter.MaxFilter(5))
    img.paste(DIRT_EDGE, mask=edge)
    inner = mask.filter(ImageFilter.MaxFilter(3))
    img.paste(DIRT_DARK, mask=inner)
    img.paste(DIRT, mask=mask.filter(ImageFilter.MinFilter(3)))
    w, h = img.size
    ml = mask.load()
    for _ in range(w * h // 18):
        x, y = rng.randrange(w), rng.randrange(h)
        if ml[x, y] > 0:
            px(d, x, y, DIRT_DARK if rng.random() < .65 else (236, 196, 146))
    if plaza_mask is not None:
        pl = plaza_mask.load()
        img.paste(COBBLE_LINE, mask=plaza_mask.filter(ImageFilter.MaxFilter(3)))
        img.paste(COBBLE, mask=plaza_mask)
        bb = plaza_mask.getbbox()
        if bb:
            for yy in range(bb[1], bb[3]):
                row = (yy - bb[1]) // 4
                if (yy - bb[1]) % 4 == 3:
                    for xx in range(bb[0], bb[2]):
                        if pl[xx, yy] > 0:
                            px(d, xx, yy, COBBLE_LINE)
                else:
                    for xx in range(bb[0] + (row % 2) * 3, bb[2], 6):
                        if pl[xx, yy] > 0:
                            px(d, xx, yy, COBBLE_LINE)


def paint_water(img, mask, rng, t=0, tick=0, stream=None):
    """Nước chảy: vệt sóng trôi ngang (lặp khít theo chu kỳ P), lấp lánh nhấp nháy,
    dòng suối chảy dọc. Vẫn tiêu thụ rng đúng như bản cũ để cảnh quan không đổi."""
    d = ImageDraw.Draw(img)
    img.paste((92, 138, 66), mask=mask.filter(ImageFilter.MaxFilter(7)))   # bờ đất ẩm
    img.paste(WATER_EDGE, mask=mask.filter(ImageFilter.MaxFilter(3)))
    img.paste(WATER_MID, mask=mask)
    img.paste(WATER_DEEP, mask=mask.filter(ImageFilter.MinFilter(7)))
    ml = mask.load()
    w, h = img.size
    inner_mask = mask.filter(ImageFilter.MinFilter(9))
    inner = inner_mask.load()
    sparkles = []
    for _ in range(w * h // 600):
        x, y = rng.randrange(w), rng.randrange(h)
        if inner[x, y] > 0:
            sparkles.append((x, y, rng.randint(2, 4)))
    # sóng trôi ngang: mẫu lặp mỗi P px, dịch P*t px -> GIF lặp khít
    P = 32
    shift = int(round(t * P)) % P
    for y in range(0, h, 3):
        hsh = (y * 2654435761) & 0xFFFF
        if hsh % 5 > 1:
            continue
        ox = hsh % P
        for x0 in range(-P, w + P, P):
            x = x0 + ox + shift
            for k in range(5):
                xx = x + k
                if 0 <= xx < w and inner[xx, y] > 0:
                    px(d, xx, y, WATER_HI if k in (1, 2, 3) else (118, 192, 236))
    # lấp lánh nhấp nháy
    for i, (x, y, ln) in enumerate(sparkles):
        if (tick + i) % 4 == 0:
            line(d, x, y, x + ln, y, WATER_HI)
        elif (tick + i) % 4 == 2:
            px(d, x + 1, y, (236, 248, 255))
    # suối chảy xuống: vệt dọc trôi theo trục y
    if stream is not None:
        sl = stream.load()
        Py = 12
        sy = int(round(t * Py)) % Py
        for x in range(0, w, 3):
            ox = ((x * 40503) & 0xFFFF) % Py
            for y0 in range(-Py, h + Py, Py):
                y = y0 + ox + sy
                for k in range(4):
                    yy = y + k
                    if 0 <= yy < h and sl[x, yy] > 0 and inner[x, yy] > 0:
                        px(d, x, yy, WATER_HI)
    return ml


def lily(d, x, y):
    ell(d, x - 3, y - 2, x + 3, y + 2, fill=(70, 160, 80), outline=(34, 96, 52))
    px(d, x + 1, y - 1, (244, 130, 170))


def reeds(d, x, y):
    for dx, hh in [(-2, 6), (0, 8), (2, 5)]:
        line(d, x + dx, y, x + dx, y - hh, (60, 130, 60))
        px(d, x + dx, y - hh, (150, 100, 56))


# ───────────────────────── sinh vật bay + thuyền ─────────────────────────
def bird(d, x, y, flap=0, color=(46, 40, 52)):
    """Chim bay nhỏ nhìn từ xa: cánh vỗ 2 nhịp (flap 0/1/2)."""
    c = color
    if flap % 3 == 0:      # cánh giương
        px(d, x - 3, y + 1, c); px(d, x - 2, y, c); px(d, x - 1, y, c); px(d, x, y + 1, c)
        px(d, x + 1, y, c); px(d, x + 2, y, c); px(d, x + 3, y + 1, c)
    elif flap % 3 == 1:    # cánh ngang
        for dx in range(-3, 4):
            px(d, x + dx, y, c)
        px(d, x, y + 1, c)
    else:                  # cánh cụp xuống
        px(d, x - 3, y - 1, c); px(d, x - 2, y, c); px(d, x - 1, y + 1, c); px(d, x, y + 1, c)
        px(d, x + 1, y + 1, c); px(d, x + 2, y, c); px(d, x + 3, y - 1, c)


def butterfly(d, x, y, flap=0, color=(250, 170, 60)):
    """Bướm: 2 cánh vỗ mở/khép."""
    dark = shade(color, -70)
    if flap % 2 == 0:
        px(d, x - 2, y - 1, color); px(d, x - 1, y - 1, color); px(d, x - 2, y, color); px(d, x - 1, y, dark)
        px(d, x + 2, y - 1, color); px(d, x + 1, y - 1, color); px(d, x + 2, y, color); px(d, x + 1, y, dark)
        px(d, x, y, OUT)
    else:
        px(d, x - 1, y - 1, color); px(d, x - 1, y, dark)
        px(d, x + 1, y - 1, color); px(d, x + 1, y, dark)
        px(d, x, y, OUT)


def boat(d, x, y, tick=0):
    """Thuyền nhỏ có buồm, bập bềnh trên ao (x,y là đáy thuyền)."""
    bob = 1 if tick % 4 in (1, 2) else 0
    y += bob
    ell(d, x - 9, y + 1, x + 9, y + 4, fill=(36, 96, 160))                  # bóng nước
    poly(d, [(x - 8, y - 3), (x + 8, y - 3), (x + 5, y + 2), (x - 5, y + 2)], fill=WOOD, outline=OUT)
    line(d, x - 6, y - 2, x + 6, y - 2, WOOD_LIGHT)
    line(d, x, y - 3, x, y - 15, OUT)                                       # cột buồm
    poly(d, [(x + 1, y - 14), (x + 8, y - 5), (x + 1, y - 5)], fill=(244, 240, 228), outline=OUT)
    px(d, x + 2, y - 11, (214, 80, 70)); px(d, x + 3, y - 10, (214, 80, 70))
    # sóng lăn tăn quanh thuyền
    wl = (tick // 2) % 2
    line(d, x - 12 - wl, y + 3, x - 10 - wl, y + 3, WATER_HI)
    line(d, x + 10 + wl, y + 3, x + 12 + wl, y + 3, WATER_HI)
