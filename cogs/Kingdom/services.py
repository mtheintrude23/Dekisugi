from .database import db
from .constants import STARTING_RESOURCES, BUILDINGS, UNITS
from .utils import now_ts
from .systems.construction import finish_construction
from .systems.research import finish_research
from .systems.quests import sync_quests
import random
class KingdomService:
    def __init__(self,database=db):self.database=database
    async def initialize(self):await self.database.initialize()
    async def create_kingdom(self,user_id,name):
        name=name.strip()
        if not 2<=len(name)<=32:return False,"Tên đế chế phải từ 2 đến 32 ký tự."
        now=now_ts()
        emblem=random.choice(["🦁","🐉","🦅","🐺","🦊","🦌","🐻"])
        flag_color=random.choice(["#b83b3b","#3569a8","#32836a","#8c5ab5","#c28a32"])
        terrain=random.choice(["plains","forest","mountain","coast"])
        direction=random.choice(["economy","military","technology","exploration"])
        starting=dict(STARTING_RESOURCES)
        bonuses={"economy":{"gold":300,"wood":100,"food":150},"military":{"gold":100,"iron":20},"technology":{"research":30,"gems":2},"exploration":{"gold":150,"gems":5}}
        for key,value in bonuses[direction].items(): starting[key]+=value
        async with self.database.lock:
            async with await self.database.connect() as conn:
                await conn.execute("BEGIN IMMEDIATE")
                cur=await conn.execute("SELECT 1 FROM kingdoms WHERE user_id=?",(user_id,))
                if await cur.fetchone():await conn.rollback();return False,"Mỗi người chỉ được sở hữu một đế chế."
                await conn.execute("INSERT INTO kingdoms(user_id,name,emblem,flag_color,terrain,direction,created_at,last_tick) VALUES(?,?,?,?,?,?,?,?)",(user_id,name,emblem,flag_color,terrain,direction,now,now))
                for kind,amount in starting.items():await conn.execute("INSERT INTO resources(user_id,kind,amount) VALUES(?,?,?)",(user_id,kind,amount))
                positions = {"citadel":(0,0),"house":(-1,0),"farm":(1,0),"lumber_mill":(0,1),"quarry":(0,-1),"warehouse":(-1,-1),"barracks":(1,1)}
                for kind, (bx, by) in positions.items():
                    await conn.execute("INSERT INTO buildings(user_id,kind,level,x,y,created_at,updated_at) VALUES(?,?,1,?,?,?,?)",(user_id,kind,bx,by,now,now))
                for kind in UNITS:await conn.execute("INSERT INTO army_units(user_id,kind,quantity) VALUES(?,?,0)",(user_id,kind))
                await conn.execute("UPDATE army_units SET quantity=? WHERE user_id=? AND kind='infantry'",(25 if direction=="military" else 20,user_id))
                for x in range(-3,4):
                    for y in range(-3,4):
                        tile_terrain=terrain if (x,y)==(0,0) else "plains"
                        if (x,y)!=(0,0) and (x*7+y*3)%11==0:tile_terrain="forest"
                        elif (x,y)!=(0,0) and (x*5-y*2)%17==0:tile_terrain="mountain"
                        resource="wood" if tile_terrain=="forest" else "stone" if tile_terrain=="mountain" else None
                        explored=1 if abs(x)<=1 and abs(y)<=1 else 0
                        await conn.execute("INSERT INTO territories(user_id,x,y,terrain,explored,resource) VALUES(?,?,?,?,?,?)",(user_id,x,y,tile_terrain,explored,resource))
                await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,0)",(user_id,"collect"))
                await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,0)",(user_id,"build"))
                await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,0)",(user_id,"recruit"))
                await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)",(user_id,"create",name,now))
                await conn.execute("INSERT OR IGNORE INTO achievements(user_id,achievement_id,unlocked_at) VALUES(?,?,?)",(user_id,"first_kingdom",now))
                await conn.commit()
        await sync_quests(self.database,user_id)
        direction_names={"economy":"Kinh tế","military":"Quân sự","technology":"Công nghệ","exploration":"Thám hiểm"}
        terrain_names={"plains":"Đồng bằng","forest":"Rừng","mountain":"Núi","coast":"Ven biển"}
        return True, f"🏰 Đế chế **{name}** đã thành lập!\nBiểu tượng: {emblem} · Màu cờ: `{flag_color}` · Địa hình: **{terrain_names[terrain]}** · Định hướng: **{direction_names[direction]}**.\nBạn nhận Thành chính cấp 1, **Nông trại cấp 1** (đã có thể sản xuất lương thực), tài nguyên khởi đầu và {'25' if direction=='military' else '20'} bộ binh. Chợ NPC có hàng sẵn và làm mới mỗi 5 phút sau khi bạn xây Chợ."
    async def get_kingdom(self,user_id):
        await self.tick(user_id)
        async with await self.database.connect() as conn:
            cur=await conn.execute("SELECT * FROM kingdoms WHERE user_id=?",(user_id,));r=await cur.fetchone()
            return dict(r) if r else None
    async def get_resources(self,user_id):
        async with await self.database.connect() as conn:
            cur=await conn.execute("SELECT kind,amount FROM resources WHERE user_id=?",(user_id,))
            return {r["kind"]:r["amount"] for r in await cur.fetchall()}
    async def get_buildings(self,user_id):
        async with await self.database.connect() as conn:
            cur=await conn.execute("SELECT kind,level,x,y FROM buildings WHERE user_id=?",(user_id,))
            return [dict(r) for r in await cur.fetchall()]
    async def get_army(self,user_id):
        async with await self.database.connect() as conn:
            cur=await conn.execute("SELECT kind,quantity FROM army_units WHERE user_id=?",(user_id,))
            return {r["kind"]:r["quantity"] for r in await cur.fetchall()}
    async def get_map(self,user_id):
        async with await self.database.connect() as conn:
            cur=await conn.execute("SELECT x,y,terrain,explored,resource FROM territories WHERE user_id=? ORDER BY y,x",(user_id,))
            return [dict(r) for r in await cur.fetchall()]
    async def tick(self,user_id):
        await finish_construction(self.database,user_id)
        await finish_research(self.database,user_id)
    async def recruit(self,user_id,kind,quantity):
        if kind not in UNITS:return False,"Loại quân không hợp lệ."
        if quantity<1 or quantity>500:return False,"Số lượng phải từ 1 đến 500."
        spec=UNITS[kind];now=now_ts()
        async with self.database.lock:
            async with await self.database.connect() as conn:
                await conn.execute("BEGIN IMMEDIATE")
                cur=await conn.execute("SELECT level FROM buildings WHERE user_id=? AND kind=?",(user_id,spec["building"]))
                b=await cur.fetchone()
                if not b:await conn.rollback();return False,f"Cần xây {BUILDINGS[spec['building']]['name']} trước."
                cur=await conn.execute("SELECT kind,amount FROM resources WHERE user_id=?",(user_id,));res={r["kind"]:r["amount"] for r in await cur.fetchall()}
                for resource,amount in spec["cost"].items():
                    if res.get(resource,0)<amount*quantity:await conn.rollback();return False,f"Không đủ {resource}; cần {amount*quantity}."
                for resource,amount in spec["cost"].items():await conn.execute("UPDATE resources SET amount=amount-? WHERE user_id=? AND kind=?",(amount*quantity,user_id,resource))
                await conn.execute("INSERT INTO army_units(user_id,kind,quantity) VALUES(?,?,?) ON CONFLICT(user_id,kind) DO UPDATE SET quantity=quantity+excluded.quantity",(user_id,kind,quantity))
                await conn.execute("INSERT INTO quest_progress(user_id,kind,amount) VALUES(?,?,?) ON CONFLICT(user_id,kind) DO UPDATE SET amount=amount+excluded.amount",(user_id,"recruit",quantity))
                await conn.execute("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)",(user_id,"recruit",f"{kind}:{quantity}",now))
                await conn.commit()
        return True,f"Đã huấn luyện {quantity} {spec['name']}."
