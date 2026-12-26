from ..constants import RESOURCES
from ..utils import now_ts
async def create_order(database,seller_id,resource,quantity,price_each):
    if resource not in RESOURCES:return False,"Tài nguyên không hợp lệ."
    if quantity<1 or quantity>1000000 or price_each<1 or price_each>1000000:return False,"Số lượng/giá không hợp lệ (số lượng ≤ 1.000.000, giá ≤ 1.000.000 vàng/đơn vị)."
    now=now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT level FROM buildings WHERE user_id=? AND kind='market'",(seller_id,));market=await cur.fetchone()
            if not market or market["level"]<1: await conn.rollback();return False,"Cần xây Chợ trước khi đăng bán."
            cur=await conn.execute("SELECT amount FROM resources WHERE user_id=? AND kind=?",(seller_id,resource));r=await cur.fetchone()
            if not r or r["amount"]<quantity:await conn.rollback();return False,"Không đủ tài nguyên để ký gửi."
            await conn.execute("UPDATE resources SET amount=amount-? WHERE user_id=? AND kind=?",(quantity,seller_id,resource))
            await conn.execute("INSERT INTO market_orders(seller_id,resource,quantity,remaining,price_each,created_at) VALUES(?,?,?,?,?,?)",(seller_id,resource,quantity,quantity,price_each,now))
            await conn.commit()
    return True,"Đã đăng bán; tài nguyên được ký gửi an toàn."
async def buy_order(database,buyer_id,order_id,quantity):
    if quantity<1 or quantity>1000000:return False,"Số lượng phải từ 1 đến 1.000.000."
    now=now_ts()
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT level FROM buildings WHERE user_id=? AND kind='market'",(buyer_id,));market=await cur.fetchone()
            if not market or market["level"]<1: await conn.rollback();return False,"Cần xây Chợ trước khi mua tài nguyên."
            cur=await conn.execute("SELECT * FROM market_orders WHERE id=? AND state='open'",(order_id,));o=await cur.fetchone()
            if not o or o["seller_id"]==buyer_id:await conn.rollback();return False,"Đơn hàng không tồn tại hoặc không thể tự mua."
            if quantity>o["remaining"]:await conn.rollback();return False,"Số lượng còn lại không đủ."
            total=quantity*o["price_each"]
            cur=await conn.execute("SELECT amount FROM resources WHERE user_id=? AND kind='gold'",(buyer_id,));g=await cur.fetchone()
            if not g or g["amount"]<total:await conn.rollback();return False,f"Không đủ vàng; cần {total}."
            await conn.execute("UPDATE resources SET amount=amount-? WHERE user_id=? AND kind='gold'",(total,buyer_id))
            await conn.execute("INSERT INTO resources(user_id,kind,amount) VALUES(?,?,?) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+excluded.amount",(buyer_id,o["resource"],quantity))
            cur=await conn.execute("SELECT level FROM technologies WHERE user_id=? AND kind='trade'",(o["seller_id"],)); trade=await cur.fetchone()
            fee_rate=max(0.0,0.05-(int(trade["level"])*0.02 if trade else 0))
            fee=int(total*fee_rate)
            await conn.execute("UPDATE resources SET amount=amount+? WHERE user_id=? AND kind='gold'",(total-fee,o["seller_id"]))
            remain=o["remaining"]-quantity
            await conn.execute("UPDATE market_orders SET remaining=?,state=? WHERE id=?",(remain,"filled" if remain==0 else "open",order_id))
            await conn.execute("INSERT INTO transactions(order_id,buyer_id,seller_id,resource,quantity,price_each,created_at) VALUES(?,?,?,?,?,?,?)",(order_id,buyer_id,o["seller_id"],o["resource"],quantity,o["price_each"],now))
            await conn.commit()
    return True,f"Giao dịch thành công: nhận {quantity} {o['resource']} với giá {total} vàng (phí người bán {fee} vàng; công nghệ Thương mại giảm phí)."
async def cancel_order(database,user_id,order_id):
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur=await conn.execute("SELECT * FROM market_orders WHERE id=? AND seller_id=? AND state='open'",(order_id,user_id));o=await cur.fetchone()
            if not o:await conn.rollback();return False,"Không tìm thấy đơn đang mở của bạn."
            await conn.execute("UPDATE resources SET amount=amount+? WHERE user_id=? AND kind=?",(o["remaining"],user_id,o["resource"]))
            await conn.execute("UPDATE market_orders SET state='cancelled' WHERE id=?",(order_id,))
            await conn.commit()
    return True,"Đã hủy đơn và hoàn lại tài nguyên chưa bán."


