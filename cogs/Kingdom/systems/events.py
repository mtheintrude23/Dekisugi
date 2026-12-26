import json
from datetime import datetime, timezone
from ..utils import now_ts

SEASONAL_EVENTS = (
    (1, "Lễ hội mùa xuân", {"gold": 250, "food": 250}),
    (2, "Tuần lễ khai khoáng", {"stone": 200, "iron": 50}),
    (3, "Hội chợ thương nhân", {"gold": 350, "gems": 2}),
    (4, "Mùa gieo hạt", {"food": 400, "wood": 100}),
    (5, "Ngày hội xây dựng", {"wood": 250, "stone": 250}),
    (6, "Giải đấu chiến binh", {"gold": 400, "food": 200}),
    (7, "Lễ hội ánh sáng", {"gold": 300, "gems": 3}),
    (8, "Tuần lễ thám hiểm", {"gold": 250, "wood": 150}),
    (9, "Mùa thu hoạch", {"food": 500, "gold": 200}),
    (10, "Hội chợ mùa thu", {"gold": 300, "stone": 150}),
    (11, "Tuần lễ rèn thép", {"iron": 100, "gold": 250}),
    (12, "Đại lễ mùa đông", {"food": 300, "gems": 3}),
)

async def ensure_seasonal_event(database):
    """Create this month's event once. Three harvests qualify a player for the reward."""
    now = now_ts(); current = datetime.now(timezone.utc)
    month, name, reward = SEASONAL_EVENTS[current.month - 1]
    key = f"season-{current.year}-{month:02d}"
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("INSERT OR IGNORE INTO events(event_key,name,starts_at,ends_at,reward,state) VALUES(?,?,?,?,?,'active')", (key, name, now, now + 7 * 86400, json.dumps(reward)))
            await conn.commit()

async def active_events(database):
    now = now_ts()
    async with await database.connect() as conn:
        cur = await conn.execute("SELECT * FROM events WHERE state='active' AND starts_at<=? AND ends_at>? ORDER BY starts_at", (now, now))
        return await cur.fetchall()

async def record_harvest_participation(conn, user_id, now):
    cur = await conn.execute("SELECT id FROM events WHERE state='active' AND starts_at<=? AND ends_at>?", (now, now))
    events = await cur.fetchall()
    for event in events:
        await conn.execute("INSERT INTO event_participation(event_id,user_id,progress,claimed) VALUES(?,?,1,0) ON CONFLICT(event_id,user_id) DO UPDATE SET progress=progress+1", (event['id'], user_id))

async def claim_event_reward(database, user_id, event_id):
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            now = now_ts()
            cur = await conn.execute("SELECT * FROM events WHERE id=? AND state='active' AND starts_at<=? AND ends_at>?", (event_id, now, now)); event = await cur.fetchone()
            if not event:
                await conn.rollback(); return False, "Sự kiện không tồn tại hoặc đã kết thúc."
            cur = await conn.execute("SELECT progress,claimed FROM event_participation WHERE event_id=? AND user_id=?", (event_id,user_id)); part = await cur.fetchone()
            if not part or part['progress'] < 3:
                await conn.rollback(); return False, "Cần thu hoạch ít nhất 3 lần trong thời gian sự kiện để nhận thưởng."
            if part['claimed']:
                await conn.rollback(); return False, "Bạn đã nhận phần thưởng sự kiện này rồi."
            reward = json.loads(event['reward'])
            for resource, amount in reward.items():
                await conn.execute("UPDATE resources SET amount=amount+? WHERE user_id=? AND kind=?", (int(amount),user_id,resource))
            await conn.execute("UPDATE event_participation SET claimed=1 WHERE event_id=? AND user_id=?", (event_id,user_id))
            await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (user_id,'event_reward',f"event={event_id}; reward={reward}",now))
            await conn.commit()
    return True, "Đã nhận thưởng sự kiện: " + ", ".join(f"{k} +{v}" for k,v in reward.items())
