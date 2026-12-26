from ..constants import QUESTS
async def sync_quests(database,user_id):
    async with await database.connect() as conn:
        for qid,q in QUESTS.items():
            await conn.execute("INSERT OR IGNORE INTO quests(user_id,quest_id) VALUES(?,?)",(user_id,qid))
        cur=await conn.execute("SELECT kind,amount FROM quest_progress WHERE user_id=?",(user_id,)); progress={r["kind"]:r["amount"] for r in await cur.fetchall()}
        for qid,q in QUESTS.items():
            await conn.execute("UPDATE quests SET progress=MAX(progress,?) WHERE user_id=? AND quest_id=?",(progress.get(q["kind"],0),user_id,qid))
            await conn.execute("UPDATE quests SET completed=1 WHERE user_id=? AND quest_id=? AND progress>=?",(user_id,qid,q["goal"]))
        await conn.commit()
async def claim_quest(database,user_id,qid):
    if qid not in QUESTS: return False,"Nhiệm vụ không hợp lệ."
    q=QUESTS[qid]
    await sync_quests(database,user_id)
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT completed,claimed,progress FROM quests WHERE user_id=? AND quest_id=?",(user_id,qid)); row=await cur.fetchone()
            if not row or not row["completed"] or row["claimed"]: await conn.rollback(); return False,"Nhiệm vụ chưa hoàn thành hoặc đã nhận thưởng."
            for resource,amount in q["reward"].items():
                await conn.execute("UPDATE resources SET amount=amount+? WHERE user_id=? AND kind=?",(amount,user_id,resource))
            await conn.execute("UPDATE quests SET claimed=1 WHERE user_id=? AND quest_id=?",(user_id,qid))
            await conn.commit()
    return True,f"Đã nhận thưởng nhiệm vụ {q['name']}."
