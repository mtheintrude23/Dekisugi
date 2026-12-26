from ..utils import now_ts
async def create_alliance(database,user_id,name,emblem="🛡️"):
    name=name.strip()[:40]
    if len(name)<3:return False,"Tên liên minh cần ít nhất 3 ký tự."
    now=now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT alliance_id FROM kingdoms WHERE user_id=?",(user_id,)); k=await cur.fetchone()
            if not k: await conn.rollback(); return False,"Bạn chưa có đế chế."
            if k["alliance_id"]: await conn.rollback(); return False,"Bạn đã ở trong liên minh."
            try:
                cur=await conn.execute("INSERT INTO alliances(name,emblem,leader_id,created_at) VALUES(?,?,?,?)",(name,emblem,user_id,now))
                aid=cur.lastrowid
                await conn.execute("INSERT INTO alliance_members(alliance_id,user_id,role,joined_at) VALUES(?,?,'leader',?)",(aid,user_id,now))
                await conn.execute("UPDATE kingdoms SET alliance_id=? WHERE user_id=?",(aid,user_id))
                await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+1",(user_id,"alliance"))
                await conn.execute("INSERT OR IGNORE INTO achievements(user_id,achievement_id,unlocked_at) VALUES(?,?,?)",(user_id,"first_alliance",now))
                await conn.commit()
                return True,f"Đã thành lập liên minh {emblem} **{name}**."
            except Exception:
                await conn.rollback(); return False,"Tên liên minh đã tồn tại hoặc không thể tạo."
async def invite_member(database,leader_id,target_id):
    now=now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT id FROM alliances WHERE leader_id=?",(leader_id,)); a=await cur.fetchone()
            cur=await conn.execute("SELECT alliance_id FROM kingdoms WHERE user_id=?",(target_id,)); t=await cur.fetchone()
            if not a or not t or t["alliance_id"]: await conn.rollback(); return False,"Không thể mời người chơi này."
            await conn.execute("INSERT INTO alliance_invites(alliance_id,inviter_id,invitee_id,created_at) VALUES(?,?,?,?) ON CONFLICT(alliance_id,invitee_id) DO UPDATE SET state='pending',created_at=excluded.created_at",(a["id"],leader_id,target_id,now))
            await conn.commit()
    return True,"Đã gửi lời mời liên minh."
async def respond_invite(database,user_id,accept=True):
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT alliance_id FROM alliance_invites WHERE invitee_id=? AND state='pending' ORDER BY id DESC LIMIT 1",(user_id,)); inv=await cur.fetchone()
            cur=await conn.execute("SELECT alliance_id FROM kingdoms WHERE user_id=?",(user_id,)); k=await cur.fetchone()
            if not inv or not k or k["alliance_id"]: await conn.rollback(); return False,"Không có lời mời phù hợp."
            if accept:
                await conn.execute("INSERT INTO alliance_members(alliance_id,user_id,role,joined_at) VALUES(?,?,'member',?)",(inv["alliance_id"],user_id,now_ts()))
                await conn.execute("UPDATE kingdoms SET alliance_id=? WHERE user_id=?",(inv["alliance_id"],user_id))
                await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+1",(user_id,"alliance"))
                await conn.execute("INSERT OR IGNORE INTO achievements(user_id,achievement_id,unlocked_at) VALUES(?,?,?)",(user_id,"first_alliance",now_ts()))
            await conn.execute("UPDATE alliance_invites SET state=? WHERE alliance_id=? AND invitee_id=?",("accepted" if accept else "declined",inv["alliance_id"],user_id))
            await conn.commit()
    return True,"Đã gia nhập liên minh." if accept else "Đã từ chối lời mời."

