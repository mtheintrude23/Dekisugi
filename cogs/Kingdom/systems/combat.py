import random, json
from ..constants import UNITS
from ..utils import now_ts
def army_power(units, technologies=None, defense=False, equipment=None):
    technologies=technologies or {}; equipment=equipment or {}; power=0
    for u in units:
        spec=UNITS.get(u["kind"])
        if spec:
            base=spec["defense"] if defense else spec["attack"]
            power += int(int(u["quantity"])*base*(1+equipment.get(u["kind"],0)*0.05))
    return int(power*(1+technologies.get("military",0)*.1))
async def raid_npc(database,user_id):
    now=now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT expires_at FROM cooldowns WHERE user_id=? AND key='raid'",(user_id,)); cd=await cur.fetchone()
            if cd and cd["expires_at"]>now: await conn.rollback(); return False,"Đang hồi chiêu."
            cur=await conn.execute("SELECT kind,quantity FROM army_units WHERE user_id=? AND quantity>0",(user_id,)); army=await cur.fetchall()
            cur=await conn.execute("SELECT kind,level FROM technologies WHERE user_id=?",(user_id,)); tech={r['kind']:r['level'] for r in await cur.fetchall()}
            cur=await conn.execute("SELECT kind,level FROM unit_upgrades WHERE user_id=?",(user_id,)); equipment={r['kind']:r['level'] for r in await cur.fetchall()}
            power=army_power(army,tech,equipment=equipment)
            if power<20: await conn.rollback(); return False,"Cần sức mạnh quân đội ít nhất 20."
            enemy=random.randint(max(10,power//2),max(20,power*2))
            won=power>=enemy
            casualties={r["kind"]:max(0,int(r["quantity"])*(random.randint(3,12) if won else random.randint(15,35))//100) for r in army}
            survivors={r["kind"]:max(0,int(r["quantity"])-casualties.get(r["kind"],0)) for r in army}
            for kind,n in casualties.items(): await conn.execute("UPDATE army_units SET quantity=MAX(0,quantity-?) WHERE user_id=? AND kind=?",(n,user_id,kind))
            reward={"gold":random.randint(100,300),"food":random.randint(50,150)} if won else {}
            for resource,amount in reward.items(): await conn.execute("UPDATE resources SET amount=amount+? WHERE user_id=? AND kind=?",(amount,user_id,resource))
            result="victory" if won else "defeat"
            await conn.execute("INSERT INTO battles(attacker_id,kind,result,attacker_start,defender_start,attacker_end,defender_end,reward,started_at,ended_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(user_id,"npc",result,json.dumps([dict(r) for r in army]),json.dumps({"raider":enemy}),json.dumps(survivors),"{}",json.dumps(reward),now,now))
            await conn.execute("INSERT INTO cooldowns(user_id,key,expires_at) VALUES(?,?,?) ON CONFLICT(user_id,key) DO UPDATE SET expires_at=excluded.expires_at",(user_id,"raid",now+300))
            if won:
                await conn.execute("INSERT OR IGNORE INTO achievements(user_id,achievement_id,unlocked_at) VALUES(?,?,?)",(user_id,"first_victory",now))
                await conn.execute("UPDATE kingdoms SET prestige=prestige+25,development=development+5 WHERE user_id=?",(user_id,))
                await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+1",(user_id,"victory"))
            await conn.commit()
            return True,f"{'Chiến thắng' if won else 'Thất bại'}! Sức mạnh {power} vs {enemy}. Thương vong: {sum(casualties.values())}. Phần thưởng: {reward or 'không có'}."