# NPC market inventory rotates globally every five minutes.
NPC_STOCK = {
    "wood": ("Gỗ", 5, 12, 8, 35),
    "stone": ("Đá", 4, 10, 10, 30),
    "food": ("Lương thực", 10, 25, 4, 15),
    "iron": ("Sắt", 2, 6, 28, 60),
}

async def refresh_market_stock(database, now=None):
    now = now_ts() if now is None else int(now)
    slot = now // 300
    refresh_at = (slot + 1) * 300
    import random
    rng = random.Random(slot)
    async with database.lock:
        async with await database.connect() as conn:
            cur = await conn.execute("SELECT MIN(refresh_at) AS refresh_at FROM market_stock")
            row = await cur.fetchone()
            if row and row["refresh_at"] is not None and int(row["refresh_at"]) == refresh_at:
                return refresh_at
            await conn.execute("BEGIN IMMEDIATE")
            for resource, (_, min_qty, max_qty, min_price, max_price) in NPC_STOCK.items():
                quantity = rng.randint(min_qty, max_qty) * 100
                price = rng.randint(min_price, max_price)
                await conn.execute("INSERT INTO market_stock(resource,quantity,price_each,refresh_at) VALUES(?,?,?,?) ON CONFLICT(resource) DO UPDATE SET quantity=excluded.quantity,price_each=excluded.price_each,refresh_at=excluded.refresh_at", (resource, quantity, price, refresh_at))
            await conn.commit()
    return refresh_at

async def get_market_stock(database):
    refresh_at = await refresh_market_stock(database)
    async with await database.connect() as conn:
        cur = await conn.execute("SELECT resource,quantity,price_each FROM market_stock ORDER BY CASE resource WHEN 'food' THEN 1 WHEN 'wood' THEN 2 WHEN 'stone' THEN 3 ELSE 4 END")
        rows = await cur.fetchall()
    return [dict(r) for r in rows], refresh_at

async def buy_market_stock(database, buyer_id, resource, quantity):
    if resource not in NPC_STOCK:
        return False, "Mặt hàng không hợp lệ. Có thể mua: food, wood, stone, iron."
    if quantity < 1 or quantity > 100000:
        return False, "Số lượng phải từ 1 đến 100.000."
    await refresh_market_stock(database)
    async with database.lock:
        async with await database.connect() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cur = await conn.execute("SELECT level FROM buildings WHERE user_id=? AND kind='market'", (buyer_id,))
            market = await cur.fetchone()
            if not market or market["level"] < 1:
                await conn.rollback()
                return False, "Cần xây Chợ trước khi mua hàng."
            cur = await conn.execute("SELECT quantity,price_each FROM market_stock WHERE resource=?", (resource,))
            item = await cur.fetchone()
            if not item or int(item["quantity"]) < quantity:
                await conn.rollback()
                return False, "Chợ không đủ hàng trong đợt này; stock sẽ làm mới mỗi 5 phút."
            total = int(item["price_each"]) * quantity
            cur = await conn.execute("SELECT amount FROM resources WHERE user_id=? AND kind='gold'", (buyer_id,))
            gold = await cur.fetchone()
            if not gold or int(gold["amount"]) < total:
                await conn.rollback()
                return False, f"Không đủ vàng; cần {total:,} vàng."
            await conn.execute("UPDATE resources SET amount=amount-? WHERE user_id=? AND kind='gold'", (total, buyer_id))
            await conn.execute("UPDATE resources SET amount=amount+? WHERE user_id=? AND kind=?", (quantity, buyer_id, resource))
            await conn.execute("UPDATE market_stock SET quantity=quantity-? WHERE resource=?", (quantity, resource))
            await conn.execute("INSERT INTO transactions(order_id,buyer_id,seller_id,resource,quantity,price_each,created_at) VALUES(NULL,?,?,?, ?,?,?)", (buyer_id, 0, resource, quantity, int(item["price_each"]), now_ts()))
            await conn.commit()
    return True, f"Đã mua {quantity:,} {NPC_STOCK[resource][0]} với giá {total:,} vàng."
