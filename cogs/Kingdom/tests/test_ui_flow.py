"""Kiểm thử giao diện nút bấm: dựng mọi trang, bấm nút thật, kiểm tra DB và giới hạn Components V2.

Chạy:  python -m unittest discover -s Kingdom/tests -v   (từ thư mục chứa `Kingdom/`)
"""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fakes  # noqa: E402
fakes.ensure()
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from Kingdom import database as dbmod  # noqa: E402
from Kingdom.services import KingdomService  # noqa: E402
from Kingdom.views import app as appmod  # noqa: E402
from Kingdom.views.pages import REGISTRY  # noqa: E402
from Kingdom import queries as q  # noqa: E402
import discord  # noqa: E402

OWNER, ALICE, BOB = 111, 222, 333


class User:
    def __init__(self, id):
        self.id = id


class Resp:
    def __init__(self):
        self.done, self.modal = False, None

    def is_done(self):
        return self.done

    async def defer(self, **kw):
        self.done = True

    async def send_message(self, content=None, **kw):
        self.done = True
        self.denied = content

    async def send_modal(self, modal):
        self.done = True
        self.modal = modal


class Inter:
    def __init__(self, uid):
        self.user, self.response = User(uid), Resp()
        self.views = []

    async def edit_original_response(self, view=None, attachments=None, **kw):
        self.views.append(view.validate())


class Bot:
    async def is_owner(self, user):
        return user.id == OWNER

    def get_user(self, uid):
        return User(uid)


def find(app, label=None, placeholder=None, kind=None):
    for it in app.walk_children():
        if label is not None and isinstance(it, discord.ui.Button) and it.label and label in it.label:
            return it
        if placeholder is not None and isinstance(it, (discord.ui.Select, discord.ui.UserSelect)) and it.placeholder and placeholder in it.placeholder:
            return it
    raise AssertionError(f"không thấy {label or placeholder!r}; trang={app.page}")


def texts(app):
    return "\n".join(i.content for i in app.walk_children() if isinstance(i, discord.ui.TextDisplay))


class Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        dbmod.DB_PATH = Path(self.tmp.name) / "k.db"
        dbmod.DATA_DIR = Path(self.tmp.name)
        self.db = dbmod.Database()
        self.game = KingdomService(self.db)
        await self.game.initialize()
        self.bot = Bot()

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def new_app(self, uid=ALICE, create=True, name="Test Empire"):
        if create:
            ok, msg = await self.game.create_kingdom(uid, name)
            self.assertTrue(ok, msg)
        app = appmod.KingdomApp(self.bot, self.game, uid)
        await app.build()
        return app

    async def click(self, app, label=None, placeholder=None, value=None, uid=None):
        item = find(app, label, placeholder)
        inter = Inter(uid or app.owner_id)
        if value is not None:
            item.values = [value]
        await item.callback(inter)
        return inter

    async def give(self, uid, **res):
        async with await self.db.connect() as c:
            for k, v in res.items():
                await c.execute("UPDATE resources SET amount=amount+? WHERE user_id=? AND kind=?", (v, uid, k))
            await c.commit()

    async def grant_building(self, uid, kind, level=1):
        async with await self.db.connect() as c:
            await c.execute("INSERT OR REPLACE INTO buildings(user_id,kind,level,x,y,created_at,updated_at) VALUES(?,?,?,5,5,0,0)", (uid, kind, level))
            await c.commit()


