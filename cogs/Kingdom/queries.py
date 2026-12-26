"""Các truy vấn chỉ-đọc phục vụ giao diện nút bấm."""
import json
from .utils import now_ts


async def _all(database, sql, args=()):
    async with await database.connect() as conn:
        cur = await conn.execute(sql, args)
        return [dict(r) for r in await cur.fetchall()]


async def _one(database, sql, args=()):
    rows = await _all(database, sql, args)
    return rows[0] if rows else None


async def tech_levels(database, uid):
    return {r["kind"]: int(r["level"]) for r in await _all(database, "SELECT kind,level FROM technologies WHERE user_id=?", (uid,))}


async def equipment_levels(database, uid):
    return {r["kind"]: int(r["level"]) for r in await _all(database, "SELECT kind,level FROM unit_upgrades WHERE user_id=?", (uid,))}


async def active_construction(database, uid):
    return await _one(database, "SELECT kind,target_level,started_at,completes_at FROM construction_queue WHERE user_id=? AND state='active' ORDER BY completes_at LIMIT 1", (uid,))


async def active_research(database, uid):
    return await _one(database, "SELECT kind,started_at,completes_at FROM research_queue WHERE user_id=? AND state='active' ORDER BY completes_at LIMIT 1", (uid,))


async def cooldown(database, uid, key):
    row = await _one(database, "SELECT expires_at FROM cooldowns WHERE user_id=? AND key=?", (uid, key))
    return int(row["expires_at"]) if row and int(row["expires_at"]) > now_ts() else 0


async def leaderboard(database, limit=10):
    return await _all(database, "SELECT user_id,name,emblem,prestige,citadel_level,level FROM kingdoms ORDER BY prestige DESC,citadel_level DESC,level DESC LIMIT ?", (limit,))


async def my_rank(database, uid):
    row = await _one(database, "SELECT COUNT(*)+1 AS rank FROM kingdoms WHERE prestige > (SELECT prestige FROM kingdoms WHERE user_id=?)", (uid,))
    return int(row["rank"]) if row else None


async def alliance_board(database, limit=5):
    return await _all(database, "SELECT a.name,a.emblem,a.leader_id,COUNT(m.user_id) AS members,COALESCE(SUM(k.prestige),0) AS prestige FROM alliances a LEFT JOIN alliance_members m ON m.alliance_id=a.id LEFT JOIN kingdoms k ON k.user_id=m.user_id GROUP BY a.id ORDER BY prestige DESC,members DESC LIMIT ?", (limit,))


async def other_kingdoms(database, uid, limit=25, exclude_allies=False):
    me = await _one(database, "SELECT alliance_id FROM kingdoms WHERE user_id=?", (uid,))
    rows = await _all(database, "SELECT user_id,name,emblem,prestige,citadel_level,alliance_id,created_at,shield_until FROM kingdoms WHERE user_id<>? ORDER BY prestige DESC,citadel_level DESC LIMIT ?", (uid, limit + 50))
    if exclude_allies and me and me["alliance_id"]:
        rows = [r for r in rows if r["alliance_id"] != me["alliance_id"]]
    return rows[:limit]


async def kingdom_brief(database, uid):
    return await _one(database, "SELECT user_id,name,emblem,prestige,citadel_level,level,alliance_id,created_at,shield_until FROM kingdoms WHERE user_id=?", (uid,))


async def relation_between(database, a, b):
    row = await _one(database, "SELECT relation,expires_at FROM diplomacy_relations WHERE source_id=? AND target_id=?", (a, b))
    if not row:
        return "neutral", 0
    if row["relation"] == "truce" and int(row["expires_at"]) <= now_ts():
        return "neutral", 0
    return row["relation"], int(row["expires_at"])


async def alliance_overview(database, uid):
    me = await _one(database, "SELECT k.alliance_id,a.name,a.emblem,a.leader_id FROM kingdoms k LEFT JOIN alliances a ON a.id=k.alliance_id WHERE k.user_id=?", (uid,))
    if not me:
        return None
    out = {"alliance": None, "members": [], "invite": None}
    if me["alliance_id"]:
        out["alliance"] = {"id": me["alliance_id"], "name": me["name"], "emblem": me["emblem"], "leader_id": me["leader_id"]}
        out["members"] = await _all(database, "SELECT m.user_id,m.role,k.name,k.emblem,k.prestige FROM alliance_members m JOIN kingdoms k ON k.user_id=m.user_id WHERE m.alliance_id=? ORDER BY (m.role='leader') DESC,k.prestige DESC", (me["alliance_id"],))
    else:
        out["invite"] = await _one(database, "SELECT i.alliance_id,a.name,a.emblem,i.inviter_id FROM alliance_invites i JOIN alliances a ON a.id=i.alliance_id WHERE i.invitee_id=? AND i.state='pending' ORDER BY i.id DESC LIMIT 1", (uid,))
    return out


