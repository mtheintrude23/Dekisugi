import json
from ..constants import UNITS
from ..utils import now_ts
from .combat import army_power

MARCH_COOLDOWN = 600
NEWBIE_PROTECTION = 24 * 3600

def march_duration(army_rows):
    total = sum(max(0, int(r['quantity'])) for r in army_rows)
    if total <= 0: return 0
    slowest = min((UNITS.get(r['kind'], {}).get('speed', 1.0) for r in army_rows if int(r['quantity']) > 0), default=1.0)
    return max(30, min(3600, int(120 / max(0.25, slowest) + total * 0.25)))

async def start_march(database, attacker_id: int, target_id: int):
    now = now_ts()
    if attacker_id == target_id: return False, "Không thể tấn công đế chế của chính mình."
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur = await conn.execute("SELECT created_at,shield_until,alliance_id,name FROM kingdoms WHERE user_id=?", (target_id,)); target = await cur.fetchone()
            cur = await conn.execute("SELECT alliance_id FROM kingdoms WHERE user_id=?", (attacker_id,)); attacker = await cur.fetchone()
            if not attacker:
                await conn.rollback(); return False, "Bạn chưa có đế chế."
            if not target:
                await conn.rollback(); return False, "Không tìm thấy đế chế mục tiêu."
            if target['shield_until'] > now or now - int(target['created_at']) < NEWBIE_PROTECTION:
                await conn.rollback(); return False, "Mục tiêu đang được bảo hộ tân thủ."
            if attacker['alliance_id'] and attacker['alliance_id'] == target['alliance_id']:
                await conn.rollback(); return False, "Không thể tấn công thành viên cùng liên minh."
            cur = await conn.execute("SELECT relation,expires_at FROM diplomacy_relations WHERE source_id=? AND target_id=?", (attacker_id,target_id)); relation = await cur.fetchone()
            if relation and relation['relation'] in ("peace", "truce") and (relation['relation']=="peace" or relation['expires_at']>now):
                await conn.rollback(); return False, "Hai đế chế đang trong hòa bình/đình chiến."
            key = f"march:{target_id}"
            cur = await conn.execute("SELECT expires_at FROM cooldowns WHERE user_id=? AND key=?", (attacker_id,key)); cd = await cur.fetchone()
            if cd and cd['expires_at'] > now:
                await conn.rollback(); return False, f"Đang hồi chiêu; thử lại <t:{cd['expires_at']}:R>."
            cur = await conn.execute("SELECT kind,quantity FROM army_units WHERE user_id=? AND quantity>0", (attacker_id,)); rows = await cur.fetchall()
            cur = await conn.execute("SELECT kind,level FROM technologies WHERE user_id=?", (attacker_id,)); tech = {r['kind']:r['level'] for r in await cur.fetchall()}
            cur = await conn.execute("SELECT kind,level FROM unit_upgrades WHERE user_id=?", (attacker_id,)); equipment = {r['kind']:r['level'] for r in await cur.fetchall()}
            power = army_power(rows, tech, equipment=equipment)
            if power < 50:
                await conn.rollback(); return False, "Cần sức mạnh quân đội tối thiểu 50 để hành quân PvP."
            units = {r['kind']: int(r['quantity']) for r in rows}
            duration = max(20, int(march_duration(rows) / (1 + tech.get("logistics",0)*0.1)))
            for kind, quantity in units.items():
                await conn.execute("UPDATE army_units SET quantity=0 WHERE user_id=? AND kind=?", (attacker_id,kind))
            await conn.execute("INSERT INTO troop_marches(user_id,target_id,units_json,depart_at,arrive_at,state) VALUES(?,?,?,?,?,'marching')", (attacker_id,target_id,json.dumps(units),now,now+duration))
            await conn.execute("INSERT INTO cooldowns(user_id,key,expires_at) VALUES(?,?,?) ON CONFLICT(user_id,key) DO UPDATE SET expires_at=excluded.expires_at", (attacker_id,key,now+MARCH_COOLDOWN))
            await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (attacker_id,'march',f'target={target_id}; duration={duration}',now))
            await conn.commit()
    return True, f"Quân đội đã rời thành hướng tới **{target['name']}**. Thời gian hành quân khoảng {duration} giây. Theo dõi trong mục Quân đội → Hành quân."

