"""V2 — Chợ Người Chơi (Chợ Dân): rao bán - mua - hủy - lịch sử, phí sàn 5%.

An toàn tiền tệ: mọi khoản đi qua `economy` (sổ cái idempotent của Wallet):
  Người mua: charge() -> giao hàng trong transaction -> mark done (lỗi = tự hoàn).
  Người bán: queue_reward() trong cùng transaction -> settle() sau commit (bot chết = recover() trả đủ).
Vật phẩm rao bị "escrow": rời túi người bán ngay khi đăng, hủy thì trả về.
"""
from __future__ import annotations

from . import config, economy, items, quests
from .database import GameError, connect, guard, many, now as _now, one, tx
from .inventory import get_equipment, get_inventory, grant_item, take_item
from .players import load_profile


def unit_total(unit_price: int, qty: int) -> int:
    return unit_price * qty


def payout_of(unit_price: int, qty: int) -> int:
    return int(unit_price * qty * (1 - config.MARKET_FEE))


async def listing_count(db, uid: int) -> int:
    r = await one(db, "SELECT COUNT(*) c FROM game_market WHERE seller=?", (uid,))
    return r["c"]


async def browse(limit: int = 10, offset: int = 0, item_id: str | None = None) -> tuple[list[dict], int]:
    async with connect() as db:
        if item_id:
            total = (await one(db, "SELECT COUNT(*) c FROM game_market WHERE item_id=?", (item_id,)))["c"]
            rows = await many(db, "SELECT * FROM game_market WHERE item_id=? ORDER BY unit_price ASC, id ASC LIMIT ? OFFSET ?",
                              (item_id, limit, offset))
        else:
            total = (await one(db, "SELECT COUNT(*) c FROM game_market"))["c"]
            rows = await many(db, "SELECT * FROM game_market ORDER BY listed_ts DESC, id DESC LIMIT ? OFFSET ?",
                              (limit, offset))
    return [dict(r) for r in rows], total


async def my_listings(uid: int) -> list[dict]:
    async with connect() as db:
        rows = await many(db, "SELECT * FROM game_market WHERE seller=? ORDER BY id DESC", (uid,))
    return [dict(r) for r in rows]


async def history(uid: int, limit: int = 10) -> list[dict]:
    async with connect() as db:
        rows = await many(db, "SELECT * FROM game_market_history WHERE seller=? OR buyer=? ORDER BY id DESC LIMIT ?",
                          (uid, uid, limit))
    return [dict(r) for r in rows]


async def list_item(uid: int, item_id: str, qty: int, unit_price: int) -> str:
    """Đăng bán: escrow vật phẩm khỏi túi, tạo lượt rao."""
    it = items.CATALOG.get(item_id)
    if not it:
        raise GameError("Vật phẩm không tồn tại.")
    now = _now()
    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 or qty > it.stack:
        raise GameError(f"Số lượng phải từ 1 đến {it.stack}.")
    if isinstance(unit_price, bool) or not isinstance(unit_price, int):
        raise GameError("Giá không hợp lệ.")
    if not (config.MARKET_MIN_PRICE <= unit_price <= config.MARKET_MAX_PRICE):
        raise GameError(f"Giá mỗi món phải từ {config.MARKET_MIN_PRICE:,} đến {config.MARKET_MAX_PRICE:,} {config.MONEY}.")
    async with guard(uid):
        async with tx() as db:
            prof = await load_profile(db, uid, now)
            if not prof:
                raise GameError("Bạn chưa có nhân vật.")
            n = await listing_count(db, uid)
            if n >= config.MARKET_MAX_LISTINGS:
                raise GameError(f"Bạn đã rao tối đa {config.MARKET_MAX_LISTINGS} lượt. Hãy chờ bán hết hoặc hủy bớt.")
            r = await one(db, "SELECT qty FROM game_inventory WHERE user_id=? AND item_id=?", (uid, item_id))
            if not r or r["qty"] < qty:
                raise GameError("Bạn không có đủ vật phẩm này trong túi.")
            eq = await one(db, "SELECT 1 FROM game_equipment WHERE user_id=? AND item_id=?", (uid, item_id))
            if eq:
                raise GameError("Vật phẩm đang trang bị — hãy tháo ra trước khi rao bán.")
            name = (await one(db, "SELECT name FROM game_players WHERE user_id=?", (uid,)))["name"]
            await take_item(db, uid, item_id, qty)                       # escrow
            await db.execute(
                "INSERT INTO game_market(seller,seller_name,item_id,qty,unit_price,listed_ts) VALUES (?,?,?,?,?,?)",
                (uid, name[:64], item_id, qty, unit_price, now))
    return (f"🛒 Đã rao **{it.label}** x{qty} với giá **{unit_price:,}** {config.MONEY}/món. "
            f"Bán hết nhận **{payout_of(unit_price, qty):,}** (sau phí sàn {config.MARKET_FEE:.0%}).")


