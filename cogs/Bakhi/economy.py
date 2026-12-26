"""Cầu nối an toàn giữa game và Wallet (không viết lại Wallet, không tạo ví thứ hai).

Mọi khoản tiền đi qua bảng `game_transactions` làm sổ cái idempotent. Mỗi giao dịch có thẻ `[bk#ID]`
nằm trong lý do gửi cho Wallet, nên nếu bot chết giữa chừng, `recover()` sẽ dò lịch sử Wallet để
hoàn tiền hoặc trả thưởng đúng một lần.

  Trừ tiền : pending -> paid -> done            (lỗi bước sau: paid -> refunding -> refunded)
  Trả thưởng: pending -> paying -> done          (queue trong cùng transaction với việc đánh dấu đã nhận)
"""
from __future__ import annotations

import logging
import re

from wallet import Wallet

from . import config
from .database import GameError, connect, now, one, many

log = logging.getLogger("bakhi.economy")
TAG_RE = re.compile(r"\s*\[bk#\d+(?:-r)?\]")


def clean_reason(reason: str) -> str:
    return TAG_RE.sub("", reason or "").strip()


def _valid(amount) -> int:
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise GameError("Số tiền không hợp lệ.")
    if amount <= 0 or amount > config.MAX_MONEY_OP:
        raise GameError("Số tiền không hợp lệ.")
    return amount


async def balance(uid: int) -> int:
    return await Wallet.balance(uid)


# ---------------------------------------------------------------- trừ tiền (mua hàng...)
async def charge(uid: int, amount: int, reason: str, kind: str = "purchase", ref: str | None = None) -> int:
    """Trừ tiền bằng Wallet.take(). Trả về tx_id khi thành công; ném GameError nếu không đủ tiền."""
    amount = _valid(amount)
    t = now()
    async with connect() as db:
        cur = await db.execute(
            "INSERT INTO game_transactions(user_id,direction,amount,reason,kind,ref,status,created_ts,updated_ts) "
            "VALUES (?,?,?,?,?,?,?,?,?)", (uid, "out", amount, reason, kind, ref, "pending", t, t))
        tx_id = cur.lastrowid
    try:
        ok = await Wallet.take(uid, amount, f"{reason} [bk#{tx_id}]")
    except Exception:
        log.exception("Wallet.take lỗi")
        await _set_status(tx_id, "failed")
        raise GameError("Không thể trừ tiền lúc này, bạn chưa bị trừ tiền.")
    if not ok:
        await _set_status(tx_id, "failed")
        raise GameError(f"Bạn không đủ tiền (cần {amount:,} {config.MONEY}).")
    await _set_status(tx_id, "paid")
    return tx_id


async def _set_status(tx_id: int, status: str, expect: str | None = None) -> bool:
    async with connect() as db:
        sql, args = "UPDATE game_transactions SET status=?, updated_ts=? WHERE id=?", [status, now(), tx_id]
        if expect:
            sql += " AND status=?"
            args.append(expect)
        cur = await db.execute(sql, args)
        return cur.rowcount == 1


def mark_done_sql() -> str:
    """SQL dùng trong transaction cấp vật phẩm để đóng giao dịch trừ tiền."""
    return "UPDATE game_transactions SET status='done', updated_ts=? WHERE id=? AND status='paid'"


async def refund(tx_id: int, why: str = "Hoàn tiền giao dịch lỗi") -> bool:
    """Hoàn đúng một lần cho giao dịch đã trừ tiền nhưng chưa hoàn tất."""
    async with connect() as db:
        row = await one(db, "SELECT user_id, amount, reason FROM game_transactions WHERE id=?", (tx_id,))
    if not row or not await _set_status(tx_id, "refunding", expect="paid"):
        return False
    await Wallet.give(row["user_id"], row["amount"], f"{why}: {clean_reason(row['reason'])} [bk#{tx_id}-r]")
    await _set_status(tx_id, "refunded")
    return True


