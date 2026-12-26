"""Túi đồ, mua bán, trang bị, sử dụng vật phẩm, chế tạo."""
from __future__ import annotations

import random

from . import config, economy, items, quests
from .database import GameError, connect, guard, many, now as _now, one, tx
from .players import (check_cd, cd_set, daily_count, daily_incr, load_profile, save_vitals)


def _item(item_id: str) -> items.Item:
    it = items.CATALOG.get(item_id)
    if not it:
        raise GameError("Vật phẩm không tồn tại.")
    return it


async def get_inventory(uid: int) -> dict[str, int]:
    async with connect() as db:
        rows = await many(db, "SELECT item_id, qty FROM game_inventory WHERE user_id=?", (uid,))
    return {r["item_id"]: r["qty"] for r in rows}


async def get_equipment(uid: int) -> dict[str, str]:
    async with connect() as db:
        rows = await many(db, "SELECT slot, item_id FROM game_equipment WHERE user_id=?", (uid,))
    return {r["slot"]: r["item_id"] for r in rows}


async def item_enabled(db, item_id: str) -> bool:
    r = await one(db, "SELECT enabled FROM game_items WHERE item_id=?", (item_id,))
    return bool(r and r["enabled"])


async def event_active(db, key: str, now: int) -> bool:
    r = await one(db, "SELECT 1 FROM game_events WHERE event=? AND start_ts<=? AND end_ts>?", (key, now, now))
    return r is not None


async def active_events() -> list[dict]:
    now = _now()
    async with connect() as db:
        rows = await many(db, "SELECT * FROM game_events WHERE end_ts>?", (now,))
    return [dict(r) for r in rows if r["start_ts"] <= now]


async def grant_item(db, uid: int, item_id: str, qty: int) -> int:
    """Cấp vật phẩm (trong transaction). Trả về số lượng thực sự cộng vào (bị chặn bởi giới hạn cộng dồn)."""
    it = _item(item_id)
    if qty <= 0:
        return 0
    r = await one(db, "SELECT qty FROM game_inventory WHERE user_id=? AND item_id=?", (uid, item_id))
    have = r["qty"] if r else 0
    add = max(0, min(qty, it.stack - have))
    if add <= 0:
        return 0
    if r:
        await db.execute("UPDATE game_inventory SET qty=qty+? WHERE user_id=? AND item_id=?", (add, uid, item_id))
    else:
        await db.execute("INSERT INTO game_inventory(user_id,item_id,qty) VALUES (?,?,?)", (uid, item_id, add))
    if it.cat == "rare" and it.use and "perm" in it.use:
        await db.execute("UPDATE game_players SET rare_count=rare_count+? WHERE user_id=?", (add, uid))
    return add


async def take_item(db, uid: int, item_id: str, qty: int) -> None:
    r = await one(db, "SELECT qty FROM game_inventory WHERE user_id=? AND item_id=?", (uid, item_id))
    if not r or r["qty"] < qty or qty <= 0:
        raise GameError("Bạn không có đủ vật phẩm này.")
    if r["qty"] == qty:
        await db.execute("DELETE FROM game_inventory WHERE user_id=? AND item_id=?", (uid, item_id))
    else:
        await db.execute("UPDATE game_inventory SET qty=qty-? WHERE user_id=? AND item_id=?", (qty, uid, item_id))


