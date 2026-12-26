import aiosqlite
import os
from config import DATABASE_PATH

class Database:
    def __init__(self):
        self.db = None

    async def connect(self):
        os.makedirs(os.path.dirname(DATABASE_PATH), exist_ok=True)
        self.db = await aiosqlite.connect(DATABASE_PATH)
        self.db.row_factory = aiosqlite.Row
        await self.db.execute("PRAGMA journal_mode=WAL;")
        await self.db.execute("PRAGMA synchronous=NORMAL;")
        await self.init_db()

    async def init_db(self):
        await self.db.executescript("""
            CREATE TABLE IF NOT EXISTS lottery_rounds (
                round_id INTEGER PRIMARY KEY AUTOINCREMENT,
                status TEXT DEFAULT 'open',
                start_time TIMESTAMP,
                end_time TIMESTAMP,
                result_json TEXT,
                published_prize_index INTEGER DEFAULT 0,
                result_message_id INTEGER,
                channel_id INTEGER,
                completed_at TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                round_id INTEGER,
                number TEXT,
                quantity INTEGER,
                total_cost INTEGER,
                purchased_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS winnings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id INTEGER,
                round_id INTEGER,
                prize_key TEXT,
                winning_number TEXT,
                reward INTEGER,
                paid INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS settings (
                guild_id INTEGER PRIMARY KEY,
                result_channel_id INTEGER
            );
        """)
        await self.db.commit()

    async def execute(self, query, params=()):
        cursor = await self.db.execute(query, params)
        await self.db.commit()
        return cursor

    async def fetchone(self, query, params=()):
        async with self.db.execute(query, params) as cursor:
            return await cursor.fetchone()

    async def fetchall(self, query, params=()):
        async with self.db.execute(query, params) as cursor:
            return await cursor.fetchall()

db = Database()