async def open_orders(database, exclude_user=None, limit=25):
    if exclude_user is None:
        return await _all(database, "SELECT id,seller_id,resource,remaining,price_each FROM market_orders WHERE state='open' ORDER BY created_at DESC LIMIT ?", (limit,))
    return await _all(database, "SELECT id,seller_id,resource,remaining,price_each FROM market_orders WHERE state='open' AND seller_id<>? ORDER BY created_at DESC LIMIT ?", (exclude_user, limit))


async def my_orders(database, uid, limit=25):
    return await _all(database, "SELECT id,seller_id,resource,remaining,price_each FROM market_orders WHERE state='open' AND seller_id=? ORDER BY created_at DESC LIMIT ?", (uid, limit))


async def get_order(database, order_id):
    return await _one(database, "SELECT id,seller_id,resource,remaining,price_each,state FROM market_orders WHERE id=?", (order_id,))


async def trade_history(database, uid, limit=12):
    return await _all(database, "SELECT id,order_id,buyer_id,seller_id,resource,quantity,price_each,created_at FROM transactions WHERE buyer_id=? OR seller_id=? ORDER BY id DESC LIMIT ?", (uid, uid, limit))


async def quests_state(database, uid):
    from .systems.quests import sync_quests
    await sync_quests(database, uid)
    return await _all(database, "SELECT quest_id,progress,completed,claimed FROM quests WHERE user_id=?", (uid,))


async def event_state(database, uid):
    from .systems.events import active_events
    out = []
    for e in await active_events(database):
        part = await _one(database, "SELECT progress,claimed FROM event_participation WHERE event_id=? AND user_id=?", (e["id"], uid))
        out.append({"id": e["id"], "name": e["name"], "ends_at": e["ends_at"], "reward": json.loads(e["reward"]),
                    "progress": int(part["progress"]) if part else 0, "claimed": bool(part["claimed"]) if part else False})
    return out


async def inventory_items(database, uid):
    return await _all(database, "SELECT item_id,quantity FROM inventory WHERE user_id=? AND quantity>0 ORDER BY item_id", (uid,))


async def achievements(database, uid):
    return await _all(database, "SELECT achievement_id,unlocked_at FROM achievements WHERE user_id=? ORDER BY unlocked_at DESC", (uid,))


async def marches(database, uid, limit=6):
    return await _all(database, "SELECT m.id,m.target_id,m.arrive_at,m.state,m.result,k.name AS target_name FROM troop_marches m LEFT JOIN kingdoms k ON k.user_id=m.target_id WHERE m.user_id=? ORDER BY m.id DESC LIMIT ?", (uid, limit))


async def recent_battles(database, uid, limit=8):
    return await _all(database, "SELECT id,attacker_id,defender_id,kind,result,ended_at FROM battles WHERE attacker_id=? OR defender_id=? ORDER BY id DESC LIMIT ?", (uid, uid, limit))


async def battle_report(database, uid, battle_id):
    """Trả về (path ảnh, tiêu đề) cho một trận; None nếu không tồn tại/không thuộc người chơi."""
    from .rendering.battle_renderer import render_battle_report
    r = await _one(database, "SELECT * FROM battles WHERE id=? AND (attacker_id=? OR defender_id=?)", (battle_id, uid, uid))
    if not r:
        return None

    def troop_total(raw):
        try:
            value = json.loads(raw)
            if isinstance(value, list):
                return sum(int(x.get("quantity", 0)) for x in value)
            if isinstance(value, dict):
                return sum(int(x) for x in value.values() if isinstance(x, (int, float)))
        except Exception:
            pass
        return 0

    ids = [r["attacker_id"], r["defender_id"] or r["attacker_id"]]
    names = {k["user_id"]: f"{k['emblem']} {k['name']}" for k in await _all(database, "SELECT user_id,name,emblem FROM kingdoms WHERE user_id IN (?,?)", tuple(ids))}
    attacker = names.get(r["attacker_id"], f"Đế chế {r['attacker_id']}")
    defender = "Lũ cướp" if r["kind"] == "npc" else names.get(r["defender_id"], f"Đế chế {r['defender_id']}")
    a_start, a_end = troop_total(r["attacker_start"]), troop_total(r["attacker_end"])
    d_start, d_end = troop_total(r["defender_start"]), troop_total(r["defender_end"])
    result = r["result"]
    if r["defender_id"] == uid:
        attacker, defender = defender, attacker
        a_start, d_start = d_start, a_start
        a_end, d_end = d_end, a_end
        result = "victory" if r["result"] == "defeat" else "defeat" if r["result"] == "victory" else r["result"]
    reward = json.loads(r["reward"])
    path = render_battle_report(attacker, defender, result, a_start, d_start, a_end, d_end, reward, max(0, r["ended_at"] - r["started_at"]))
    return path, result