async def resolve_marches(database):
    """Resolve due marches once, persist outcomes before any presentation."""
    import random
    now = now_ts(); resolved = 0
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur = await conn.execute("SELECT * FROM troop_marches WHERE state='marching' AND arrive_at<=?", (now,)); marches = await cur.fetchall()
            for march in marches:
                sent = json.loads(march['units_json'])
                attack_power = sum(UNITS.get(k,{}).get('attack',0)*q for k,q in sent.items())
                cur = await conn.execute("SELECT kind,quantity FROM army_units WHERE user_id=? AND quantity>0", (march['target_id'],)); defender_rows = await cur.fetchall()
                defender_start = {r['kind']:int(r['quantity']) for r in defender_rows}
                cur = await conn.execute("SELECT kind,level FROM technologies WHERE user_id=?", (march['target_id'],)); defender_tech = {r['kind']:r['level'] for r in await cur.fetchall()}
                attack_tech_cur = await conn.execute("SELECT kind,level FROM technologies WHERE user_id=?", (march['user_id'],)); attack_tech = {r['kind']:r['level'] for r in await attack_tech_cur.fetchall()}
                cur = await conn.execute("SELECT kind,level FROM unit_upgrades WHERE user_id=?", (march['user_id'],)); attack_equipment = {r['kind']:r['level'] for r in await cur.fetchall()}
                cur = await conn.execute("SELECT kind,level FROM unit_upgrades WHERE user_id=?", (march['target_id'],)); defense_equipment = {r['kind']:r['level'] for r in await cur.fetchall()}
                attack_power = int(sum(UNITS.get(k,{}).get('attack',0)*q*(1+attack_equipment.get(k,0)*0.05) for k,q in sent.items()) * (1 + attack_tech.get('military',0)*0.1))
                defense_power = int(sum(UNITS.get(k,{}).get('defense',0)*q*(1+defense_equipment.get(k,0)*0.05) for k,q in defender_start.items()) * (1 + defender_tech.get('military',0)*0.1))
                draw = defense_power > 0 and defense_power * 0.9 <= attack_power <= defense_power * 1.1
                won = not draw and attack_power >= max(1, int(defense_power * random.uniform(0.8,1.2)))
                attacker_survivors = {k: max(0, q - int(q*random.uniform(0.10 if won else 0.25 if draw else 0.35,0.30 if won else 0.40 if draw else 0.65))) for k,q in sent.items()}
                defender_survivors = {k: max(0, q - int(q*random.uniform(0.25 if won else 0.15 if draw else 0.05,0.55 if won else 0.35 if draw else 0.20))) for k,q in defender_start.items()}
                for kind, quantity in attacker_survivors.items():
                    await conn.execute("UPDATE army_units SET quantity=quantity+? WHERE user_id=? AND kind=?", (quantity,march['user_id'],kind))
                for kind, quantity in defender_survivors.items():
                    await conn.execute("UPDATE army_units SET quantity=? WHERE user_id=? AND kind=?", (quantity,march['target_id'],kind))
                reward = {'gold':random.randint(150,400),'wood':random.randint(30,100)} if won else {}
                for resource, amount in reward.items():
                    await conn.execute("UPDATE resources SET amount=amount+? WHERE user_id=? AND kind=?", (amount,march['user_id'],resource))
                result = 'draw' if draw else 'victory' if won else 'defeat'
                await conn.execute("INSERT INTO battles(attacker_id,defender_id,kind,result,attacker_start,defender_start,attacker_end,defender_end,reward,started_at,ended_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)", (march['user_id'],march['target_id'],'pvp',result,json.dumps(sent),json.dumps(defender_start),json.dumps(attacker_survivors),json.dumps(defender_survivors),json.dumps(reward),march['depart_at'],now))
                await conn.execute("UPDATE troop_marches SET state='resolved',result=? WHERE id=?", (result,march['id']))
                await conn.execute("UPDATE kingdoms SET prestige=prestige+? WHERE user_id=?", (50 if won else 10 if draw else 0,march['user_id']))
                if won:
                    await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+1",(march['user_id'],"victory"))
                resolved += 1
            await conn.commit()
    return resolved

async def list_marches(database, user_id):
    async with await database.connect() as conn:
        cur = await conn.execute("SELECT m.*,k.name AS target_name FROM troop_marches m LEFT JOIN kingdoms k ON k.user_id=m.target_id WHERE m.user_id=? ORDER BY m.id DESC LIMIT 10", (user_id,))
        return await cur.fetchall()


async def cancel_march(database, user_id: int, march_id: int):
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur = await conn.execute("SELECT * FROM troop_marches WHERE id=? AND user_id=? AND state='marching'", (march_id,user_id))
            march = await cur.fetchone()
            if not march:
                await conn.rollback(); return False, "Không tìm thấy hành quân đang di chuyển của bạn."
            if march['arrive_at'] <= now_ts():
                await conn.rollback(); return False, "Quân đã tới mục tiêu; không thể hủy sau thời điểm đến."
            units = json.loads(march['units_json'])
            for kind, quantity in units.items():
                await conn.execute("UPDATE army_units SET quantity=quantity+? WHERE user_id=? AND kind=?", (int(quantity),user_id,kind))
            await conn.execute("UPDATE troop_marches SET state='cancelled',result='cancelled' WHERE id=?", (march_id,))
            await conn.commit()
    return True, "Đã hủy hành quân và đưa quân trở về thành."
