import os, sqlite3, tempfile
from decimal import Decimal
os.environ["BANK_DB"] = tempfile.mktemp(suffix=".db")
from Trading import config, database as d
c = sqlite3.connect(config.BANK_DB)
c.executescript("""CREATE TABLE bank_accounts(user_id TEXT PRIMARY KEY, account_number TEXT, balance INTEGER NOT NULL DEFAULT 0 CHECK(balance>=0), created_at INTEGER);
CREATE TABLE bank_transactions(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id TEXT,action TEXT,amount INTEGER,balance_after INTEGER,created_at INTEGER,note TEXT);
INSERT INTO bank_accounts VALUES('1','111',10000000,0);""")
c.commit(); c.close()
d.init_db()
r = d.new_ref("DP")
assert d.deposit(r, 1, 5_000_000)["ok"]
assert d.deposit(r, 1, 5_000_000)["reason"] == "duplicate"          # bấm lại cùng mã
assert d.deposit(d.new_ref("DP"), 1, 9_000_000)["reason"] == "insufficient"
assert d.deposit(d.new_ref("DP"), 2, 5000)["reason"] == "no_account"
assert d.get_wallet(1)["balance"] == 5_000_000
# mua 100 FPT giá 120000 VND, ZEN=1000VND -> gross 12000
b = d.trade(d.new_ref("T"), 1, "FPT", "stock", "BUY", 100, Decimal(120000), Decimal("0.15"))
assert b["ok"] and b["gross"] == 1_200_000 and b["fee"] == 1800, b
s = d.trade(d.new_ref("T"), 1, "FPT", "stock", "SELL", 50, Decimal(130000), Decimal("0.15"))
assert s["ok"] and s["gross"] == 650_000, s
assert d.trade(d.new_ref("T"), 1, "FPT", "stock", "SELL", 999, Decimal(1), Decimal(0))["reason"] in ("oversell","invalid")
assert d.trade(d.new_ref("T"), 1, "FPT", "stock", "SELL", 51, Decimal(130000), Decimal(0))["reason"] == "oversell"
assert d.trade(d.new_ref("T"), 1, "BTC", "crypto", "BUY", 10**8, Decimal(10**12), Decimal(0))["reason"] == "insufficient"
cb = d.trade(d.new_ref("T"), 1, "ETH", "crypto", "BUY", 5*10**6, Decimal(80_000_000), Decimal("0.1"))  # 0.05 ETH
assert cb["ok"], cb
assert d.withdraw(d.new_ref("WD"), 1, 10**9)["reason"] == "insufficient"
w = d.withdraw(d.new_ref("WD"), 1, 100000); assert w["ok"]
# tổng tài sản bảo toàn: bank + wallet + giá vốn holdings + phí đã trả + pnl
tot = sqlite3.connect(config.BANK_DB).execute("select (select balance from bank_accounts where user_id='1')+(select balance from trading_wallets)").fetchone()[0]
print("bank+wallet", tot, "holdings", d.holdings(1), "hist", len(d.history(1)))
assert d.admin_grant(9, 1, 100, "")["ok"] is False
assert d.admin_grant(9, 1, 100, "thưởng sự kiện")["ok"]
print("ALL DB TESTS PASSED")
