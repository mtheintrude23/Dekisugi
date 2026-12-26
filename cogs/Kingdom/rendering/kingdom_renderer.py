from PIL import Image, ImageDraw
from .assets import font, safe_text
from ..config import IMAGE_CACHE_DIR
from ..constants import BUILDINGS
from ..utils import fmt_num
from . import pixel_art as pa
import hashlib
import math
import random

# Vương quốc được vẽ như một ngôi làng pixel-art nhìn từ trên xuống (kiểu Stardew / Kingdom):
# đường đất ngoằn ngoèo, quảng trường lát đá có đài phun nước, rừng cây viền quanh,
# ruộng lúa có hàng rào, ao nước, dân làng đi lại. Công trình CHỈ được vẽ khi người chơi
# thực sự sở hữu (không tự tạo thành trì mặc định); đất trống chỉ có cảnh quan.
SCALE = 2
BAND_A, BAND_B, ROAD_Y, BAND_C = .27, .60, .66, .93  # vị trí tương đối trong vùng nhìn thấy


def _layout(sw, sh, top, bottom):
    uh = max(60, bottom - top)
    cx = sw // 2
    a, b, road, c = (top + int(uh * k) for k in (BAND_A, BAND_B, ROAD_Y, BAND_C))
    # (tâm x, chân công trình)
    slots = [(int(sw * f), a) for f in (.08, .22, .36, .64, .78, .92)]
    slots += [(int(sw * f), b) for f in (.08, .22, .36, .64, .78, .92)]
    slots += [(int(sw * f), c) for f in (.09, .25, .41)]
    return {"cx": cx, "a": a, "b": b, "road": road, "c": c, "slots": slots, "top": top, "bottom": bottom,
            "citadel": (cx, a + 6)}


def _assign_slots(buildings, lay):
    """Công trình -> ô đất. Thành trì luôn ở giữa; còn lại dùng x,y đã lưu nếu có, hết chỗ thì bỏ qua."""
    free = list(range(len(lay["slots"])))
    placed, overflow = [], 0
    for b in buildings:
        if str(b.get("kind")) == "citadel" and not any(p[0] == "citadel" for p in placed):
            placed.append(("citadel", b, lay["citadel"]))
            continue
        if not free:
            overflow += 1
            continue
        pick = free[0]
        try:
            pref = (int(b.get("y")) * 5 + int(b.get("x"))) % len(lay["slots"])
            if pref in free:
                pick = pref
        except (TypeError, ValueError):
            pass
        free.remove(pick)
        placed.append((pick, b, lay["slots"][pick]))
    return placed, free, overflow


