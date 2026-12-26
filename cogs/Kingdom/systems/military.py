from ..constants import UNITS
from ..utils import now_ts

async def upgrade_equipment(database, user_id, unit_kind):
    if unit_kind not in UNITS:
        return False, "Loại quân không hợp lệ."
    now = now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur = await conn.execute("SELECT level FROM buildings WHERE user_id=? AND kind='blacksmith'", (user_id,)); smith = await cur.fetchone()
            if not smith or smith['level'] < 1:
                await conn.rollback(); return False, "Cần xây Lò rèn trước để nâng cấp trang bị."
            cur = await conn.execute("SELECT level FROM unit_upgrades WHERE user_id=? AND kind=?", (user_id,unit_kind)); row = await cur.fetchone()
            level = int(row['level']) if row else 0
            if level >= 5:
                await conn.rollback(); return False, "Trang bị của loại quân này đã đạt cấp tối đa 5."
            target = level + 1; gold_cost = 150 * target; iron_cost = 15 * target
            cur = await conn.execute("SELECT kind,amount FROM resources WHERE user_id=? AND kind IN ('gold','iron')", (user_id,)); resources = {r['kind']:r['amount'] for r in await cur.fetchall()}
            if resources.get('gold',0) < gold_cost or resources.get('iron',0) < iron_cost:
                await conn.rollback(); return False, f"Cần {gold_cost} vàng và {iron_cost} sắt."
            cur = await conn.execute("SELECT quantity FROM army_units WHERE user_id=? AND kind=?", (user_id,unit_kind)); army = await cur.fetchone()
            if not army or army['quantity'] <= 0:
                await conn.rollback(); return False, "Bạn cần có ít nhất một đơn vị loại quân này."
            await conn.execute("UPDATE resources SET amount=amount-? WHERE user_id=? AND kind='gold'", (gold_cost,user_id))
            await conn.execute("UPDATE resources SET amount=amount-? WHERE user_id=? AND kind='iron'", (iron_cost,user_id))
            await conn.execute("INSERT INTO unit_upgrades(user_id,kind,level,updated_at) VALUES(?,?,?,?) ON CONFLICT(user_id,kind) DO UPDATE SET level=excluded.level,updated_at=excluded.updated_at", (user_id,unit_kind,target,now))
            await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (user_id,'equipment_upgrade',f'{unit_kind}:{target}',now))
            await conn.commit()
    return True, f"Đã nâng trang bị {UNITS[unit_kind]['name']} lên cấp {target}; sức mạnh loại quân này tăng 5% mỗi cấp."

async def get_equipment(database, user_id):
    async with await database.connect() as conn:
        cur = await conn.execute("SELECT kind,level FROM unit_upgrades WHERE user_id=?", (user_id,))
        return {r['kind']:int(r['level']) for r in await cur.fetchall()}
