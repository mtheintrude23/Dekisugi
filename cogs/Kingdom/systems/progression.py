from ..utils import now_ts

def empire_level(prestige: int, development: int) -> int:
    score = max(0, int(prestige)) + max(0, int(development)) // 2
    level = 1
    while level < 100 and score >= level * level * 100:
        level += 1
    return level

async def record_progress(database, user_id: int, kind: str, amount: int = 1):
    """Atomically record progression and unlock eligible achievements."""
    now = now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,?) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+excluded.amount", (user_id, kind, max(0, int(amount))))
            cur = await conn.execute("SELECT prestige,citadel_level,development FROM kingdoms WHERE user_id=?", (user_id,))
            kingdom = await cur.fetchone()
            if not kingdom:
                await conn.rollback(); return
            checks = []
            if kingdom['citadel_level'] >= 2: checks.append('citadel_2')
            if kingdom['prestige'] >= 500: checks.append('prestige_500')
            if kingdom['development'] >= 100: checks.append('development_100')
            for achievement in checks:
                await conn.execute("INSERT OR IGNORE INTO achievements(user_id,achievement_id,unlocked_at) VALUES(?,?,?)", (user_id, achievement, now))
            await conn.commit()
