from .economy import production_rates, accrue, storage_capacity
from ..utils import now_ts
from ..constants import RESOURCES
async def collect(database, user_id):
    now = now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT last_tick,terrain,direction FROM kingdoms WHERE user_id=?",(user_id,))
            row=await cur.fetchone()
            if not row: await conn.rollback(); return None
            elapsed=now-int(row["last_tick"])
            if elapsed < 300:
                await conn.rollback()
                return {resource: 0 for resource in RESOURCES}
            cur=await conn.execute("SELECT kind,level FROM buildings WHERE user_id=?",(user_id,))
            buildings=await cur.fetchall()
            cur=await conn.execute("SELECT kind,level FROM technologies WHERE user_id=?",(user_id,))
            tech={r["kind"]:r["level"] for r in await cur.fetchall()}
            amounts=accrue(elapsed,production_rates(buildings,tech,row))
            cur=await conn.execute("SELECT kind,quantity FROM army_units WHERE user_id=?",(user_id,))
            army=await cur.fetchall()
            from ..constants import UNITS
            upkeep_per_hour=sum(int(row["quantity"])*UNITS.get(row["kind"],{}).get("upkeep",{}).get("food",0) for row in army)
            food_upkeep=int(upkeep_per_hour*max(0,min(elapsed,72*3600))/3600)
            if not any(v>0 for v in amounts.values()) and food_upkeep<=0:
                # Chưa đủ thời gian để sinh ra 1 đơn vị nào: giữ nguyên last_tick, tránh làm tròn mất sản lượng nhỏ.
                await conn.rollback()
                return {resource: 0 for resource in RESOURCES}
            cap=storage_capacity(buildings)
            current={}
            for kind in RESOURCES:
                cur=await conn.execute("SELECT amount FROM resources WHERE user_id=? AND kind=?",(user_id,kind))
                r=await cur.fetchone(); current[kind]=int(r["amount"]) if r else 0
                produced=amounts.get(kind,0)
                if kind=="food":
                    available=current[kind]+produced
                    shortage=max(0,food_upkeep-available)
                    new=max(0,min(max(cap,current[kind]),available-food_upkeep))
                    if shortage:
                        penalty=min(10,max(1,shortage//100+1))
                        await conn.execute("UPDATE kingdoms SET stability=MAX(0,stability-?),happiness=MAX(0,happiness-?) WHERE user_id=?",(penalty,penalty,user_id))
                    else:
                        heal=min(5,max(1,elapsed//3600))
                        await conn.execute("UPDATE kingdoms SET stability=MIN(100,stability+?),happiness=MIN(100,happiness+?) WHERE user_id=?",(heal,heal,user_id))
                else:
                    new=max(0,min(max(cap,current[kind]),current[kind]+produced))
                await conn.execute("INSERT INTO resources(user_id,kind,amount) VALUES(?,?,?) ON CONFLICT(user_id,kind) DO UPDATE SET amount=excluded.amount",(user_id,kind,new))
                amounts[kind]=new-current[kind]
            await conn.execute("UPDATE kingdoms SET last_tick=? WHERE user_id=?",(now,user_id))
            await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)",(user_id,"collect",str(amounts),now))
            harvested=any(amounts.get(resource, 0) > 0 for resource in RESOURCES)
            if harvested:
                from .events import record_harvest_participation
                await record_harvest_participation(conn, user_id, now)
                await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+1",(user_id,"collect"))
            await conn.commit()
            return amounts
