from ..constants import BUILDINGS, BUILDING_UNLOCKS
from ..utils import now_ts
def construction_quote(kind, level, tech_level=0):
    """Chi phí và thời gian xây cấp level+1 (một nguồn duy nhất cho UI và logic)."""
    spec = BUILDINGS[kind]
    mult = int(level) + 1
    cost = {r: a * mult for r, a in spec["cost"].items()}
    duration = max(5, int(spec["time"] * mult / (1 + int(tech_level) * 0.1)))
    return cost, duration

async def start_construction(database,user_id,kind):
    if kind not in BUILDINGS: return False,"Loại công trình không hợp lệ."
    await finish_construction(database,user_id)  # công trình đã xong nhưng chưa được scheduler xử lý không được chặn hàng đợi
    spec=BUILDINGS[kind]; now=now_ts()
    unlocks = BUILDING_UNLOCKS
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT citadel_level FROM kingdoms WHERE user_id=?",(user_id,)); k=await cur.fetchone()
            if not k: await conn.rollback(); return False,"Bạn chưa có đế chế."
            required = unlocks.get(kind, 1)
            if int(k["citadel_level"]) < required:
                await conn.rollback(); return False, f"Cần Thành chính cấp {required} để mở khóa {spec['name']}."
            cur=await conn.execute("SELECT level FROM buildings WHERE user_id=? AND kind=?",(user_id,kind)); b=await cur.fetchone()
            level=int(b["level"]) if b else 0
            if level==0:
                cur=await conn.execute("SELECT x,y FROM territories WHERE user_id=? AND explored=1",(user_id,)); plots={(r["x"],r["y"]) for r in await cur.fetchall()}
                cur=await conn.execute("SELECT x,y FROM buildings WHERE user_id=?",(user_id,)); occupied={(r["x"],r["y"]) for r in await cur.fetchall()}
                if not (plots-occupied): await conn.rollback(); return False,"Không còn ô đất trống đã khám phá. Hãy mở **Bản đồ** và bấm Khám phá để mở rộng trước."
            if level>=spec["max"]: await conn.rollback(); return False,"Công trình đã đạt cấp tối đa."
            if kind!="citadel" and level==0 and int(k["citadel_level"])<1: await conn.rollback(); return False,"Cần nâng Thành chính."
            cur=await conn.execute("SELECT 1 FROM construction_queue WHERE user_id=? AND state='active'",(user_id,))
            if await cur.fetchone(): await conn.rollback(); return False,"Bạn đang có công trình thi công."
            cost={r["kind"]:r["amount"] for r in await (await conn.execute("SELECT kind,amount FROM resources WHERE user_id=?",(user_id,))).fetchall()}
            multiplier=level+1
            for resource,amount in spec["cost"].items():
                needed=amount*multiplier
                if cost.get(resource,0)<needed: await conn.rollback(); return False,f"Không đủ {resource}: cần {needed}."
            for resource,amount in spec["cost"].items():
                await conn.execute("UPDATE resources SET amount=amount-? WHERE user_id=? AND kind=?",(amount*multiplier,user_id,resource))
            cur=await conn.execute("SELECT level FROM technologies WHERE user_id=? AND kind='construction'",(user_id,)); tech_row=await cur.fetchone()
            speed_bonus=(int(tech_row["level"])*0.1) if tech_row else 0
            duration=max(5,int(spec["time"]*multiplier/(1+speed_bonus)))
            await conn.execute("INSERT INTO construction_queue(user_id,kind,target_level,started_at,completes_at,state) VALUES(?,?,?,?,?,'active')",(user_id,kind,level+1,now,now+duration))
            await conn.commit()
    return True,f"Đã bắt đầu xây {spec['name']} cấp {level+1}; hoàn thành sau {duration} giây."
async def finish_construction(database,user_id):
    now=now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT * FROM construction_queue WHERE user_id=? AND state='active' AND completes_at<=?",(user_id,now))
            rows=await cur.fetchall()
            for r in rows:
                cur=await conn.execute("SELECT x,y FROM buildings WHERE user_id=? AND kind=?",(user_id,r["kind"])); existing=await cur.fetchone()
                if existing:
                    bx,by=existing["x"],existing["y"]
                else:
                    cur=await conn.execute("SELECT x,y FROM territories WHERE user_id=? AND explored=1 ORDER BY ABS(x)+ABS(y),y,x",(user_id,)); plots=await cur.fetchall()
                    cur=await conn.execute("SELECT x,y FROM buildings WHERE user_id=?",(user_id,)); occupied={(b["x"],b["y"]) for b in await cur.fetchall()}
                    free=next(((p["x"],p["y"]) for p in plots if (p["x"],p["y"]) not in occupied),(0,0))
                    bx,by=free
                await conn.execute("INSERT INTO buildings(user_id,kind,level,x,y,created_at,updated_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id,kind) DO UPDATE SET level=excluded.level,updated_at=excluded.updated_at",(user_id,r["kind"],r["target_level"],bx,by,now,now))
                if r["kind"]=="citadel":
                    await conn.execute("UPDATE kingdoms SET citadel_level=?,level=MAX(level,?),prestige=prestige+100,development=development+25 WHERE user_id=?",(r["target_level"],r["target_level"],user_id))
                    if r["target_level"] >= 2:
                        await conn.execute("INSERT OR IGNORE INTO achievements(user_id,achievement_id,unlocked_at) VALUES(?,?,?)",(user_id,"citadel_2",now))
                        await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+1",(user_id,"citadel2"))
                if r["kind"]=="wonder":
                    await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+1",(user_id,"wonder"))
                await conn.execute("UPDATE construction_queue SET state='completed' WHERE id=?",(r["id"],))
                await conn.execute("UPDATE kingdoms SET development=development+10 WHERE user_id=?",(user_id,))
                await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+1",(user_id,"build"))
            await conn.commit()
            return len(rows)