# ----------------------------------------------------------------------------------------------
# Mua
# ----------------------------------------------------------------------------------------------
async def check_buyable(db, uid: int, it: items.Item, qty: int, now: int) -> None:
    prof = await load_profile(db, uid, now)
    if not prof:
        raise GameError("Bạn chưa có nhân vật.")
    if not it.buyable or not await item_enabled(db, it.id):
        raise GameError("Vật phẩm này hiện không được bán.")
    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
        raise GameError("Số lượng không hợp lệ.")
    if it.event and not await event_active(db, it.event, now):
        raise GameError("Vật phẩm sự kiện này hiện không mở bán.")
    if prof.level < it.req:
        raise GameError(f"Cần đạt **cấp {it.req}** ({config.realm_label(it.req)}) để mua vật phẩm này (bạn: cấp {prof.level}).")
    have = (await one(db, "SELECT qty FROM game_inventory WHERE user_id=? AND item_id=?", (uid, it.id)))
    have = have["qty"] if have else 0
    if it.stack == 1:
        if qty != 1:
            raise GameError("Vật phẩm này chỉ mua từng cái một.")
        if have >= 1:
            raise GameError("Bạn đã sở hữu vật phẩm này rồi.")
        if it.use and "perm" in it.use and await one(db, "SELECT 1 FROM game_effects WHERE user_id=? AND kind=?",
                                                     (uid, f"perm:{it.id}")):
            raise GameError("Bạn đã sử dụng vật phẩm này rồi (chỉ dùng được một lần).")
    elif have + qty > it.stack:
        raise GameError(f"Vượt giới hạn túi đồ: tối đa **{it.stack}** {it.name} (bạn có {have}).")


async def buy(uid: int, item_id: str, qty: int = 1) -> str:
    it = _item(item_id)
    now = _now()
    async with guard(uid):
        async with connect() as db:
            await check_buyable(db, uid, it, qty, now)
        total = it.price * qty                                   # giá luôn lấy từ catalog, không tin client
        tx_id = await economy.charge(uid, total, f"Mua {it.name}" + (f" x{qty}" if qty > 1 else ""), "purchase", it.id)
        try:
            async with tx() as db:
                await check_buyable(db, uid, it, qty, now)      # kiểm tra lại trong transaction
                added = await grant_item(db, uid, it.id, qty)
                if added != qty:
                    raise GameError("Không thể thêm vật phẩm vào túi đồ.")
                if it.cat == "rare":
                    await quests.track(db, uid, "rare", qty, now)
                await quests.refresh(db, uid, now)
                cur = await db.execute(economy.mark_done_sql(), (now, tx_id))
                if cur.rowcount != 1:
                    raise GameError("Giao dịch không hợp lệ.")
        except Exception as e:
            refunded = await economy.refund(tx_id)
            msg = str(e) if isinstance(e, GameError) else "Có lỗi khi giao hàng."
            raise GameError(f"{msg} " + ("Tiền đã được hoàn lại đầy đủ." if refunded else "Vui lòng liên hệ admin."))
    return f"✅ Đã mua **{it.label}**" + (f" x{qty}" if qty > 1 else "") + f" với giá **{total:,}** {config.MONEY}."


# ----------------------------------------------------------------------------------------------
# Bán
# ----------------------------------------------------------------------------------------------
async def sell(uid: int, item_id: str, qty: int = 1) -> str:
    it = _item(item_id)
    now = _now()
    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
        raise GameError("Số lượng không hợp lệ.")
    if it.sell <= 0:
        raise GameError("Vật phẩm này không thể bán.")
    async with guard(uid):
        async with tx() as db:
            r = await one(db, "SELECT qty FROM game_inventory WHERE user_id=? AND item_id=?", (uid, it.id))
            if not r:
                raise GameError("Bạn không sở hữu vật phẩm này.")
            eq = await one(db, "SELECT 1 FROM game_equipment WHERE user_id=? AND item_id=?", (uid, it.id))
            if eq:
                raise GameError("Vật phẩm đang được trang bị — hãy tháo ra trước khi bán.")
            await take_item(db, uid, it.id, qty)
            money = it.sell * qty
            tid = await economy.queue_reward(db, uid, money, f"Bán {it.name}" + (f" x{qty}" if qty > 1 else ""), "sell", it.id)
            await quests.refresh(db, uid, now)
        await economy.settle(tid)
    return f"💱 Đã bán **{it.label}** x{qty} và nhận **{money:,}** {config.MONEY}."


