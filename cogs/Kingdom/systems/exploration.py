import random
from ..utils import now_ts

async def explore_frontier(database, user_id: int):
    """Reveal up to two adjacent tiles and award resources from newly discovered sites."""
    now = now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur = await conn.execute("SELECT 1 FROM kingdoms WHERE user_id=?", (user_id,))
            if not await cur.fetchone():
                await conn.rollback(); return False, "Bạn chưa có đế chế."
            cur = await conn.execute("SELECT expires_at FROM cooldowns WHERE user_id=? AND key='explore'", (user_id,)); cooldown = await cur.fetchone()
            if cooldown and cooldown['expires_at'] > now:
                await conn.rollback(); return False, f"Khám phá đang hồi chiêu; thử lại <t:{cooldown['expires_at']}:R>."
            cur = await conn.execute("SELECT x,y FROM territories WHERE user_id=? AND explored=1", (user_id,))
            known = {(r['x'], r['y']) for r in await cur.fetchall()}
            cur = await conn.execute("SELECT x,y,terrain,resource FROM territories WHERE user_id=? AND explored=0", (user_id,))
            hidden = [dict(r) for r in await cur.fetchall()]
            frontier = [t for t in hidden if any((t['x']+dx,t['y']+dy) in known for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)))]
            if not frontier:
                # Grow a deterministic ring, so the personal map can expand indefinitely.
                edge = max((max(abs(x),abs(y)) for x,y in known), default=3) + 1
                for x in range(-edge, edge+1):
                    for y in range(-edge, edge+1):
                        if max(abs(x),abs(y)) != edge: continue
                        terrain = 'forest' if (x*7+y*3)%4==0 else 'mountain' if (x*5-y*2)%7==0 else 'plains'
                        resource = 'wood' if terrain=='forest' else 'stone' if terrain=='mountain' else None
                        await conn.execute("INSERT OR IGNORE INTO territories(user_id,x,y,terrain,explored,resource) VALUES(?,?,?,?,0,?)", (user_id,x,y,terrain,resource))
                cur = await conn.execute("SELECT x,y,terrain,resource FROM territories WHERE user_id=? AND explored=0", (user_id,))
                hidden = [dict(r) for r in await cur.fetchall()]
                frontier = [t for t in hidden if any((t['x']+dx,t['y']+dy) in known for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)))]
            random.shuffle(frontier)
            chosen = frontier[:2]
            if not chosen:
                await conn.rollback(); return False, "Không tìm thấy vùng đất mới để khám phá."
            rewards = {'gold': 0, 'wood': 0, 'stone': 0, 'gems': 0}
            for tile in chosen:
                await conn.execute("UPDATE territories SET explored=1 WHERE user_id=? AND x=? AND y=?", (user_id,tile['x'],tile['y']))
                if tile['resource']=='wood': rewards['wood'] += random.randint(10,35)
                elif tile['resource']=='stone': rewards['stone'] += random.randint(10,35)
                if random.random() < 0.15: rewards['gems'] += 1
                rewards['gold'] += random.randint(10,30)
            for key, amount in rewards.items():
                if amount: await conn.execute("UPDATE resources SET amount=amount+? WHERE user_id=? AND kind=?", (amount,user_id,key))
            await conn.execute("INSERT INTO cooldowns(user_id,key,expires_at) VALUES(?,?,?) ON CONFLICT(user_id,key) DO UPDATE SET expires_at=excluded.expires_at", (user_id,'explore',now+120))
            await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,?) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+excluded.amount", (user_id,'explore',len(chosen)))
            await conn.execute("UPDATE kingdoms SET development=development+?,prestige=prestige+? WHERE user_id=?", (len(chosen)*5, len(chosen)*2,user_id))
            await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (user_id,'explore',f"tiles={[(t['x'],t['y']) for t in chosen]}; rewards={rewards}",now))
            await conn.commit()
    return True, f"Đã khám phá {len(chosen)} ô mới. Thưởng: " + ', '.join(f"{k} +{v}" for k,v in rewards.items() if v)