def _build_world(sw, sh, top, bottom, buildings, data, rng, phase=0.0, tick=0):
    pa.ANIM["phase"], pa.ANIM["tick"] = phase, tick
    lay = _layout(sw, sh, top, bottom)
    world = Image.new("RGB", (sw, sh), pa.GRASS[0])
    pa.paint_grass(world, rng)
    d = ImageDraw.Draw(world)
    cx, road_y = lay["cx"], lay["road"]
    placed, free_slots, overflow = _assign_slots(buildings, lay)
    has_citadel = any(p[0] == "citadel" for p in placed)

    # ── đường: ngang chính + dọc lên thành trì + quảng trường ──
    road, rd = pa.make_mask((sw, sh))
    for x in range(-8, sw + 9, 2):
        y = road_y + int(math.sin(x / (sw / 5.5)) * 3 + math.sin(x / 23) * 1.2)
        pa.ell(rd, x - 11, y - 9, x + 11, y + 9, fill=255)
    for y in range(lay["citadel"][1] - 2, sh + 8, 2):
        x = cx + int(math.sin(y / 26) * 2)
        pa.ell(rd, x - 10, y - 6, x + 10, y + 6, fill=255)
    plaza, pd = pa.make_mask((sw, sh))
    pa.ell(pd, cx - 36, road_y - 21, cx + 36, road_y + 21, fill=255)
    pa.ell(rd, cx - 36, road_y - 21, cx + 36, road_y + 21, fill=255)

    # ── nước: ao + dòng suối chảy ra mép dưới bên phải ──
    water, wd = pa.make_mask((sw, sh))
    py = lay["c"] - 18
    pa.ell(wd, int(sw * .66), py - 26, int(sw * .97), py + 22, fill=255)
    pa.ell(wd, int(sw * .60), py - 6, int(sw * .78), py + 20, fill=255)
    stream, sd = pa.make_mask((sw, sh))
    for i in range(0, 7):
        box = (int(sw * (.64 - i * .018)) - 8, py + 14 + i * 3, int(sw * (.64 - i * .018)) + 8, py + 28 + i * 3)
        pa.ell(wd, *box, fill=255)
        pa.ell(sd, *box, fill=255)
    pa.ell(wd, int(sw * .93), py - 10, sw + 12, py + 30, fill=255)

    # ── cảnh quan nền: ruộng + chuồng gia súc (vùng trống giữa các hàng nhà) ──
    gap_y0, gap_y1 = lay["a"] + 8, lay["b"] - 48
    queue = []
    exclusion = []  # (x0,y0,x1,y1) – cây cối tránh ra

    def block(x0, y0, x1, y1):
        exclusion.append((x0, y0, x1, y1))

    fx0, fx1 = int(sw * .62), int(sw * .86)
    fy0, fy1 = gap_y0 + 4, max(gap_y0 + 18, gap_y1 - 2)
    if fy1 - fy0 >= 14:
        pa.crop_field(d, fx0, fy0, fx1, fy1, rng)
        for ey, fn in pa.fence_box(d, fx0 - 3, fy0 - 1, fx1 + 3, fy1 + 3):
            queue.append((ey, fn))
        block(fx0 - 6, fy0 - 8, fx1 + 6, fy1 + 6)

    px0, px1 = int(sw * .09), int(sw * .34)
    py0, py1 = gap_y0 + 5, max(gap_y0 + 20, gap_y1)
    if py1 - py0 >= 14:
        for ey, fn in pa.fence_box(d, px0, py0, px1, py1):
            queue.append((ey, fn))
        queue.append((py0 + 12, lambda: pa.cow(d, px0 + 12, py0 + 12)))
        queue.append((py0 + 14, lambda: pa.pig(d, px0 + 36, py0 + 14)))
        queue.append((py1 - 2, lambda: pa.cow(d, px1 - 18, py1 - 3, True)))
        queue.append((py1 - 2, lambda: pa.trough(d, px0 + 20, py1 - 3)))
        block(px0 - 4, py0 - 8, px1 + 4, py1 + 6)

    # ── chặn vùng đất xây dựng, đường, quảng trường, nước ──
    for sx, sy in lay["slots"]:
        block(sx - 33, sy - 54, sx + 33, sy + 10)
    ccx, ccy = lay["citadel"]
    block(ccx - 50, ccy - 70, ccx + 50, ccy + 10)
    block(cx - 16, lay["a"], cx + 16, sh)
    block(0, road_y - 15, sw, road_y + 15)
    block(cx - 44, road_y - 26, cx + 44, road_y + 26)
    block(int(sw * .56), py - 34, sw, sh)

    # ── dải nền: đường → nước (vẽ lên ảnh trước) ──
    pa.paint_dirt(world, road, rng, plaza)
    pa.paint_water(world, water, rng, t=phase, tick=tick, stream=stream)
    d = ImageDraw.Draw(world)

    # ── cây rừng: dày ở rìa ảnh, thưa giữa; trừ vùng bị chặn ──
    def blocked(x, y, r=7, tall=0):
        # Hộp bao của sprite: rộng ±r, cao `tall` phía trên chân. Chạm vùng chặn là bỏ.
        for x0, y0, x1, y1 in exclusion:
            if x + r > x0 and x - r < x1 and y > y0 and y - tall < y1 + 3:
                return True
        return False

    step = 17
    for gy in range(top - 18, sh + 14, step):
        for gx in range(-6, sw + 10, step):
            x = gx + rng.randint(-6, 6)
            y = gy + rng.randint(-5, 5)
            edge = min(x, sw - x, y - top + 14, sh - y) / max(sw, sh)
            chance = .92 if edge < .035 else .5 if edge < .10 else .13
            if rng.random() > chance or blocked(x, y, 9, 30):
                continue
            kind = rng.choices([0, 1, 2, 3], [5, 3, 2, 1.6])[0]
            queue.append((y, (lambda x=x, y=y, k=kind: pa.tree(d, x, y, k))))

    # ── đồ lặt vặt: bụi cây, đá, hoa, nấm, thùng, hàng rào... ──
    for _ in range(sw * sh // 1500):
        x, y = rng.randint(4, sw - 4), rng.randint(top - 6, bottom + 6)
        if blocked(x, y, 3):
            continue
        r = rng.random()
        if r < .24:
            queue.append((y, lambda x=x, y=y: pa.bush(d, x, y)))
        elif r < .42:
            queue.append((y, lambda x=x, y=y: pa.rock(d, x, y, 1)))
        elif r < .86:
            queue.append((y, lambda x=x, y=y, s=rng.random(): pa.flowers(d, x, y, random.Random(int(s * 1e6)))))
        elif r < .93:
            queue.append((y, lambda x=x, y=y: pa.mushroom(d, x, y)))
        else:
            queue.append((y, lambda x=x, y=y: pa.stump(d, x, y)))

    # lều + lửa trại nhỏ ven rừng bên trái, biển chỉ đường ở ngã tư
    tx, ty = int(sw * .035), lay["c"] - 30
    queue.append((ty, lambda: (pa.tent(d, tx + 6, ty), pa.campfire(d, tx + 26, ty + 2))))
    queue.append((road_y - 10, lambda: pa.signpost(d, cx - 48, road_y - 15)))
    queue.append((road_y + 16, lambda: (pa.lamp(d, cx - 42, road_y + 16), pa.lamp(d, cx + 42, road_y + 16))))
    queue.append((road_y + 17, lambda: pa.bench(d, cx + 22, road_y + 24)))
    queue.append((road_y + 2, lambda: pa.fountain(d, cx, road_y + 2)))
    queue.append((road_y + 20, lambda: (pa.barrel(d, cx - 24, road_y + 20), pa.crate(d, cx - 18, road_y + 21, (230, 70, 56)))))

    # ao: sen, lau sậy, cầu tàu gỗ
    queue.append((py + 3, lambda: (pa.lily(d, int(sw * .78), py + 4), pa.lily(d, int(sw * .84), py - 6),
                                    pa.lily(d, int(sw * .90), py + 8))))
    queue.append((py + 14, lambda: (pa.reeds(d, int(sw * .69), py + 13), pa.reeds(d, int(sw * .95), py + 16))))
    dock_x = int(sw * .66)

    def _dock():
        pa.rect(d, dock_x, py - 4, dock_x + 18, py + 3, fill=pa.WOOD_LIGHT, outline=pa.OUT)
        for xx in range(dock_x + 3, dock_x + 17, 4):
            pa.line(d, xx, py - 3, xx, py + 2, pa.WOOD)
        pa.rect(d, dock_x + 19, py - 3, dock_x + 21, py + 2, fill=pa.WOOD_DARK, outline=pa.OUT)
        pa.poly(d, [(dock_x + 24, py + 7), (dock_x + 38, py + 7), (dock_x + 35, py + 12), (dock_x + 27, py + 12)],
                fill=pa.WOOD, outline=pa.OUT)
    queue.append((py + 12, _dock))
    bx0, by0 = int(sw * .815), py + 2
    bsx = int(round(bx0 + 14 * math.sin(phase * math.tau)))
    bsy = int(round(by0 + 3 * math.sin(phase * math.tau * 2)))
    queue.append((bsy + 6, lambda: pa.boat(d, bsx, bsy, tick)))

    # ── công trình đã sở hữu ──
    labels = []
    for slot, b, (bx, by) in placed:
        kind, level = str(b.get("kind", "house")), int(b.get("level", 1) or 1)
        queue.append((by, (lambda bx=bx, by=by, k=kind, lv=level: pa.draw_building(d, bx, by, k, lv))))
        labels.append((bx, by, kind, level))
    if not has_citadel:
        queue.append((lay["citadel"][1], lambda: pa.construction_plot(d, *lay["citadel"])))
    elif free_slots:
        nx, ny = lay["slots"][free_slots[0]]
        queue.append((ny, lambda: pa.construction_plot(d, nx, ny)))

    # ── dân làng: người làm việc tại công trình + người đi lại trên đường ──
    prng = random.Random(sw * 31 + sh + len(buildings) * 7)
    RED, BLUE, GREEN, YEL, PUR, WHT = (186, 70, 58), (61, 92, 174), (88, 140, 82), (210, 160, 56), (140, 96, 170), (238, 234, 226)
    GRAY, DKGRAY = (150, 154, 166), (110, 114, 128)
    STRAW, HELM, MINER = (226, 168, 70), (170, 60, 52), (230, 196, 70)
    hairs = [(70, 46, 34), (30, 28, 34), (190, 140, 60), (120, 70, 40)]
    walkers = []   # (x, y, body, hair, hat, tool, carry, pace_x, pace_y, offset)

    # (dx, dy, body, hat, tool, carry, pace) – dy <= 3 để không bị nhãn công trình che
    STAFF = {
        "market": [(13, 2, RED, None, None, None, 0), (-15, 2, BLUE, STRAW, None, "basket", 3), (-6, 3, GREEN, None, None, "basket", 2), (24, 2, PUR, None, None, "sack", 2)],
        "farm": [(18, 3, GREEN, STRAW, "hoe", None, 0), (30, 2, YEL, STRAW, None, "basket", 3), (-18, 2, RED, STRAW, None, "sack", 2)],
        "lumber_mill": [(-30, 2, GREEN, None, "axe", None, 0), (-4, 3, RED, None, None, "log", 4), (30, 2, BLUE, None, None, "log", 3)],
        "quarry": [(-26, 2, MINER, MINER, "pick", None, 0), (22, 2, MINER, MINER, "pick", None, 0), (2, 4, BLUE, MINER, None, "ore", 3)],
        "iron_mine": [(-18, 3, MINER, MINER, "pick", None, 0), (28, 1, GRAY, MINER, None, "ore", 3), (0, 5, RED, MINER, None, "ore", 4)],
        "barracks": [(-24, 3, GRAY, HELM, "sword", None, 0), (-12, 3, GRAY, HELM, "sword", None, 0), (30, 3, GRAY, HELM, "spear", None, 0)],
        "academy": [(20, 3, BLUE, None, "book", None, 2), (-6, 3, WHT, None, "book", None, 3), (34, 2, PUR, None, None, None, 3)],
        "temple": [(-8, 4, WHT, None, None, None, 2), (10, 4, WHT, None, None, None, 2), (26, 3, YEL, None, None, "basket", 3)],
        "watchtower": [(-14, 3, GRAY, HELM, "spear", None, 0), (14, 3, GRAY, HELM, None, None, 3)],
        "port": [(-26, 0, BLUE, STRAW, "rod", None, 0), (-8, 0, GREEN, None, None, "fish", 0), (-34, 5, RED, None, None, "crate", 2)],
        "observatory": [(24, 3, BLUE, None, "book", None, 2), (-24, 3, PUR, None, None, None, 2)],
        "wonder": [(-32, 3, YEL, None, None, "basket", 3), (32, 3, WHT, None, None, None, 3), (-20, 4, BLUE, None, None, None, 3)],
        "house": [(-20, 3, GREEN, None, None, "basket", 2), (22, 3, BLUE, None, None, None, 0)],
        "citadel": [(-12, 3, GRAY, HELM, "spear", None, 0), (12, 3, GRAY, HELM, "spear", None, 0), (-30, 3, YEL, None, None, "sack", 3), (30, 3, RED, None, None, "basket", 3)],
    }
    for k, (slot, b, (bx, by)) in enumerate(placed):
        kind, level = str(b.get("kind", "house")), int(b.get("level", 1) or 1)
        crew = STAFF.get(kind, STAFF["house"])
        for j, (dx, dy, body, hat, tool, carry, pace) in enumerate(crew[: 2 + (level >= 2) + (level >= 4)]):
            walkers.append((bx + dx, by + dy, body, hairs[(k + j) % 4], hat, tool, carry, pace, 0, (k * .37 + j * .29)))

    # người đi dọc đường ngang / đường dọc, mang hàng như ảnh mẫu
    n_walk = min(22, 10 + len(buildings))
    carries = [None, "tomato", "basket", "crate", "sack", None, "log", "basket"]
    for i in range(n_walk):
        body = [BLUE, RED, GREEN, YEL, PUR, (60, 130, 140)][i % 6]
        hat = STRAW if i % 4 == 1 else None
        if i % 5 == 3 and sh - road_y > 60:  # đường dọc
            y = int(road_y + 24 + prng.random() * (sh - road_y - 52)) if sh - road_y > 60 else road_y + 20
            walkers.append((cx + prng.randint(-8, 8), y, body, hairs[i % 4], hat, None, carries[i % 8], 0, 12, i * .23))
        else:
            x = int(sw * (.07 + .86 * ((i * 0.137 + .05) % 1)))
            y = road_y + int(math.sin(x / (sw / 5.5)) * 3) + prng.randint(-6, 8)
            walkers.append((x, y, body, hairs[i % 4], hat, None, carries[i % 8], 14, 0, i * .19))
    # khách quanh đài phun nước
    for i in range(2):
        ang = i * 3.1 + 1.2
        walkers.append((cx + int(math.cos(ang) * 40), road_y + 8 + int(math.sin(ang) * 8),
                        [PUR, GREEN, YEL, BLUE][i], hairs[i], STRAW if i == 2 else None, None, "tomato" if i == 1 else None, 5, 3, i * .31))

    for (wx, wy, body, hair, hat, tool, carry, pax, pay, off) in walkers:
        wave = pa.tri(phase + off)
        x = int(round(wx + pax * wave))
        y = int(round(wy + pay * wave))
        moving = (pax or pay) and not tool
        step = (tick + int(off * 10)) % 2 if moving else 0
        queue.append((y + 4, lambda x=x, y=y, b=body, h=hair, ht=hat, t=tool, c=carry, st=step, tk=tick + int(off * 7):
                      pa.person(d, x, y + 4, b, h, ht, st, t, c, tk)))
    # ── xe ngựa chở hàng: các xe cách đều nhau, sau mỗi vòng GIF xe i đến đúng chỗ xe i+1 nên lặp khít ──
    span = sw + 90
    n_cart = 3
    gap = span / n_cart
    for i in range(n_cart):
        cxp = -45 + ((i * gap + phase * gap + 25) % span)
        bump = max(0.0, 1 - ((cxp - cx) / 38.0) ** 2)   # vòng qua phía nam đài phun nước
        cyp = road_y + 3 + int(math.sin(cxp / (sw / 5.5)) * 3) + int(10 * bump)
        queue.append((cyp + 2, lambda x=int(cxp), y=int(cyp), tk=tick, ld=i: pa.cart(d, x, y + 2, tk + ld, ld)))

    # ── trẻ con chạy vòng quanh đài phun nước, chó đuổi theo ──
    kid_cols = [(214, 88, 80), (90, 150, 214), (120, 190, 100), (240, 190, 70)]
    for i in range(4):
        u = phase + i / 4.0
        kx = cx + int(math.cos(u * 6.283) * 32)
        ky = road_y + 4 + int(math.sin(u * 6.283) * 16)
        queue.append((ky + 2, lambda x=kx, y=ky, i=i, tk=tick: pa.kid(d, x, y + 2, kid_cols[i], hairs[i], (tk + i) % 2)))
    u = phase - .1
    queue.append((road_y + 20, lambda x=cx + int(math.cos(u * 6.283) * 34), y=road_y + 4 + int(math.sin(u * 6.283) * 16), tk=tick:
                  pa.dog(d, x, y + 2, tk % 2, tk)))
    # trẻ con + chó nhỏ chơi gần cổng thành
    u2 = pa.tri(phase * 2 + .3)
    queue.append((road_y - 14, lambda x=int(cx - 60 + 18 * u2), y=road_y - 14, tk=tick: pa.kid(d, x, y, (230, 120, 170), (60, 40, 30), tk % 2)))
    queue.append((road_y - 14, lambda x=int(cx - 74 + 18 * pa.tri(phase * 2 + .45)), y=road_y - 13, tk=tick: pa.dog(d, x, y, tk % 2, tk, (110, 92, 80))))

    # ── mèo ngồi cạnh nhà / ghế, ngoài ra có chó đi tuần ──
    cat_spots = [(bx - 27, by + 2) for _, _, (bx, by) in placed[1:3]] or [(int(sw * .08), lay["c"] - 24)]
    cat_spots.append((cx + 36, road_y + 22))
    for k, (kx, ky) in enumerate(cat_spots[:3]):
        queue.append((ky, lambda x=kx, y=ky, tk=tick, k=k: pa.cat(d, x, y, tk + k, [(230, 150, 70), (70, 66, 80), (240, 236, 228)][k % 3])))
    queue.append((road_y + 8, lambda x=int(sw * .3 + 22 * pa.tri(phase + .2)), y=road_y + 8, tk=tick: pa.dog(d, x, y, tk % 2, tk)))

    # người bán hàng ở chợ: bong bóng đồng xu nhấp nháy
    for slot, b, (bx, by) in placed:
        if str(b.get("kind")) == "market":
            queue.append((by + 6, lambda bx=bx, by=by: pa.coin(d, bx + 13, by - 16 + (tick % 2))))
    for fx, fy in [(int(sw * .72), road_y - 30), (int(sw * .52), road_y + 38)]:
        queue.append((fy + 2, lambda fx=fx, fy=fy: pa.chicken(d, fx, fy + 2)))

    # bướm bay chập chờn quanh vườn hoa / ruộng (đường bay lặp khít theo phase)
    bf_cols = [(250, 170, 60), (240, 110, 170), (130, 190, 250), (250, 240, 120)]
    for i in range(5):
        a = phase * math.tau + i * 1.7
        hx = int(sw * (.12 + .2 * i)) + int(math.cos(a) * 14 + math.sin(a * 2 + i) * 5)
        hy = lay["b"] - 8 + (i % 2) * 26 + int(math.sin(a) * 9)
        queue.append((hy + 90, lambda x=hx, y=hy, i=i: pa.butterfly(d, x, y, tick + i, bf_cols[i % 4])))
    # chim bay ngang qua bầu trời, vòng lại khít sau 1 chu kỳ GIF
    for i in range(4):
        bxp = -20 + ((phase * 1.0 + i / 4.0) % 1.0) * (sw + 40)
        byp = top + 14 + i * 22 + int(math.sin((phase + i * .25) * math.tau * 2) * 4)
        queue.append((byp + 200, lambda x=int(bxp), y=byp, i=i: pa.bird(d, x, y, tick + i)))
    # vẽ theo chiều sâu: y nhỏ (xa) trước, y lớn (gần) sau
    queue.sort(key=lambda it: it[0])
    for _, fn in queue:
        fn()
    return world, labels, overflow


# ───────────────────────── HUD pixel ─────────────────────────
ICONS = {
    "gold": (["..####..", ".#YYYY#.", "#YhYYYd#", "#YhYYYd#", "#YYYYdd#", "#YYYdddd", ".#YddD#.", "..####.."],
             {"#": (92, 58, 12), "Y": (255, 205, 60), "h": (255, 244, 170), "d": (214, 150, 30), "D": (170, 110, 20)}),
    "wood": (["........", ".######.", "#BbBBBB#", "#BoooB#.", "#BoOoB#.", "#BoooB#.", ".######.", "........"],
             {"#": (50, 30, 18), "B": (150, 98, 58), "b": (190, 134, 82), "o": (210, 168, 106), "O": (150, 98, 58)}),
    "stone": (["........", "...####.", "..#sSss#", ".#sSssdd", "#sSsssd#", "#sssdddd", ".#dddd#.", "..####.."],
              {"#": (50, 54, 66), "s": (160, 164, 174), "S": (214, 218, 226), "d": (112, 118, 132)}),
    "food": (["...g....", "..gG....", ".#RRR#..", "#RhRRR#.", "#RhRRR#.", "#RRRRR#.", ".#RRR#..", "..###..."],
             {"#": (80, 20, 24), "R": (222, 56, 52), "h": (255, 170, 160), "g": (90, 60, 30), "G": (88, 176, 72)}),
    "iron": (["........", "..#####.", ".#iIIIi#", "#iIIIiii#"[:8], "#iiiiddd", "#idddd#.", ".#####..", "........"],
             {"#": (40, 46, 58), "i": (150, 164, 184), "I": (220, 230, 244), "d": (96, 108, 128)}),
    "gems": (["..####..", ".#cCCc#.", "#cCwcdd#", ".#cccd#.", "..#cd#..", "...#d#..", "....#...", "........"],
             {"#": (20, 50, 100), "c": (70, 190, 255), "C": (140, 226, 255), "w": (255, 255, 255), "d": (36, 120, 220)}),
    "crown": (["........", "#.#.#.#.", "#Y#Y#Y#.", "#YYYYYY#", "#YhYhYY#", "#YYYYYY#", ".######.", "........"],
              {"#": (92, 58, 12), "Y": (255, 205, 60), "h": (255, 244, 170)}),
}


def _icon(d, x, y, name, px=2):
    rows, pal = ICONS[name]
    for j, row in enumerate(rows):
        for i, ch in enumerate(row[:8]):
            if ch != "." and ch in pal:
                d.rectangle((x + i * px, y + j * px, x + i * px + px - 1, y + j * px + px - 1), fill=pal[ch])


def _panel(d, box, fill=(22, 30, 40, 232), border=(224, 184, 96, 255)):
    x0, y0, x1, y1 = box
    d.rounded_rectangle((x0 + 2, y0 + 3, x1 + 2, y1 + 3), radius=8, fill=(0, 0, 0, 90))
    d.rounded_rectangle(box, radius=8, fill=fill, outline=(78, 52, 30, 255), width=4)
    d.rounded_rectangle((x0 + 3, y0 + 3, x1 - 3, y1 - 3), radius=5, outline=border, width=2)


def _tag(d, cx, y, text, f):
    w = d.textbbox((0, 0), text, font=f)[2]
    d.rounded_rectangle((cx - w // 2 - 7, y, cx + w // 2 + 7, y + 19), radius=5, fill=(30, 22, 18, 150), outline=(214, 172, 92, 200), width=1)
    d.text((cx - w // 2, y + 3), text, font=f, fill=(255, 238, 190))


def render_kingdom_image(data, resources, buildings, size=(1000, 650), phase=0.0, tick=0):
    """Vẽ một khung hình (PIL RGB). phase 0..1 điều khiển dân làng đi lại – dùng cho GIF."""
    buildings = list(buildings or [])
    width, height = size
    sw, sh = max(1, width // SCALE), max(1, height // SCALE)
    top, bottom = 84 // SCALE, sh - 100 // SCALE
    # Địa hình theo tên vương quốc: cùng một vương quốc luôn có cùng khung cảnh, chỉ thêm công trình.
    seed = int(hashlib.sha256(str(data.get("name", "kingdom")).encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    world, labels, overflow = _build_world(sw, sh, top, bottom, buildings, data, rng, phase, tick)

    im = world.resize((width, height), Image.Resampling.NEAREST).convert("RGBA")
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # nhãn công trình
    tag_font = font(11)
    for bx, by, kind, level in labels:
        name = safe_text(BUILDINGS.get(kind, {}).get("name", kind), kind)
        _tag(d, bx * SCALE, (by + 5) * SCALE, f"{name} · Cấp {level}", tag_font)

    # thanh tiêu đề
    _panel(d, (14, 12, width - 14, 80))
    if data.get("emblem"):
        d.text((32, 24), safe_text(data["emblem"], "♜"), font=font(28), fill=(255, 220, 130), stroke_width=1, stroke_fill=(62, 43, 24))
    else:
        _icon(d, 30, 26, "crown", 4)
    name = safe_text(data.get("name", "Vương quốc"), "Vương quốc")[:28]
    d.text((76, 21), name, font=font(23), fill=(255, 231, 176), stroke_width=1, stroke_fill=(62, 43, 24))
    d.text((78, 51), f"DÂN SỐ {fmt_num(data.get('population', 0))}  •  UY DANH {fmt_num(data.get('prestige', 0))}", font=font(12), fill=(229, 228, 208))
    extra = f"  (+{overflow})" if overflow else ""
    d.rounded_rectangle((width - 206, 26, width - 30, 64), radius=7, fill=(52, 38, 26, 245), outline=(214, 172, 92, 255), width=2)
    d.text((width - 192, 36), f"{len(buildings)} CÔNG TRÌNH{extra}", font=font(13), fill=(255, 224, 147))

    # thanh tài nguyên
    _panel(d, (14, height - 86, width - 14, height - 14))
    items = [("gold", "VÀNG"), ("wood", "GỖ"), ("stone", "ĐÁ"), ("food", "LƯƠNG THỰC"), ("iron", "SẮT"), ("gems", "NGỌC")]
    cell = (width - 52) // len(items)
    for i, (rkey, label) in enumerate(items):
        x = 30 + i * cell
        if i:
            d.line((x - 10, height - 72, x - 10, height - 30), fill=(120, 96, 60, 200), width=2)
        _icon(d, x, height - 69, rkey, 3)
        d.text((x + 32, height - 70), label, font=font(10), fill=(214, 200, 160))
        d.text((x + 32, height - 52), fmt_num(resources.get(rkey, 0)), font=font(17), fill=(255, 255, 246))

    return Image.alpha_composite(im, ov).convert("RGB")


def render_kingdom(data, resources, buildings, size=(1000, 650)):
    buildings = list(buildings or [])
    signature = repr((data, resources, [(b.get("kind"), b.get("level"), b.get("x"), b.get("y")) for b in buildings], size, "village-v7"))
    key = hashlib.sha256(signature.encode()).hexdigest()[:24]
    IMAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = IMAGE_CACHE_DIR / f"kingdom-{key}.png"
    if path.exists():
        return path
    render_kingdom_image(data, resources, buildings, size).save(path, quality=95, optimize=True)
    return path
