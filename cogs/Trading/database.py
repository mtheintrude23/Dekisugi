"""Lưu trữ giao dịch. Dùng chung bank.db; tiền tính bằng số nguyên ZenCash (không float).
Số lượng cổ phiếu: int. Số lượng crypto: số nguyên theo đơn vị 1e-8 (satoshi-like)."""
import sqlite3
import secrets
import time
from contextlib import closing
from decimal import Decimal, ROUND_FLOOR

from . import config

CRYPTO_UNIT = 10 ** 8


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.BANK_DB, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _cols(c, table: str) -> set:
    return {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}


def _table_exists(c, table: str) -> bool:
    return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _migrate_legacy(c) -> None:
    """Bản Trading cũ dùng trading_wallets(balance_zc) / trading_holdings. Đổi tên (KHÔNG xóa) bảng cũ rồi chép số dư + danh mục sang schema mới, chỉ chạy một lần."""
    if _table_exists(c, "trading_wallets") and "balance" not in _cols(c, "trading_wallets") and "balance_zc" in _cols(c, "trading_wallets"):
        c.execute("ALTER TABLE trading_wallets RENAME TO trading_wallets_legacy")


def _copy_legacy(c) -> None:
    done = c.execute("SELECT value FROM trading_settings WHERE key='migrated_legacy_v1'").fetchone()
    if done or not _table_exists(c, "trading_wallets_legacy"):
        return
    c.execute("BEGIN IMMEDIATE")
    try:
        c.execute("INSERT OR IGNORE INTO trading_wallets(user_id,balance,realized_pnl,created_at) "
                  "SELECT user_id, balance_zc, 0, updated_at FROM trading_wallets_legacy")
        if _table_exists(c, "trading_holdings"):
            for h in c.execute("SELECT user_id,symbol,quantity_units,scale,avg_cost_zc FROM trading_holdings WHERE quantity_units>0").fetchall():
                qty, scale = int(h["quantity_units"]), max(1, int(h["scale"]))
                cost = (int(h["avg_cost_zc"]) * qty + scale - 1) // scale
                c.execute("INSERT OR IGNORE INTO holdings(user_id,symbol,kind,qty,cost) VALUES(?,?,?,?,?)",
                          (h["user_id"], h["symbol"], "crypto" if scale > 1 else "stock", qty, cost))
        c.execute("INSERT OR REPLACE INTO trading_settings VALUES('migrated_legacy_v1','1')")
        c.commit()
    except Exception:
        c.rollback(); raise