class TestFlows(Base):
    async def test_welcome_and_create(self):
        app = await self.new_app(create=False)
        self.assertEqual(app.page, "home")
        self.assertIn("Chào mừng", texts(app))
        inter = await self.click(app, "Dùng tên này")
        self.assertIsNotNone(await q.kingdom_brief(self.db, ALICE))
        self.assertEqual(app.page, "home")
        self.assertIn("thành lập", texts(app))
        self.assertTrue(inter.views)

    async def test_owner_lock(self):
        app = await self.new_app()
        inter = await self.click(app, "Xây dựng", uid=BOB)
        self.assertTrue(hasattr(inter.response, "denied"))
        self.assertEqual(app.page, "home")

    async def test_every_page_renders_within_limits(self):
        app = await self.new_app()
        await self.give(ALICE, gold=50000, wood=20000, stone=20000, iron=2000, food=5000, research=500)
        for b in ("market", "academy", "blacksmith", "stables", "archery_range"):
            await self.grant_building(ALICE, b)
        await self.game.create_kingdom(BOB, "Rival")
        states = {"build": [{"cat": c} for c in ("economy", "military", "technology", "special")],
                  "building": [{"kind": k, "cat": "economy"} for k in ("farm", "citadel", "wonder", "market")],
                  "tech": [{"kind": "agriculture"}, {"kind": "naval"}],
                  "recruit": [{"unit": u} for u in ("infantry", "scout", "siege")],
                  "equip": [{"unit": "infantry"}],
                  "march_target": [{"target": BOB}],
                  "market_npc": [{"good": g} for g in ("food", "iron")],
                  "relations": [{"target": BOB}],
                  "admin": [{}]}
        for page in REGISTRY:
            if page in ("battle_report", "alliance_transfer", "confirm", "welcome"):
                continue
            for st in states.get(page, [{}]):
                await app.go(Inter(ALICE), page, **st)
                self.assertTrue(texts(app), page)

    async def test_build_flow(self):
        app = await self.new_app()
        await self.click(app, "Xây dựng")
        self.assertEqual(app.page, "build")
        await self.click(app, placeholder="Chọn công trình", value="farm")
        self.assertEqual(app.page, "building")
        await self.click(app, "Nâng cấp")
        self.assertIn("Đã bắt đầu xây", texts(app))
        self.assertEqual(app.page, "build")
        self.assertIsNotNone(await q.active_construction(self.db, ALICE))
        # đang xây -> nút phải bị khóa
        await self.click(app, placeholder="Chọn công trình", value="house")
        self.assertTrue(find(app, "Nâng cấp").disabled or find(app, "Xây dựng").disabled)

    async def test_recruit_equip_and_raid(self):
        app = await self.new_app()
        await self.click(app, "Quân đội")
        await self.click(app, "Huấn luyện")
        await self.click(app, placeholder="Chọn loại quân", value="scout")
        await self.click(app, "×10")
        self.assertEqual((await self.game.get_army(ALICE))["scout"], 10)
        self.assertIn("Đã huấn luyện", texts(app))
        await self.click(app, "Tối đa")
        self.assertGreater((await self.game.get_army(ALICE))["scout"], 10)
        # trang bị cần Lò rèn -> nút bị khóa
        await self.click(app, "Quay lại")
        await self.click(app, "Trang bị")
        self.assertTrue(find(app, "Nâng cấp trang bị").disabled)
        await self.click(app, "Quay lại")
        await self.click(app, "Đột kích")
        self.assertIn("Chiến thắng" if "Chiến thắng" in texts(app) else "Thất bại", texts(app))
        await self.click(app, "Báo cáo")
        self.assertEqual(app.page, "battles")
        await self.click(app, placeholder="Xem báo cáo", value=str((await q.recent_battles(self.db, ALICE))[0]["id"]))
        self.assertEqual(app.page, "battle_report")

    async def test_collect_and_explore(self):
        app = await self.new_app()
        async with await self.db.connect() as c:
            await c.execute("UPDATE kingdoms SET last_tick=last_tick-7200 WHERE user_id=?", (ALICE,))
            await c.commit()
        await app.go(Inter(ALICE), "home")
        self.assertIn("Sẵn sàng thu hoạch", texts(app))
        await self.click(app, "Thu hoạch")
        self.assertIn("Đã thu hoạch", texts(app))
        # khám phá khi chưa có trinh sát -> báo lỗi rõ ràng
        await self.click(app, "Khám phá")
        self.assertIn("Trinh sát", texts(app))
        await self.game.recruit(ALICE, "scout", 2)
        await app.go(Inter(ALICE), "map")
        await self.click(app, "Khám phá")
        self.assertIn("khám phá", texts(app).lower())

    async def test_research_flow(self):
        app = await self.new_app()
        await self.give(ALICE, gold=5000, wood=5000, stone=5000, research=500)
        await self.grant_building(ALICE, "academy")
        await self.click(app, "Nghiên cứu")
        await self.click(app, placeholder="Chọn công nghệ", value="agriculture")
        await self.click(app, "Bắt đầu nghiên cứu")
        self.assertIsNotNone(await q.active_research(self.db, ALICE))
        self.assertEqual(app.page, "research")

    async def test_market_flow(self):
        a = await self.new_app(ALICE)
        await self.game.create_kingdom(BOB, "Bob")
        b = await self.new_app(BOB, create=False)
        for u in (ALICE, BOB):
            await self.grant_building(u, "market")
        await self.give(ALICE, wood=2000)
        await self.give(BOB, gold=5000)
        # NPC
        await self.click(a, "Chợ")
        await self.click(a, "Mua hàng NPC")
        await self.click(a, "×10")
        self.assertIn("Đã mua", texts(a))
        # bán
        await self.click(a, "Quay lại")
        await self.click(a, "Đăng bán")
        self.assertTrue(find(a, "Đăng bán").disabled)
        await self.click(a, placeholder="① Chọn tài nguyên", value="wood")
        await self.click(a, placeholder="② Chọn số lượng", value="500")
        await self.click(a, placeholder="③ Chọn giá", value="10")
        await self.click(a, "Đăng bán")
        self.assertEqual(a.page, "market_mine")
        orders = await q.open_orders(self.db)
        self.assertEqual((orders[0]["remaining"], orders[0]["price_each"]), (500, 10))
        # Bob mua
        await b.go(Inter(BOB), "market_p2p")
        await self.click(b, placeholder="Chọn đơn hàng", value=str(orders[0]["id"]))
        await self.click(b, "×100")
        self.assertEqual((await self.game.get_resources(BOB))["wood"], 700 + 100)
        # Alice hủy phần còn lại
        await a.go(Inter(ALICE), "market_mine")
        await self.click(a, placeholder="Chọn đơn để hủy", value=str(orders[0]["id"]))
        self.assertEqual(await q.open_orders(self.db), [])
        await a.go(Inter(ALICE), "market_history")
        self.assertIn("Bán", texts(a))

    async def test_diplomacy_flow(self):
        a = await self.new_app(ALICE)
        await self.game.create_kingdom(BOB, "Bob")
        b = await self.new_app(BOB, create=False)
        await self.click(a, "Ngoại giao")
        await self.click(a, "Lập với tên ngẫu nhiên")
        ov = await q.alliance_overview(self.db, ALICE)
        self.assertIsNotNone(ov["alliance"])
        sel = find(a, placeholder="Mời người chơi")
        sel.values = [User(BOB)]
        await sel.callback(Inter(ALICE))
        self.assertIn("lời mời", texts(a).lower())
        await b.go(Inter(BOB), "diplomacy")
        await self.click(b, "Chấp nhận")
        self.assertIsNotNone((await q.alliance_overview(self.db, BOB))["alliance"])
        # Bob rời (có xác nhận)
        await self.click(b, "Rời liên minh")
        self.assertEqual(b.page, "confirm")
        await self.click(b, "Xác nhận")
        self.assertIsNone((await q.alliance_overview(self.db, BOB))["alliance"])
        # quan hệ
        await a.go(Inter(ALICE), "relations", target=BOB)
        await self.click(a, "Hòa bình")
        self.assertEqual((await q.relation_between(self.db, ALICE, BOB))[0], "peace")
        await self.click(a, "Tuyên chiến")
        self.assertEqual((await q.relation_between(self.db, ALICE, BOB))[0], "war")

    async def test_quests_events(self):
        app = await self.new_app()
        await self.click(app, "Nhiệm vụ")
        self.assertTrue(find(app, "Nhận tất cả").disabled)
        async with await self.db.connect() as c:
            await c.execute("UPDATE quest_progress SET amount=5 WHERE user_id=? AND kind='collect'", (ALICE,))
            await c.commit()
        await app.go(Inter(ALICE), "quests")
        await self.click(app, "Nhận tất cả")
        self.assertIn("Đã nhận thưởng", texts(app))
        await app.go(Inter(ALICE), "events")
        await app.go(Inter(ALICE), "ranking")
        await app.go(Inter(ALICE), "profile")

    async def test_admin_panel(self):
        await self.game.create_kingdom(OWNER, "Owner")
        await self.game.create_kingdom(BOB, "Bob")
        app = await self.new_app(OWNER, create=False)
        self.assertIn("Quản trị", " ".join(b.label or "" for b in app.walk_children() if isinstance(b, discord.ui.Button)))
        await self.click(app, "Quản trị")
        sel = find(app, placeholder="Chọn người chơi")
        sel.values = [User(BOB)]
        await sel.callback(Inter(OWNER))
        before = (await self.game.get_resources(BOB))["gold"]
        await self.click(app, "+1.000")
        self.assertEqual((await self.game.get_resources(BOB))["gold"], before + 1000)
        await self.click(app, "Cấp +1")
        self.assertEqual((await q.kingdom_brief(self.db, BOB))["level"], 2)
        await self.click(app, "Xóa đế chế")
        await self.click(app, "Xác nhận")
        self.assertIsNone(await q.kingdom_brief(self.db, BOB))
        # người chơi thường không thấy nút Quản trị và không vào được trang admin
        normal = await self.new_app(ALICE)
        self.assertNotIn("Quản trị", " ".join(b.label or "" for b in normal.walk_children() if isinstance(b, discord.ui.Button)))
        await normal.go(Inter(ALICE), "admin")
        self.assertEqual(normal.page, "admin")
        self.assertNotIn("Chọn người chơi", " ".join(i.placeholder or "" for i in normal.walk_children() if isinstance(i, discord.ui.UserSelect)))


if __name__ == "__main__":
    unittest.main()
