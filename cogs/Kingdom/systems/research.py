from ..constants import TECHS
from ..utils import now_ts
async def start_research(database,user_id,kind):
    if kind not in TECHS: return False,"Công nghệ không hợp lệ."
    await finish_research(database,user_id)  # nghiên cứu đã xong nhưng chưa được scheduler xử lý không được chặn hàng đợi
    spec=TECHS[kind]; now=now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT level FROM buildings WHERE user_id=? AND kind='academy'",(user_id,)); academy=await cur.fetchone()
            if not academy or academy["level"] < 1:
                await conn.rollback(); return False,"Cần xây Học viện để nghiên cứu công nghệ."
            cur=await conn.execute("SELECT kind FROM research_queue WHERE user_id=? AND state='active'",(user_id,))
            if await cur.fetchone(): await conn.rollback(); return False,"Đang nghiên cứu một công nghệ khác."
            cur=await conn.execute("SELECT amount FROM resources WHERE user_id=? AND kind='research'",(user_id,)); r=await cur.fetchone()
            cur=await conn.execute("SELECT amount FROM resources WHERE user_id=? AND kind='gold'",(user_id,)); g=await cur.fetchone()
            for req in spec["requires"]:
                cur=await conn.execute("SELECT level FROM technologies WHERE user_id=? AND kind=?",(user_id,req)); rr=await cur.fetchone()
                if not rr or rr["level"]<1: await conn.rollback(); return False,f"Cần nghiên cứu {TECHS[req]['name']} trước."
            if not r or r["amount"]<spec["cost"].get("research",0) or not g or g["amount"]<spec["cost"].get("gold",0):
                await conn.rollback(); return False,"Không đủ vàng hoặc điểm nghiên cứu."
            await conn.execute("UPDATE resources SET amount=amount-? WHERE user_id=? AND kind='research'",(spec["cost"].get("research",0),user_id))
            await conn.execute("UPDATE resources SET amount=amount-? WHERE user_id=? AND kind='gold'",(spec["cost"].get("gold",0),user_id))
            await conn.execute("INSERT INTO research_queue(user_id,kind,started_at,completes_at,state) VALUES(?,?,?,?, 'active')",(user_id,kind,now,now+spec["time"]))
            await conn.commit()
    return True,f"Bắt đầu nghiên cứu {spec['name']}."
async def finish_research(database,user_id):
    now=now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT * FROM research_queue WHERE user_id=? AND state='active' AND completes_at<=?",(user_id,now))
            rows=await cur.fetchall()
            for r in rows:
                await conn.execute("INSERT INTO technologies(user_id,kind,level) VALUES(?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET level=level+1",(user_id,r["kind"]))
                await conn.execute("UPDATE research_queue SET state='completed' WHERE id=?",(r["id"],))
                await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+1",(user_id,"research"))
                await conn.execute("INSERT OR IGNORE INTO achievements(user_id,achievement_id,unlocked_at) VALUES(?,?,?)",(user_id,"first_research",now))
            await conn.commit()
            return len(rows)