# ----------------------------------------------------------------------------------------------
# Trang bị
# ----------------------------------------------------------------------------------------------
async def equip(uid: int, item_id: str) -> str:
    it = _item(item_id)
    if not it.slot:
        raise GameError("Vật phẩm này không thể trang bị.")
    now = _now()
    async with guard(uid):
        async with tx() as db:
            prof = await load_profile(db, uid, now)
            if not prof:
                raise GameError("Bạn chưa có nhân vật.")
            if not await one(db, "SELECT 1 FROM game_inventory WHERE user_id=? AND item_id=?", (uid, it.id)):
                raise GameError("Bạn không sở hữu vật phẩm này.")
            if prof.level < it.req:
                raise GameError(f"Cần cấp **{it.req}** để trang bị (bạn: cấp {prof.level}).")
            if prof.equipment.get(it.slot) == it.id:
                raise GameError("Bạn đang trang bị vật phẩm này rồi.")
            await db.execute("INSERT INTO game_equipment(user_id,slot,item_id) VALUES (?,?,?) "
                             "ON CONFLICT(user_id,slot) DO UPDATE SET item_id=excluded.item_id", (uid, it.slot, it.id))
            new = await load_profile(db, uid, now)
            await save_vitals(db, uid, min(prof.hp, new.stats.hp), prof.qi, now)
    return f"🎽 Đã trang bị **{it.label}** vào ô **{items.SLOT_NAME[it.slot]}**."


async def unequip(uid: int, slot: str) -> str:
    if slot not in items.SLOT_NAME:
        raise GameError("Ô trang bị không hợp lệ.")
    now = _now()
    async with guard(uid):
        async with tx() as db:
            prof = await load_profile(db, uid, now)
            if not prof:
                raise GameError("Bạn chưa có nhân vật.")
            iid = prof.equipment.get(slot)
            if not iid:
                raise GameError(f"Ô **{items.SLOT_NAME[slot]}** đang trống.")
            await db.execute("DELETE FROM game_equipment WHERE user_id=? AND slot=?", (uid, slot))
            new = await load_profile(db, uid, now)
            await save_vitals(db, uid, min(prof.hp, new.stats.hp), prof.qi, now)
    return f"🧰 Đã tháo **{items.CATALOG[iid].label}**."


# ----------------------------------------------------------------------------------------------
# Sử dụng
# ----------------------------------------------------------------------------------------------
def _roll_chest(chest_id: str) -> tuple[str, int | str, int]:
    rows = items.CHESTS[chest_id]
    pick = random.choices(rows, weights=[r[0] for r in rows])[0]
    if pick[1] == "money":
        return "money", random.randint(pick[2], pick[3]), 0
    return "item", pick[2], random.randint(pick[3], pick[4])


