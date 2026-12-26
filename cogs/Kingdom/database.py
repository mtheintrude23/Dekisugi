import aiosqlite, asyncio
from .config import DB_PATH, DATA_DIR
SCHEMA_VERSION = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta(version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS kingdoms(
 user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, emblem TEXT NOT NULL DEFAULT '🦁',
 flag_color TEXT NOT NULL DEFAULT '#b83b3b', terrain TEXT NOT NULL DEFAULT 'plains',
 direction TEXT NOT NULL DEFAULT 'balanced', level INTEGER NOT NULL DEFAULT 1,
 citadel_level INTEGER NOT NULL DEFAULT 1, population INTEGER NOT NULL DEFAULT 100,
 happiness INTEGER NOT NULL DEFAULT 75, stability INTEGER NOT NULL DEFAULT 80,
 prestige INTEGER NOT NULL DEFAULT 0, development INTEGER NOT NULL DEFAULT 0,
 created_at INTEGER NOT NULL, last_tick INTEGER NOT NULL, shield_until INTEGER NOT NULL DEFAULT 0,
 alliance_id INTEGER, tutorial_step INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS resources(user_id INTEGER NOT NULL, kind TEXT NOT NULL, amount INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(user_id,kind), FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS buildings(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, kind TEXT NOT NULL,
 level INTEGER NOT NULL DEFAULT 1, x INTEGER NOT NULL DEFAULT 0, y INTEGER NOT NULL DEFAULT 0,
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, UNIQUE(user_id,kind),
 FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS construction_queue(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,kind TEXT NOT NULL,
 target_level INTEGER NOT NULL, started_at INTEGER NOT NULL, completes_at INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'active',
 FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS army_units(user_id INTEGER NOT NULL,kind TEXT NOT NULL,quantity INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(user_id,kind),FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS unit_upgrades(user_id INTEGER NOT NULL,kind TEXT NOT NULL,level INTEGER NOT NULL DEFAULT 0,updated_at INTEGER NOT NULL,
 PRIMARY KEY(user_id,kind),FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS battles(id INTEGER PRIMARY KEY AUTOINCREMENT,attacker_id INTEGER NOT NULL,defender_id INTEGER,
 kind TEXT NOT NULL,result TEXT NOT NULL,attacker_start TEXT NOT NULL,defender_start TEXT NOT NULL,
 attacker_end TEXT NOT NULL,defender_end TEXT NOT NULL,reward TEXT NOT NULL,started_at INTEGER NOT NULL,ended_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS troop_marches(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,target_id INTEGER NOT NULL,
 units_json TEXT NOT NULL,depart_at INTEGER NOT NULL,arrive_at INTEGER NOT NULL,state TEXT NOT NULL DEFAULT 'marching',result TEXT,
 FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE,
 FOREIGN KEY(target_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS idx_marches_due ON troop_marches(state,arrive_at);
CREATE TABLE IF NOT EXISTS battle_reports(battle_id INTEGER PRIMARY KEY,report_path TEXT,details TEXT NOT NULL,
 FOREIGN KEY(battle_id) REFERENCES battles(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS territories(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,x INTEGER NOT NULL,y INTEGER NOT NULL,
 terrain TEXT NOT NULL,explored INTEGER NOT NULL DEFAULT 0,resource TEXT, UNIQUE(user_id,x,y),
 FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS map_tiles(id INTEGER PRIMARY KEY AUTOINCREMENT,region TEXT NOT NULL,x INTEGER NOT NULL,y INTEGER NOT NULL,
 terrain TEXT NOT NULL,owner_id INTEGER,resource TEXT, UNIQUE(region,x,y));
CREATE TABLE IF NOT EXISTS alliances(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL UNIQUE,emblem TEXT NOT NULL,
 leader_id INTEGER NOT NULL,created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS alliance_members(alliance_id INTEGER NOT NULL,user_id INTEGER NOT NULL,role TEXT NOT NULL DEFAULT 'member',
 joined_at INTEGER NOT NULL,PRIMARY KEY(alliance_id,user_id),UNIQUE(user_id),
 FOREIGN KEY(alliance_id) REFERENCES alliances(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS alliance_invites(id INTEGER PRIMARY KEY AUTOINCREMENT,alliance_id INTEGER NOT NULL,inviter_id INTEGER NOT NULL,
 invitee_id INTEGER NOT NULL,state TEXT NOT NULL DEFAULT 'pending',created_at INTEGER NOT NULL,UNIQUE(alliance_id,invitee_id));
CREATE TABLE IF NOT EXISTS diplomacy_relations(id INTEGER PRIMARY KEY AUTOINCREMENT,source_id INTEGER NOT NULL,target_id INTEGER NOT NULL,
 relation TEXT NOT NULL,expires_at INTEGER NOT NULL DEFAULT 0,updated_at INTEGER NOT NULL,UNIQUE(source_id,target_id));
CREATE TABLE IF NOT EXISTS technologies(user_id INTEGER NOT NULL,kind TEXT NOT NULL,level INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(user_id,kind),FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS research_queue(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,kind TEXT NOT NULL,
 started_at INTEGER NOT NULL,completes_at INTEGER NOT NULL,state TEXT NOT NULL DEFAULT 'active',
 FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS quests(user_id INTEGER NOT NULL,quest_id TEXT NOT NULL,progress INTEGER NOT NULL DEFAULT 0,
 completed INTEGER NOT NULL DEFAULT 0,claimed INTEGER NOT NULL DEFAULT 0,reset_at INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(user_id,quest_id),FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS quest_progress(user_id INTEGER NOT NULL,kind TEXT NOT NULL,amount INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(user_id,kind),FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS achievements(user_id INTEGER NOT NULL,achievement_id TEXT NOT NULL,unlocked_at INTEGER NOT NULL,
 PRIMARY KEY(user_id,achievement_id),FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS inventory(user_id INTEGER NOT NULL,item_id TEXT NOT NULL,quantity INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(user_id,item_id),FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS market_orders(id INTEGER PRIMARY KEY AUTOINCREMENT,seller_id INTEGER NOT NULL,resource TEXT NOT NULL,
 quantity INTEGER NOT NULL,remaining INTEGER NOT NULL,price_each INTEGER NOT NULL,state TEXT NOT NULL DEFAULT 'open',created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS transactions(id INTEGER PRIMARY KEY AUTOINCREMENT,order_id INTEGER,buyer_id INTEGER NOT NULL,
 seller_id INTEGER NOT NULL,resource TEXT NOT NULL,quantity INTEGER NOT NULL,price_each INTEGER NOT NULL,created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS market_stock(resource TEXT PRIMARY KEY, quantity INTEGER NOT NULL, price_each INTEGER NOT NULL, refresh_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,event_key TEXT NOT NULL UNIQUE,name TEXT NOT NULL,
 starts_at INTEGER NOT NULL,ends_at INTEGER NOT NULL,reward TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'active');
CREATE TABLE IF NOT EXISTS event_participation(event_id INTEGER NOT NULL,user_id INTEGER NOT NULL,progress INTEGER NOT NULL DEFAULT 0,
 claimed INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(event_id,user_id),
 FOREIGN KEY(event_id) REFERENCES events(id) ON DELETE CASCADE,
 FOREIGN KEY(user_id) REFERENCES kingdoms(user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS cooldowns(user_id INTEGER NOT NULL,key TEXT NOT NULL,expires_at INTEGER NOT NULL,PRIMARY KEY(user_id,key));
CREATE TABLE IF NOT EXISTS activity_logs(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,action TEXT NOT NULL,
 details TEXT NOT NULL,created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_construction_due ON construction_queue(state,completes_at);
CREATE INDEX IF NOT EXISTS idx_research_due ON research_queue(state,completes_at);
CREATE INDEX IF NOT EXISTS idx_market_open ON market_orders(state,created_at);
CREATE INDEX IF NOT EXISTS idx_battles_attacker ON battles(attacker_id,ended_at);
CREATE INDEX IF NOT EXISTS idx_transactions_buyer ON transactions(buyer_id,created_at);
CREATE INDEX IF NOT EXISTS idx_transactions_seller ON transactions(seller_id,created_at);
CREATE INDEX IF NOT EXISTS idx_diplomacy_pair ON diplomacy_relations(source_id,target_id);
DELETE FROM events WHERE id NOT IN (SELECT MIN(id) FROM events GROUP BY event_key);
CREATE UNIQUE INDEX IF NOT EXISTS idx_events_event_key ON events(event_key);
"""
class _ConnectionContext:
    def __init__(self):
        self._conn = None
    async def __aenter__(self):
        conn = await aiosqlite.connect(DB_PATH, timeout=5)
        try:
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA foreign_keys=ON")
            await conn.execute("PRAGMA busy_timeout=5000")
        except BaseException:
            await conn.close()
            raise
        self._conn = conn
        return conn
    async def __aexit__(self, exc_type, exc, tb):
        conn, self._conn = self._conn, None
        if conn is not None:
            if exc_type is not None:
                try: await conn.rollback()
                except Exception: pass
            await conn.close()
        return False
class Database:
    def __init__(self): self.lock = asyncio.Lock()
    async def initialize(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("PRAGMA busy_timeout=5000")
            await db.execute("PRAGMA journal_mode=WAL")
            await db.executescript(SCHEMA)
            cur = await db.execute("SELECT COUNT(*) FROM schema_meta")
            count = (await cur.fetchone())[0]
            if not count:
                await db.execute("INSERT INTO schema_meta(version) VALUES(?)", (SCHEMA_VERSION,))
            else:
                await db.execute("UPDATE schema_meta SET version=?", (SCHEMA_VERSION,))
            await db.commit()
    async def connect(self):
        """Trả về async context manager; dùng: `async with await db.connect() as conn`.

        aiosqlite >= 0.20 khởi động thread ngay khi `await`; nếu vừa `await` vừa
        `async with` trên cùng một Connection sẽ báo "threads can only be started
        once". Wrapper này mở kết nối đúng một lần trong `__aenter__`.
        """
        return _ConnectionContext()
    async def backup(self, destination=None):
        from datetime import datetime
        dest = destination or DATA_DIR / f"kingdom-backup-{datetime.now():%Y%m%d-%H%M%S}.db"
        async with self.lock:
            async with aiosqlite.connect(DB_PATH) as src, aiosqlite.connect(dest) as dst:
                await src.backup(dst)
        return str(dest)
db = Database()