async def set_relation(database, user_id, target_id, relation, duration_hours=0):
    """Set a bilateral peace/war/truce relation, persisted with an optional expiry."""
    if user_id == target_id:
        return False, "Không thể thiết lập quan hệ với chính mình."
    if relation not in {"peace", "war", "truce"}:
        return False, "Quan hệ phải là peace, war hoặc truce."
    if relation == "truce" and not 1 <= int(duration_hours) <= 168:
        return False, "Thời hạn đình chiến phải từ 1 đến 168 giờ."
    now = now_ts()
    expires = now + int(duration_hours) * 3600 if relation == "truce" else 0
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur = await conn.execute("SELECT user_id FROM kingdoms WHERE user_id IN (?,?)", (user_id,target_id))
            if len(await cur.fetchall()) != 2:
                await conn.rollback(); return False, "Cả hai người chơi phải có đế chế."
            if relation == "war":
                cur = await conn.execute("SELECT relation,expires_at FROM diplomacy_relations WHERE source_id=? AND target_id=?", (user_id,target_id)); cur_rel = await cur.fetchone()
                if cur_rel and cur_rel["relation"] == "truce" and cur_rel["expires_at"] > now:
                    await conn.rollback(); return False, f"Đang trong thời gian đình chiến đến <t:{cur_rel['expires_at']}:R>; không thể tuyên chiến trước khi hết hạn."
            await conn.execute("INSERT INTO diplomacy_relations(source_id,target_id,relation,expires_at,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(source_id,target_id) DO UPDATE SET relation=excluded.relation,expires_at=excluded.expires_at,updated_at=excluded.updated_at", (user_id,target_id,relation,expires,now))
            await conn.execute("INSERT INTO diplomacy_relations(source_id,target_id,relation,expires_at,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(source_id,target_id) DO UPDATE SET relation=excluded.relation,expires_at=excluded.expires_at,updated_at=excluded.updated_at", (target_id,user_id,relation,expires,now))
            await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (user_id,"diplomacy",f"target={target_id}; relation={relation}; expires={expires}",now))
            await conn.commit()
    return True, {"peace":"Đã thiết lập hòa bình song phương.","war":"Đã tuyên chiến song phương.","truce":f"Đình chiến trong {duration_hours} giờ."}[relation]

async def transfer_leadership(database, leader_id, target_id):
    now = now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur = await conn.execute("SELECT id FROM alliances WHERE leader_id=?", (leader_id,)); alliance = await cur.fetchone()
            if not alliance:
                await conn.rollback(); return False, "Chỉ thủ lĩnh hiện tại mới có thể chuyển quyền."
            cur = await conn.execute("SELECT role FROM alliance_members WHERE alliance_id=? AND user_id=?", (alliance['id'],target_id)); member = await cur.fetchone()
            if not member:
                await conn.rollback(); return False, "Người chơi được chọn phải là thành viên của liên minh."
            await conn.execute("UPDATE alliance_members SET role='member' WHERE alliance_id=? AND user_id=?", (alliance['id'],leader_id))
            await conn.execute("UPDATE alliance_members SET role='leader' WHERE alliance_id=? AND user_id=?", (alliance['id'],target_id))
            await conn.execute("UPDATE alliances SET leader_id=? WHERE id=?", (target_id,alliance['id']))
            await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (leader_id,'alliance_transfer',f'alliance={alliance["id"]}; target={target_id}',now))
            await conn.commit()
    return True, f"Đã chuyển quyền thủ lĩnh cho <@{target_id}>."

async def disband_alliance(database, leader_id):
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur = await conn.execute("SELECT id FROM alliances WHERE leader_id=?", (leader_id,)); alliance = await cur.fetchone()
            if not alliance:
                await conn.rollback(); return False, "Chỉ thủ lĩnh mới có thể giải tán liên minh."
            aid = alliance['id']
            await conn.execute("UPDATE kingdoms SET alliance_id=NULL WHERE alliance_id=?", (aid,))
            await conn.execute("DELETE FROM alliance_members WHERE alliance_id=?", (aid,))
            await conn.execute("DELETE FROM alliance_invites WHERE alliance_id=?", (aid,))
            await conn.execute("DELETE FROM alliances WHERE id=?", (aid,))
            await conn.commit()
    return True, "Liên minh đã được giải tán."


async def leave_alliance(database, user_id):
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur = await conn.execute("SELECT alliance_id FROM kingdoms WHERE user_id=?", (user_id,)); k = await cur.fetchone()
            if not k or not k["alliance_id"]:
                await conn.rollback(); return False, "Bạn không thuộc liên minh nào."
            cur = await conn.execute("SELECT leader_id FROM alliances WHERE id=?", (k["alliance_id"],)); a = await cur.fetchone()
            if a and a["leader_id"] == user_id:
                await conn.rollback(); return False, "Thủ lĩnh cần chuyển quyền hoặc giải tán liên minh trước khi rời."
            await conn.execute("DELETE FROM alliance_members WHERE alliance_id=? AND user_id=?", (k["alliance_id"], user_id))
            await conn.execute("UPDATE kingdoms SET alliance_id=NULL WHERE user_id=?", (user_id,))
            await conn.commit()
    return True, "Bạn đã rời liên minh."
