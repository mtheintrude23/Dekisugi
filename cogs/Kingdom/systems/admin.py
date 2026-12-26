"""Thao tác quản trị (chỉ dùng từ bảng Quản trị dành cho chủ bot)."""
from ..constants import RESOURCES
from ..utils import now_ts

async def _exists(conn, user_id):
    cur = await conn.execute("SELECT name FROM kingdoms WHERE user_id=?", (user_id,))
    return await cur.fetchone()

async def admin_give(database, admin_id, user_id, resource, amount):
    if resource not in RESOURCES: return False, "Tài nguyên không hợp lệ."
    async with database.lock:
        async with await database.connect() as conn:
            if not await _exists(conn, user_id): return False, "Người chơi chưa có đế chế."
            await conn.execute("INSERT INTO resources(user_id,kind,amount) VALUES(?,?,?) ON CONFLICT(user_id,kind) DO UPDATE SET amount=MAX(0,amount+excluded.amount)", (user_id, resource, amount))
            await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (user_id, "admin_give", f"{resource}:{amount} by {admin_id}", now_ts()))
            await conn.commit()
    return True, f"Đã {'cộng' if amount >= 0 else 'trừ'} {abs(amount):,} {resource}."

async def admin_set_zero(database, admin_id, user_id, resource):
    if resource not in RESOURCES: return False, "Tài nguyên không hợp lệ."
    async with database.lock:
        async with await database.connect() as conn:
            if not await _exists(conn, user_id): return False, "Người chơi chưa có đế chế."
            await conn.execute("UPDATE resources SET amount=0 WHERE user_id=? AND kind=?", (user_id, resource))
            await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (user_id, "admin_set", f"{resource}:0 by {admin_id}", now_ts()))
            await conn.commit()
    return True, f"Đã đặt {resource} về 0."

async def admin_adjust(database, admin_id, user_id, field, delta):
    if field not in ("level", "prestige"): return False, "Trường không hợp lệ."
    low, high = (1, 100) if field == "level" else (0, 2_000_000_000)
    async with database.lock:
        async with await database.connect() as conn:
            if not await _exists(conn, user_id): return False, "Người chơi chưa có đế chế."
            await conn.execute(f"UPDATE kingdoms SET {field}=MIN(?,MAX(?,{field}+?)) WHERE user_id=?", (high, low, delta, user_id))
            await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (user_id, "admin_adjust", f"{field}:{delta} by {admin_id}", now_ts()))
            await conn.commit()
    return True, f"Đã chỉnh {'cấp đế chế' if field == 'level' else 'uy danh'} {'+' if delta >= 0 else ''}{delta}."

async def admin_reset(database, admin_id, user_id):
    async with database.lock:
        async with await database.connect() as conn:
            row = await _exists(conn, user_id)
            if not row: return False, "Người chơi chưa có đế chế."
            await conn.execute("BEGIN IMMEDIATE")
            # Dọn các bảng không có khóa ngoại tới kingdoms.
            cur = await conn.execute("SELECT id FROM alliances WHERE leader_id=?", (user_id,))
            for a in await cur.fetchall():
                await conn.execute("UPDATE kingdoms SET alliance_id=NULL WHERE alliance_id=?", (a["id"],))
                await conn.execute("DELETE FROM alliance_members WHERE alliance_id=?", (a["id"],))
                await conn.execute("DELETE FROM alliance_invites WHERE alliance_id=?", (a["id"],))
                await conn.execute("DELETE FROM alliances WHERE id=?", (a["id"],))
            await conn.execute("DELETE FROM alliance_members WHERE user_id=?", (user_id,))
            await conn.execute("DELETE FROM alliance_invites WHERE invitee_id=? OR inviter_id=?", (user_id, user_id))
            await conn.execute("DELETE FROM market_orders WHERE seller_id=? AND state='open'", (user_id,))
            await conn.execute("DELETE FROM diplomacy_relations WHERE source_id=? OR target_id=?", (user_id, user_id))
            await conn.execute("DELETE FROM kingdoms WHERE user_id=?", (user_id,))
            await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (user_id, "admin_reset", f"by {admin_id}", now_ts()))
            await conn.commit()
    return True, f"Đã xóa đế chế **{row['name']}**."