async def cancel(uid: int, listing_id: int) -> str:
    now = _now()
    async with guard(uid):
        async with tx() as db:
            row = await one(db, "SELECT * FROM game_market WHERE id=?", (listing_id,))
            if not row:
                raise GameError("Lượt rao không tồn tại (có thể đã bán).")
            if row["seller"] != uid:
                raise GameError("Đây không phải lượt rao của bạn.")
            cur = await db.execute("DELETE FROM game_market WHERE id=? AND seller=?", (listing_id, uid))
            if cur.rowcount != 1:
                raise GameError("Không thể hủy lượt rao này.")
            await grant_item(db, uid, row["item_id"], row["qty"])        # trả escrow
            it = items.CATALOG.get(row["item_id"])
            await db.execute(
                "INSERT INTO game_market_history(seller,buyer,item_id,qty,unit_price,status,ts) VALUES (?,?,?,?,?,'cancel',?)",
                (uid, 0, row["item_id"], row["qty"], row["unit_price"], now))
    return f"↩️ Đã hủy rao **{it.label if it else row['item_id']}** x{row['qty']} — vật phẩm đã trả lại túi đồ."


async def buy(buyer: int, listing_id: int) -> str:
    """Mua lượt rao: trừ tiền người mua -> giao hàng + trả người bán 95% trong 1 transaction."""
    now = _now()
    settle_ids: list = []
    async with guard(buyer):
        row: dict | None = None
        async with connect() as db:
            row = await one(db, "SELECT * FROM game_market WHERE id=?", (listing_id,))
        if not row:
            raise GameError("Lượt rao không tồn tại hoặc vừa được mua.")
        if row["seller"] == buyer:
            raise GameError("Bạn không thể mua lượt rao của chính mình (dùng **Hủy rao**).")
        it = items.CATALOG.get(row["item_id"])
        if not it:
            raise GameError("Vật phẩm trong lượt rao không còn tồn tại trong danh mục.")
        total = unit_total(row["unit_price"], row["qty"])
        payout = payout_of(row["unit_price"], row["qty"])
        fee = total - payout
        tx_id = await economy.charge(buyer, total, f"Mua {it.name} x{row['qty']} chợ dân #{listing_id}", "market", str(listing_id))
        try:
            async with tx() as db:
                cur = await one(db, "SELECT * FROM game_market WHERE id=?", (listing_id,))
                if not cur or cur["seller"] != row["seller"] or cur["item_id"] != row["item_id"]:
                    raise GameError("Lượt rao vừa thay đổi, giao dịch đã hủy.")
                if cur["seller"] == buyer:
                    raise GameError("Không thể mua lượt rao của chính mình.")
                d = await db.execute("DELETE FROM game_market WHERE id=?", (listing_id,))
                if d.rowcount != 1:
                    raise GameError("Lượt rao vừa được người khác mua.")
                added = await grant_item(db, buyer, row["item_id"], row["qty"])
                if added != row["qty"]:
                    raise GameError("Túi đồ của bạn không đủ chỗ trống cho vật phẩm này.")
                await db.execute(economy.mark_done_sql(), (now, tx_id))
                tid = await economy.queue_reward(db, row["seller"], payout, f"Bán {it.name} x{row['qty']} chợ dân",
                                                 "market_sell", it.id)
                settle_ids.append(tid)
                await db.execute(
                    "INSERT INTO game_market_history(seller,buyer,item_id,qty,unit_price,fee,status,ts) VALUES (?,?,?,?,?,?, 'sold', ?)",
                    (row["seller"], buyer, row["item_id"], row["qty"], row["unit_price"], fee, now))
                await quests.refresh(db, buyer, now)
        except Exception as e:
            refunded = await economy.refund(tx_id)
            msg = str(e) if isinstance(e, GameError) else "Có lỗi khi giao hàng."
            raise GameError(f"{msg} " + ("Tiền đã được hoàn lại đầy đủ." if refunded else "Vui lòng liên hệ admin."))
    await economy.settle(settle_ids)
    return (f"✅ Đã mua **{it.label}** x{row['qty']} với giá **{total:,}** {config.MONEY}.\n"
            f"Người bán nhận **{payout:,}** (phí sàn {fee:,}).")