def init_db() -> None:
    with closing(connect()) as c:
        _migrate_legacy(c)
        c.executescript("""
        CREATE TABLE IF NOT EXISTS trading_wallets(
            user_id TEXT PRIMARY KEY, balance INTEGER NOT NULL DEFAULT 0 CHECK(balance>=0),
            realized_pnl INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS holdings(
            user_id TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT NOT NULL,
            qty INTEGER NOT NULL CHECK(qty>=0), cost INTEGER NOT NULL CHECK(cost>=0),
            PRIMARY KEY(user_id, symbol));
        CREATE TABLE IF NOT EXISTS trade_history(
            ref TEXT PRIMARY KEY, user_id TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT NOT NULL,
            side TEXT NOT NULL, qty INTEGER NOT NULL, price_vnd TEXT NOT NULL,
            gross INTEGER NOT NULL, fee INTEGER NOT NULL, pnl INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL, created_at INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS idx_th_user ON trade_history(user_id, created_at DESC);
        CREATE TABLE IF NOT EXISTS deposit_withdraw_history(
            ref TEXT PRIMARY KEY, user_id TEXT NOT NULL, direction TEXT NOT NULL,
            amount INTEGER NOT NULL, created_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS admin_audit_logs(
            id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id TEXT NOT NULL, action TEXT NOT NULL,
            target TEXT, amount INTEGER, reason TEXT NOT NULL, created_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS trading_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        _copy_legacy(c)


def new_ref(prefix: str) -> str:
    return prefix + time.strftime("%y%m%d%H%M%S") + secrets.token_hex(3).upper()


def _wallet(c, uid: str):
    c.execute("INSERT OR IGNORE INTO trading_wallets(user_id,balance,created_at) VALUES(?,0,?)", (uid, int(time.time())))
    return c.execute("SELECT * FROM trading_wallets WHERE user_id=?", (uid,)).fetchone()


def get_wallet(uid) -> dict:
    with closing(connect()) as c:
        return dict(_wallet(c, str(uid)))


def deposit(ref: str, uid, amount: int) -> dict:
    """Bank -> ví giao dịch trong MỘT transaction. Ghi bank_transactions đúng schema của bank.py."""
    uid = str(uid); now = int(time.time())
    with closing(connect()) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            if amount < config.DEPOSIT_MIN:
                c.rollback(); return {"ok": False, "reason": "min"}
            acc = c.execute("SELECT balance FROM bank_accounts WHERE user_id=?", (uid,)).fetchone()
            if not acc:
                c.rollback(); return {"ok": False, "reason": "no_account"}
            if int(acc["balance"]) < amount:
                c.rollback(); return {"ok": False, "reason": "insufficient", "balance": int(acc["balance"])}
            try:
                c.execute("INSERT INTO deposit_withdraw_history VALUES(?,?,?,?,?)", (ref, uid, "DEPOSIT", amount, now))
            except sqlite3.IntegrityError:
                c.rollback(); return {"ok": False, "reason": "duplicate"}
            _wallet(c, uid)
            nb = int(acc["balance"]) - amount
            c.execute("UPDATE bank_accounts SET balance=? WHERE user_id=?", (nb, uid))
            c.execute("UPDATE trading_wallets SET balance=balance+? WHERE user_id=?", (amount, uid))
            c.execute("INSERT INTO bank_transactions(user_id,action,amount,balance_after,created_at,note) VALUES(?,?,?,?,?,?)",
                      (uid, "TRADING_DEPOSIT", amount, nb, now, f"Mã GD {ref} · nạp ví chứng khoán"))
            c.commit()
            return {"ok": True, "bank_balance": nb, "wallet_balance": get_wallet(uid)["balance"]}
        except Exception:
            c.rollback(); raise


def withdraw(ref: str, uid, amount: int) -> dict:
    uid = str(uid); now = int(time.time())
    with closing(connect()) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            acc = c.execute("SELECT balance FROM bank_accounts WHERE user_id=?", (uid,)).fetchone()
            if not acc or amount <= 0:
                c.rollback(); return {"ok": False, "reason": "no_account" if not acc else "invalid"}
            w = _wallet(c, uid)
            if int(w["balance"]) < amount:
                c.rollback(); return {"ok": False, "reason": "insufficient", "balance": int(w["balance"])}
            try:
                c.execute("INSERT INTO deposit_withdraw_history VALUES(?,?,?,?,?)", (ref, uid, "WITHDRAW", amount, now))
            except sqlite3.IntegrityError:
                c.rollback(); return {"ok": False, "reason": "duplicate"}
            nb = int(acc["balance"]) + amount
            c.execute("UPDATE trading_wallets SET balance=balance-? WHERE user_id=?", (amount, uid))
            c.execute("UPDATE bank_accounts SET balance=? WHERE user_id=?", (nb, uid))
            c.execute("INSERT INTO bank_transactions(user_id,action,amount,balance_after,created_at,note) VALUES(?,?,?,?,?,?)",
                      (uid, "TRADING_WITHDRAW", amount, nb, now, f"Mã GD {ref} · rút ví chứng khoán"))
            c.commit()
            return {"ok": True, "bank_balance": nb, "wallet_balance": int(w["balance"]) - amount}
        except Exception:
            c.rollback(); raise


def fee_for(gross: int, pct: Decimal) -> int:
    return int((Decimal(gross) * pct / 100).to_integral_value(rounding=ROUND_FLOOR))


def trade(ref: str, uid, symbol: str, kind: str, side: str, qty: int, price_vnd: Decimal, fee_pct: Decimal) -> dict:
    """Mua/bán nguyên tử. qty: cổ phiếu = số cổ; crypto = đơn vị 1e-8. gross tính theo ZenCash (làm tròn xuống)."""
    uid = str(uid); now = int(time.time())
    unit = 1 if kind == "stock" else CRYPTO_UNIT
    gross = int((Decimal(qty) * price_vnd / unit / config.ZEN_TO_VND).to_integral_value(rounding=ROUND_FLOOR))
    fee = fee_for(gross, fee_pct)
    if qty <= 0 or gross <= 0:
        return {"ok": False, "reason": "invalid"}
    with closing(connect()) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            w = _wallet(c, uid)
            h = c.execute("SELECT * FROM holdings WHERE user_id=? AND symbol=?", (uid, symbol)).fetchone()
            hq, hc = (int(h["qty"]), int(h["cost"])) if h else (0, 0)
            pnl = 0
            if side == "BUY":
                total = gross + fee
                if int(w["balance"]) < total:
                    c.rollback(); return {"ok": False, "reason": "insufficient", "need": total, "balance": int(w["balance"])}
                c.execute("UPDATE trading_wallets SET balance=balance-? WHERE user_id=?", (total, uid))
                c.execute("INSERT INTO holdings VALUES(?,?,?,?,?) ON CONFLICT(user_id,symbol) DO UPDATE SET qty=qty+?, cost=cost+?",
                          (uid, symbol, kind, qty, total, qty, total))
            else:
                if qty > hq:
                    c.rollback(); return {"ok": False, "reason": "oversell", "have": hq}
                cost_part = hc * qty // hq
                pnl = gross - fee - cost_part
                c.execute("UPDATE trading_wallets SET balance=balance+?, realized_pnl=realized_pnl+? WHERE user_id=?",
                          (gross - fee, pnl, uid))
                c.execute("UPDATE holdings SET qty=qty-?, cost=cost-? WHERE user_id=? AND symbol=?", (qty, cost_part, uid, symbol))
                c.execute("DELETE FROM holdings WHERE user_id=? AND symbol=? AND qty=0", (uid, symbol))
            try:
                c.execute("INSERT INTO trade_history VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                          (ref, uid, symbol, kind, side, qty, str(price_vnd), gross, fee, pnl, "FILLED", now))
            except sqlite3.IntegrityError:
                c.rollback(); return {"ok": False, "reason": "duplicate"}
            c.commit()
            return {"ok": True, "gross": gross, "fee": fee, "pnl": pnl, "wallet": get_wallet(uid)["balance"]}
        except Exception:
            c.rollback(); raise


def holdings(uid) -> list[dict]:
    with closing(connect()) as c:
        return [dict(r) for r in c.execute("SELECT * FROM holdings WHERE user_id=? ORDER BY symbol", (str(uid),))]


def history(uid, kind=None, side=None, limit=10, offset=0) -> list[dict]:
    q, a = "SELECT * FROM trade_history WHERE user_id=?", [str(uid)]
    if kind: q += " AND kind=?"; a.append(kind)
    if side: q += " AND side=?"; a.append(side)
    q += " ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?"; a += [limit, offset]
    with closing(connect()) as c:
        return [dict(r) for r in c.execute(q, a)]


def audit(admin_id, action: str, target: str, amount: int | None, reason: str) -> None:
    with closing(connect()) as c:
        c.execute("INSERT INTO admin_audit_logs(admin_id,action,target,amount,reason,created_at) VALUES(?,?,?,?,?,?)",
                  (str(admin_id), action, target, amount, reason, int(time.time())))


def admin_grant(admin_id, uid, amount: int, reason: str) -> dict:
    """Cấp tiền mô phỏng vào ví giao dịch (không đụng ngân hàng), bắt buộc có lý do + audit."""
    if not reason.strip() or amount == 0:
        return {"ok": False, "reason": "need_reason"}
    uid = str(uid)
    with closing(connect()) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            w = _wallet(c, uid)
            if int(w["balance"]) + amount < 0:
                c.rollback(); return {"ok": False, "reason": "insufficient"}
            c.execute("UPDATE trading_wallets SET balance=balance+? WHERE user_id=?", (amount, uid))
            c.execute("INSERT INTO admin_audit_logs(admin_id,action,target,amount,reason,created_at) VALUES(?,?,?,?,?,?)",
                      (str(admin_id), "GRANT", uid, amount, reason.strip(), int(time.time())))
            c.commit()
            return {"ok": True, "balance": int(w["balance"]) + amount}
        except Exception:
            c.rollback(); raise


# ---------- truy vấn bổ sung ----------
def get_bank_account(uid) -> dict | None:
    with closing(connect()) as c:
        r = c.execute("SELECT user_id, account_number, balance FROM bank_accounts WHERE user_id=?", (str(uid),)).fetchone()
        return dict(r) if r else None


def realized_since(uid, since: int) -> int:
    with closing(connect()) as c:
        return int(c.execute("SELECT COALESCE(SUM(pnl),0) FROM trade_history WHERE user_id=? AND side='SELL' AND created_at>=?",
                             (str(uid), since)).fetchone()[0])


def history_filtered(uid, flt: str = "all", limit: int = 6, offset: int = 0) -> list[dict]:
    """flt: all|stock|crypto|BUY|SELL|dep|wd|today|7d. Trả list dict có 'type' = trade|dw."""
    uid = str(uid); now = int(time.time()); out = []
    with closing(connect()) as c:
        if flt in ("dep", "wd"):
            rows = c.execute("SELECT * FROM deposit_withdraw_history WHERE user_id=? AND direction=? ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
                             (uid, "DEPOSIT" if flt == "dep" else "WITHDRAW", limit, offset)).fetchall()
            return [{**dict(r), "type": "dw"} for r in rows]
        q, a = "SELECT * FROM trade_history WHERE user_id=?", [uid]
        if flt in ("stock", "crypto"): q += " AND kind=?"; a.append(flt)
        elif flt in ("BUY", "SELL"): q += " AND side=?"; a.append(flt)
        elif flt == "today": q += " AND created_at>=?"; a.append(now - now % 86400)
        elif flt == "7d": q += " AND created_at>=?"; a.append(now - 7 * 86400)
        q += " ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?"; a += [limit, offset]
        return [{**dict(r), "type": "trade"} for r in c.execute(q, a)]


def find_ref(uid, ref: str) -> dict | None:
    ref = ref.strip().upper()
    with closing(connect()) as c:
        r = c.execute("SELECT * FROM trade_history WHERE user_id=? AND ref=?", (str(uid), ref)).fetchone()
        if r: return {**dict(r), "type": "trade"}
        r = c.execute("SELECT * FROM deposit_withdraw_history WHERE user_id=? AND ref=?", (str(uid), ref)).fetchone()
        return {**dict(r), "type": "dw"} if r else None


def set_setting(key: str, value: str) -> None:
    with closing(connect()) as c:
        c.execute("INSERT INTO trading_settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def get_setting(key: str, default: str | None = None) -> str | None:
    with closing(connect()) as c:
        r = c.execute("SELECT value FROM trading_settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default


def audit_list(limit: int = 10) -> list[dict]:
    with closing(connect()) as c:
        return [dict(r) for r in c.execute("SELECT * FROM admin_audit_logs ORDER BY id DESC LIMIT ?", (limit,))]


def recent_all(uid, limit: int = 8) -> list[dict]:
    """Giao dịch + nạp/rút gần nhất, gộp một danh sách (giao diện lịch sử đơn giản)."""
    with closing(connect()) as c:
        rows = c.execute("""SELECT ref, action, symbol, amount, created_at FROM (
              SELECT ref, side AS action, symbol, gross AS amount, created_at FROM trade_history WHERE user_id=?1
              UNION ALL SELECT ref, direction AS action, 'ZENCASH' AS symbol, amount, created_at FROM deposit_withdraw_history WHERE user_id=?1)
              ORDER BY created_at DESC LIMIT ?2""", (str(uid), limit)).fetchall()
        return [dict(r) for r in rows]
