import os, sqlite3, tempfile
os.environ["BANK_DB"] = tempfile.mktemp(suffix=".db")
from Trading import config, database as d
c = sqlite3.connect(config.BANK_DB)
c.executescript("""CREATE TABLE trading_wallets(user_id TEXT PRIMARY KEY, balance_zc INTEGER NOT NULL DEFAULT 0 CHECK(balance_zc>=0), updated_at INTEGER NOT NULL);
CREATE TABLE trading_holdings(user_id TEXT NOT NULL, symbol TEXT NOT NULL, quantity_units INTEGER NOT NULL DEFAULT 0, scale INTEGER NOT NULL DEFAULT 1, avg_cost_zc INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(user_id,symbol));
INSERT INTO trading_wallets VALUES('7',123456,100);
INSERT INTO trading_holdings VALUES('7','SSI',1000,1,3400),('7','BTC',1000000,100000000,180000000);""")
c.commit(); c.close()
d.init_db(); d.init_db()                       # chạy 2 lần phải idempotent
w = d.get_wallet(7); assert w["balance"] == 123456, w
h = {x["symbol"]: x for x in d.holdings(7)}
assert h["SSI"]["qty"] == 1000 and h["SSI"]["cost"] == 3_400_000 and h["SSI"]["kind"] == "stock", h
assert h["BTC"]["qty"] == 1_000_000 and h["BTC"]["cost"] == 1_800_000 and h["BTC"]["kind"] == "crypto", h
c = sqlite3.connect(config.BANK_DB); assert c.execute("select count(*) from trading_wallets_legacy").fetchone()[0] == 1
print("MIGRATION TEST PASSED")