# ---------------------------------------------------------------- trả thưởng
async def queue_reward(db, uid: int, amount: int, reason: str, kind: str = "reward", ref: str | None = None) -> int | None:
    """Ghi khoản thưởng 'pending' TRONG CÙNG transaction với việc đánh dấu đã nhận. Sau commit phải gọi settle()."""
    if amount <= 0:
        return None
    amount = _valid(int(amount))
    t = now()
    cur = await db.execute(
        "INSERT INTO game_transactions(user_id,direction,amount,reason,kind,ref,status,created_ts,updated_ts) "
        "VALUES (?,?,?,?,?,?,?,?,?)", (uid, "in", amount, reason, kind, ref, "pending", t, t))
    return cur.lastrowid


async def settle(tx_ids) -> int:
    """Trả tiền cho các khoản thưởng đã queue (idempotent: mỗi khoản chỉ được trả một lần). Trả về tổng tiền."""
    total = 0
    for tx_id in [i for i in (tx_ids if isinstance(tx_ids, (list, tuple, set)) else [tx_ids]) if i]:
        if not await _set_status(tx_id, "paying", expect="pending"):
            continue
        async with connect() as db:
            row = await one(db, "SELECT user_id, amount, reason FROM game_transactions WHERE id=?", (tx_id,))
        try:
            await Wallet.give(row["user_id"], row["amount"], f"{row['reason']} [bk#{tx_id}]")
        except Exception:
            log.exception("Wallet.give lỗi, sẽ thử lại khi khởi động")
            continue
        await _set_status(tx_id, "done")
        total += row["amount"]
    return total


# ---------------------------------------------------------------- khôi phục khi bot khởi động
async def _wallet_has_tag(uid: int, tag: str) -> bool:
    for _delta, _bal, reason, _ts in await Wallet.history(uid, 200):
        if tag in reason:
            return True
    return False


async def recover() -> dict:
    """Xử lý giao dịch dang dở do bot tắt đột ngột. Gọi một lần lúc khởi động."""
    stats = {"refunded": 0, "paid": 0, "failed": 0}
    async with connect() as db:
        rows = await many(db, "SELECT * FROM game_transactions WHERE status IN ('pending','paying','paid','refunding')")
    for r in rows:
        tx_id, uid, st, d = r["id"], r["user_id"], r["status"], r["direction"]
        try:
            if d == "in":                                  # thưởng chưa trả
                if not await _wallet_has_tag(uid, f"[bk#{tx_id}]"):
                    await Wallet.give(uid, r["amount"], f"{r['reason']} [bk#{tx_id}]")
                    stats["paid"] += 1
                await _set_status(tx_id, "done")
            elif st == "refunding":                         # đang hoàn tiền dở
                if not await _wallet_has_tag(uid, f"[bk#{tx_id}-r]"):
                    await Wallet.give(uid, r["amount"], f"Hoàn tiền giao dịch lỗi: {clean_reason(r['reason'])} [bk#{tx_id}-r]")
                    stats["refunded"] += 1
                await _set_status(tx_id, "refunded")
            elif st == "paid":                              # đã trừ tiền nhưng chưa giao hàng
                await _set_status(tx_id, "paid")
                if await refund(tx_id, "Hoàn tiền giao dịch dang dở"):
                    stats["refunded"] += 1
            else:                                           # out + pending: chưa rõ Wallet đã trừ chưa
                if await _wallet_has_tag(uid, f"[bk#{tx_id}]"):
                    await _set_status(tx_id, "paid")
                    if await refund(tx_id, "Hoàn tiền giao dịch dang dở"):
                        stats["refunded"] += 1
                else:
                    await _set_status(tx_id, "failed")
                    stats["failed"] += 1
        except Exception:
            log.exception("recover tx %s lỗi", tx_id)
    if any(stats.values()):
        log.warning("Khôi phục giao dịch: %s", stats)
    return stats