async def use_item(uid: int, item_id: str, qty: int = 1) -> str:
    it = _item(item_id)
    if not it.use:
        raise GameError("Vật phẩm này không thể sử dụng trực tiếp.")
    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
        raise GameError("Số lượng không hợp lệ.")
    if "chest" not in it.use:
        qty = 1                                                    # đan dược dùng từng viên một
    elif qty > 10:
        raise GameError("Mỗi lần chỉ mở tối đa 10 rương.")
    now = _now()
    money_rewards: list[int] = []
    async with guard(uid):
        async with tx() as db:
            prof = await load_profile(db, uid, now)
            if not prof:
                raise GameError("Bạn chưa có nhân vật.")
            if prof.level < it.req:
                raise GameError(f"Cần cấp **{it.req}** để sử dụng {it.name}.")
            if not await one(db, "SELECT 1 FROM game_inventory WHERE user_id=? AND item_id=? AND qty>=?", (uid, it.id, qty)):
                raise GameError("Bạn không có đủ vật phẩm này.")
            await check_cd(db, uid, f"use:{it.id}", now, it.name)
            if it.daily is not None:
                used = await daily_count(db, uid, f"daily:{it.id}", now)
                if used + qty > it.daily:
                    raise GameError(f"Mỗi ngày chỉ dùng tối đa **{it.daily}** {it.name} (hôm nay đã dùng {used}).")
            u = it.use
            text = ""
            if "heal_pct" in u:
                if prof.hp >= prof.stats.hp:
                    raise GameError("HP của bạn đã đầy.")
                hp = min(prof.stats.hp, prof.hp + int(prof.stats.hp * u["heal_pct"]))
                await save_vitals(db, uid, hp, prof.qi, now)
                text = f"❤️ Hồi **{hp - prof.hp:,} HP** ({hp:,}/{prof.stats.hp:,})."
            elif "qi_pct" in u:
                if prof.qi >= prof.max_qi:
                    raise GameError("Linh lực của bạn đã đầy.")
                qi = min(prof.max_qi, prof.qi + int(prof.max_qi * u["qi_pct"]))
                await save_vitals(db, uid, prof.hp, qi, now)
                text = f"🔹 Hồi **{qi - prof.qi:,} linh lực** ({qi:,}/{prof.max_qi:,})."
            elif "buff" in u:
                kind = u["buff"]
                if prof.effect(kind):
                    raise GameError("Bạn đang có hiệu ứng cùng loại, hãy đợi nó hết hiệu lực (không cộng dồn).")
                await db.execute("INSERT INTO game_effects(user_id,kind,value,expires_ts) VALUES (?,?,?,?) "
                                 "ON CONFLICT(user_id,kind) DO UPDATE SET value=excluded.value, expires_ts=excluded.expires_ts",
                                 (uid, kind, float(u["value"]), now + int(u["secs"])))
                text = f"✨ Hiệu ứng **{it.name}** có hiệu lực trong {int(u['secs']) // 60} phút."
            elif "perm" in u:
                kind = f"perm:{it.id}"
                if await one(db, "SELECT 1 FROM game_effects WHERE user_id=? AND kind=?", (uid, kind)):
                    raise GameError("Bạn đã sử dụng vật phẩm này rồi.")
                await db.execute("INSERT INTO game_effects(user_id,kind,value,expires_ts) VALUES (?,?,1,0)", (uid, kind))
                text = "💎 Chỉ số của bạn được tăng vĩnh viễn!"
            elif "chest" in u:
                lines = []
                for _ in range(qty):
                    kind, what, n = _roll_chest(u["chest"])
                    if kind == "money":
                        tid = await economy.queue_reward(db, uid, what, f"Mở {it.name}", "chest", it.id)
                        money_rewards.append(tid)
                        lines.append(f"{config.MONEY} {what:,}")
                    else:
                        got = await grant_item(db, uid, what, n)
                        lines.append(f"{items.CATALOG[what].label} x{got}" if got else f"{items.CATALOG[what].label} (túi đầy)")
                text = "📦 Mở được: " + ", ".join(lines)
            await take_item(db, uid, it.id, qty)
            if it.daily is not None:
                await daily_incr(db, uid, f"daily:{it.id}", now, qty)
            await cd_set(db, uid, f"use:{it.id}", max(it.cd, config.CD["use"]), now)
            await db.execute("UPDATE game_players SET items_used=items_used+? WHERE user_id=?", (qty, uid))
            await quests.track(db, uid, "use_item", qty, now)
            await quests.refresh(db, uid, now)
        await economy.settle(money_rewards)
    return f"Đã dùng **{it.label}**" + (f" x{qty}" if qty > 1 else "") + f"\n{text}"


# ----------------------------------------------------------------------------------------------
# Chế tạo
# ----------------------------------------------------------------------------------------------
async def craft(uid: int, item_id: str) -> str:
    recipe = items.RECIPES.get(item_id)
    if not recipe:
        raise GameError("Không có công thức này.")
    it = _item(item_id)
    now = _now()
    async with guard(uid):
        async with tx() as db:
            prof = await load_profile(db, uid, now)
            if not prof:
                raise GameError("Bạn chưa có nhân vật.")
            if prof.level < it.req:
                raise GameError(f"Cần cấp **{it.req}** để chế tạo {it.name}.")
            for mat, n in recipe.items():
                await take_item(db, uid, mat, n)
            if await grant_item(db, uid, item_id, 1) != 1:
                raise GameError("Túi đồ đầy, không thể nhận thêm vật phẩm này.")
            await quests.refresh(db, uid, now)
    return f"🔨 Chế tạo thành công **{it.label}**."


def recipe_text(item_id: str) -> str:
    return " + ".join(f"{items.CATALOG[m].emoji}{items.CATALOG[m].name} x{n}" for m, n in items.RECIPES[item_id].items())
