import discord
import asyncio
import json
import random
import string
import aiosqlite
import os
from datetime import datetime, timedelta
from discord.ext import commands
from config import DRAW_INTERVAL_SECONDS, PRIZE_STRUCTURE, PRIZES, TICKET_PRICE, MAX_TICKETS_PER_PURCHASE
from wallet import Wallet

# ================= DATABASE =================
DB_PATH = "data/lottery.db"

# Thời gian mở bán mỗi kỳ (phút)
ROUND_DURATION_MINUTES = 7

class DB:
    def __init__(self):
        self.db = None

    async def connect(self):
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        self.db = await aiosqlite.connect(DB_PATH)
        self.db.row_factory = aiosqlite.Row
        await self.db.execute("PRAGMA journal_mode=WAL;")
        await self.db.execute("PRAGMA synchronous=NORMAL;")
        await self.init_db()

    async def init_db(self):
        await self.db.executescript("""
            CREATE TABLE IF NOT EXISTS lottery_rounds (
                round_id INTEGER PRIMARY KEY AUTOINCREMENT,
                status TEXT DEFAULT 'open',
                start_time TIMESTAMP, end_time TIMESTAMP,
                result_json TEXT, published_prize_index INTEGER DEFAULT 0,
                result_message_id INTEGER, channel_id INTEGER, completed_at TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER, round_id INTEGER, number TEXT,
                quantity INTEGER, total_cost INTEGER, purchased_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS winnings (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER, round_id INTEGER,
                prize_key TEXT, winning_number TEXT, reward INTEGER, paid INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS settings (
                guild_id INTEGER PRIMARY KEY, result_channel_id INTEGER
            );
        """)
        await self.db.commit()
        await self._migrate()

    async def _migrate(self):
        """Tự thêm cột mới vào bảng lottery_rounds nếu DB cũ (tạo từ bản trước khi có
        các cột này) đang thiếu — tránh lỗi 'no such column' làm crash âm thầm lúc quay số
        (đây chính là lý do kênh gửi kết quả bị 'không lưu')."""
        async with self.db.execute("PRAGMA table_info(lottery_rounds)") as c:
            existing_cols = {row[1] for row in await c.fetchall()}

        required_cols = {
            "result_json": "TEXT",
            "published_prize_index": "INTEGER DEFAULT 0",
            "result_message_id": "INTEGER",
            "channel_id": "INTEGER",
            "completed_at": "TIMESTAMP",
        }

        for col, col_type in required_cols.items():
            if col not in existing_cols:
                await self.db.execute(f"ALTER TABLE lottery_rounds ADD COLUMN {col} {col_type}")
                print(f"[Soxo] Đã tự thêm cột '{col}' vào bảng lottery_rounds (nâng cấp DB cũ).")

        await self.db.commit()

    async def execute(self, query, params=()):
        c = await self.db.execute(query, params)
        await self.db.commit()
        return c

    async def fetchone(self, query, params=()):
        async with self.db.execute(query, params) as c:
            return await c.fetchone()

    async def fetchall(self, query, params=()):
        async with self.db.execute(query, params) as c:
            return await c.fetchall()

db = DB()

# ================= SERVICES =================
def generate_results():
    results = {}
    for prize in PRIZE_STRUCTURE:
        key, count, digits = prize["key"], prize["count"], prize["digits"]
        results[key] = [''.join(random.choices(string.digits, k=digits)) for _ in range(count)]
    return results

def check_ticket(ticket_number: str, results: dict):
    wins = []
    for prize in PRIZE_STRUCTURE:
        key, digits = prize["key"], prize["digits"]
        suffix = ticket_number[-digits:]
        for num in results.get(key, []):
            if suffix == num:
                wins.append({"prize_key": key, "winning_number": num, "reward": PRIZES.get(key, 0)})
    unique_wins = {f"{w['prize_key']}_{w['winning_number']}": w for w in wins}.values()
    return list(unique_wins)

# ================= UI =================
class CustomTicketModal(discord.ui.Modal, title="MUA VÉ THEO SỐ RIÊNG"):
    def __init__(self, round_id: int):
        super().__init__()
        self.round_id = round_id
        self.add_item(discord.ui.TextInput(
            label="Nhập 6 số vé của bạn", 
            placeholder="VD: 673654", 
            min_length=6, 
            max_length=6
        ))
        self.add_item(discord.ui.TextInput(
            label=f"Số lượng (1 - {MAX_TICKETS_PER_PURCHASE})", 
            placeholder=f"Tối đa {MAX_TICKETS_PER_PURCHASE} vé (VD: 20)", 
            min_length=1, 
            max_length=2
        ))

    async def on_submit(self, interaction: discord.Interaction):
        number_str = self.children[0].value
        qty_str = self.children[1].value

        if not number_str.isdigit() or not qty_str.isdigit():
            return await interaction.response.send_message("Số vé và số lượng phải là chữ số!", ephemeral=True)
        
        qty = int(qty_str)
        if qty <= 0 or qty > MAX_TICKETS_PER_PURCHASE:
            return await interaction.response.send_message(f"Số lượng phải từ 1 đến {MAX_TICKETS_PER_PURCHASE}!", ephemeral=True)

        total_cost = qty * TICKET_PRICE
        if not await Wallet.take(interaction.user.id, total_cost, f"Mua {qty} vé số {number_str}"):
            return await interaction.response.send_message(f"Bạn không đủ ZenCash! Cần {total_cost:,} ZenCash.", ephemeral=True)

        await db.execute(
            "INSERT INTO tickets (user_id, round_id, number, quantity, total_cost) VALUES (?, ?, ?, ?, ?)",
            (interaction.user.id, self.round_id, number_str, qty, total_cost)
        )
        await interaction.response.send_message(
            f"✅ Mua thành công {qty} vé số `{number_str}` với giá {total_cost:,} ZenCash.",
            ephemeral=True
        )

class RandomTicketSelect(discord.ui.Select):
    def __init__(self, round_id: int):
        self.round_id = round_id
        options = []
        generated = set()
        while len(generated) < 20:
            generated.add(''.join(random.choices(string.digits, k=6)))
        
        for num in generated:
            options.append(discord.SelectOption(label=f"Vé số: {num}", value=num, description="100,000 ZenCash / vé"))
            
        super().__init__(
            placeholder="🎁 Tích chọn 1-20 vé random bạn muốn mua...",
            min_values=1, 
            max_values=20, 
            options=options
        )

    async def callback(self, interaction: discord.Interaction):
        selected_nums = self.values
        qty = len(selected_nums)
        total_cost = qty * TICKET_PRICE
        
        if not await Wallet.take(interaction.user.id, total_cost, f"Mua {qty} vé random"):
            return await interaction.response.send_message(f"Bạn không đủ ZenCash! Cần {total_cost:,} ZenCash.", ephemeral=True)

        for num in selected_nums:
            await db.execute(
                "INSERT INTO tickets (user_id, round_id, number, quantity, total_cost) VALUES (?, ?, ?, ?, ?)",
                (interaction.user.id, self.round_id, num, 1, TICKET_PRICE)
            )

        nums_text = ", ".join(f"`{n}`" for n in selected_nums)
        await interaction.response.send_message(
            f"✅ Mua thành công {qty} vé random với giá {total_cost:,} ZenCash.\nSố vé: {nums_text}",
            ephemeral=True
        )

class PurchaseMenuView(discord.ui.View):
    def __init__(self, round_id: int):
        super().__init__(timeout=60)
        self.add_item(RandomTicketSelect(round_id))
        
        custom_btn = discord.ui.Button(label="Tự nhập số (mua x20 tờ)", emoji="📝", style=discord.ButtonStyle.primary, custom_id="custom_ticket_btn")
        async def custom_callback(interaction):
            await interaction.response.send_modal(CustomTicketModal(round_id))
        custom_btn.callback = custom_callback
        self.add_item(custom_btn)

class DashboardView(discord.ui.LayoutView):
    def __init__(self, round_id: int, end_time: datetime):
        super().__init__(timeout=None)
        self.round_id = round_id

        buy_btn = discord.ui.Button(label="Mua vé số", emoji="🎫", style=discord.ButtonStyle.primary, custom_id="buy_ticket")
        async def buy_callback(interaction):
            view = PurchaseMenuView(self.round_id)
            await interaction.response.send_message(
                "**Chọn cách mua vé:**\n- Tích chọn từ danh sách 20 vé random.\n- Hoặc bấm nút bên dưới để tự nhập số và số lượng (có thể mua x20 tờ cùng 1 số).",
                view=view, 
                ephemeral=True
            )
        buy_btn.callback = buy_callback

        tickets_btn = discord.ui.Button(label="Vé đã mua", emoji="📋", style=discord.ButtonStyle.secondary, custom_id="my_tickets")
        async def tickets_callback(interaction):
            rows = await db.fetchall("SELECT number, quantity, total_cost FROM tickets WHERE user_id = ? AND round_id = ?", (interaction.user.id, self.round_id))
            if not rows:
                return await interaction.response.send_message("Bạn chưa mua vé nào trong kỳ này.", ephemeral=True)
            text = "\n".join([f"Số: `{r['number']}` (x{r['quantity']}) | Tiền: {r['total_cost']:,}" for r in rows])
            await interaction.response.send_message(f"**VÉ CỦA BẠN (Kỳ #{self.round_id}):**\n{text}", ephemeral=True)
        tickets_btn.callback = tickets_callback

        rules_btn = discord.ui.Button(label="Thể lệ", emoji="📖", style=discord.ButtonStyle.success, custom_id="rules")
        async def rules_callback(interaction):
            await interaction.response.send_message(
                f"**THỂ LỆ XỔ SỐ MIỀN NAM**\n• Giá vé: 100,000 ZenCash/vé\n• Mở bán: {ROUND_DURATION_MINUTES} phút\n• Dò vé: So sánh số cuối.\n• Trúng nhận thưởng tự động!\n• Mua nhiều vé cùng số sẽ nhân thưởng theo số lượng.", ephemeral=True
            )
        rules_btn.callback = rules_callback

        container = discord.ui.Container(
            discord.ui.TextDisplay(content="# 🎫 XỔ SỐ KIẾN THIẾT MIỀN NAM"),
            discord.ui.Separator(),
            discord.ui.TextDisplay(
                content=f"**KỲ QUAY #{round_id:06d}**\n"
                        f"🎟️ Giá vé: `100.000 ZenCash`\n"
                        f"⏰ Thời gian mở bán: `{ROUND_DURATION_MINUTES} phút`\n"
                        f"📊 Trạng thái: `ĐANG MỞ BÁN`\n"
                        f"⏳ Kết thúc sau: {discord.utils.format_dt(end_time, style='R')}"
            ),
            discord.ui.Separator(),
            discord.ui.TextDisplay(content="**🎯 CHỌN CHỨC NĂNG**"),
            discord.ui.ActionRow(buy_btn, tickets_btn, rules_btn),
            accent_colour=discord.Color.purple()
        )
        self.add_item(container)

def build_result_container(round_id, results, published_index, completed):
    status_text = "✅ HOÀN TẤT" if completed else "🔴 ĐANG QUAY"
    color = discord.Color.green() if completed else discord.Color.red()
    
    children = [
        discord.ui.TextDisplay(content=f"# 🎰 KẾT QUẢ XỔ SỐ MIỀN NAM\nKỲ QUAY #{round_id:06d}\n`{status_text}`"),
        discord.ui.Separator()
    ]
    for i, prize in enumerate(PRIZE_STRUCTURE):
        key, name = prize["key"], prize["name"]
        if i <= published_index:
            nums = " · ".join([f"`{n}`" for n in results[key]])
            content = f"**{name}:** {nums}"
            if i == published_index and not completed:
                content += " ⬅️"
        else:
            content = f"**{name}:** `Đang chờ...`"
        children.append(discord.ui.TextDisplay(content=content))
    children.append(discord.ui.Separator())
    children.append(discord.ui.TextDisplay(content=f"-# Tiền thưởng Đặc biệt: {PRIZES['dac_biet']:,} ZenCash"))
    return discord.ui.Container(*children, accent_colour=color)

# ================= COG =================
class SoxoCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_ready(self):
        asyncio.create_task(self.restore_round())

    async def restore_round(self):
        await self.bot.wait_until_ready()
        await db.connect()
        row = await db.fetchone("SELECT round_id, status, end_time, result_json, published_prize_index, result_message_id, channel_id FROM lottery_rounds WHERE status IN ('open', 'drawing')")
        if row:
            if row["status"] == 'open':
                end_dt = datetime.fromisoformat(row["end_time"])
                remaining = (end_dt - datetime.now()).total_seconds()
                if remaining > ROUND_DURATION_MINUTES * 60:
                    end_dt = datetime.now() + timedelta(minutes=ROUND_DURATION_MINUTES)
                    await db.execute("UPDATE lottery_rounds SET end_time = ? WHERE round_id = ?", (end_dt, row["round_id"]))
                    remaining = ROUND_DURATION_MINUTES * 60
                asyncio.create_task(self.schedule_draw(row["round_id"], max(0, remaining)))
            elif row["status"] == 'drawing':
                asyncio.create_task(self.start_draw_process(row["round_id"], resume_index=row["published_prize_index"], msg_id=row["result_message_id"], chan_id=row["channel_id"]))
        else:
            await self.create_new_round()

    @commands.hybrid_command(name="veso", description="Bảng điều khiển Xổ Số")
    async def veso(self, ctx: commands.Context):
        row = await db.fetchone("SELECT round_id, end_time FROM lottery_rounds WHERE status = 'open' ORDER BY round_id DESC LIMIT 1")
        if not row:
            return await ctx.send("Hiện không có kỳ quay nào mở bán.", ephemeral=True)
            
        end_dt = datetime.fromisoformat(row["end_time"])

        view = DashboardView(row["round_id"], end_dt)
        await ctx.send(view=view)

    @commands.hybrid_command(name="lottery_channel", description="Set kênh xổ số")
    @commands.has_permissions(administrator=True)
    async def set_channel(self, ctx: commands.Context, channel: discord.TextChannel):
        await db.execute("INSERT OR REPLACE INTO settings (guild_id, result_channel_id) VALUES (?, ?)", (ctx.guild.id, channel.id))
        await ctx.send(f"✅ Đã set kênh kết quả: {channel.mention}", ephemeral=True)

    async def schedule_draw(self, round_id: int, delay: float):
        await asyncio.sleep(delay)
        await self.start_draw_process(round_id)

    async def start_draw_process(self, round_id: int, resume_index: int = 0, msg_id: int = None, chan_id: int = None):
        if chan_id is None:
            setting = await db.fetchone("SELECT result_channel_id FROM settings LIMIT 1")
            chan_id = setting["result_channel_id"] if setting else None
            await db.execute("UPDATE lottery_rounds SET channel_id = ? WHERE round_id = ?", (chan_id, round_id))

        channel = self.bot.get_channel(chan_id)
        if not channel: return

        if resume_index == 0:
            results = generate_results()
            await db.execute("UPDATE lottery_rounds SET status = 'drawing', result_json = ? WHERE round_id = ?", (json.dumps(results), round_id))
        else:
            row = await db.fetchone("SELECT result_json FROM lottery_rounds WHERE round_id = ?", (round_id,))
            results = json.loads(row["result_json"])

        if msg_id is None:
            container = build_result_container(round_id, results, 0, False)
            view = discord.ui.LayoutView(timeout=None)
            view.add_item(container)
            msg = await channel.send(view=view)
            await db.execute("UPDATE lottery_rounds SET result_message_id = ? WHERE round_id = ?", (msg.id, round_id))
        else:
            msg = await channel.fetch_message(msg_id)

        for i in range(resume_index, len(PRIZE_STRUCTURE)):
            await asyncio.sleep(DRAW_INTERVAL_SECONDS)
            completed = (i == len(PRIZE_STRUCTURE) - 1)
            view = discord.ui.LayoutView(timeout=None)
            view.add_item(build_result_container(round_id, results, i, completed))
            await msg.edit(view=view)
            await db.execute("UPDATE lottery_rounds SET published_prize_index = ? WHERE round_id = ?", (i + 1, round_id))

        # Dò vé, trả thưởng và gửi DM
        winners_data = await self.check_and_reward(round_id, results)

        # Gửi tin nhắn chúc mừng tất cả người trúng vào kênh kết quả
        if winners_data and channel:
            win_lines = []
            for uid, stats in winners_data.items():
                profit = stats["total_reward"] - stats["total_cost"]
                profit_str = f"(lời {profit:,} ZenCash)" if profit >= 0 else f"(lỗ {-profit:,} ZenCash)"
                prize_names_str = ", ".join(stats["prizes"])
                win_lines.append(f"🎉 <@{uid}> đã lụm **{stats['total_reward']:,}** ZenCash {profit_str} từ các giải: {prize_names_str}")
            
            win_text = "\n".join(win_lines)
            container = discord.ui.Container(
                discord.ui.TextDisplay(content=f"# 🏆 DANH SÁCH NGƯỜI TRÚNG THƯỞNG 🏆\n{win_text}"),
                accent_colour=discord.Color.gold()
            )
            view = discord.ui.LayoutView(timeout=None)
            view.add_item(container)
            await channel.send(view=view, allowed_mentions=discord.AllowedMentions.none())

        await db.execute("UPDATE lottery_rounds SET status = 'completed', completed_at = ? WHERE round_id = ?", (datetime.now(), round_id))
        await self.create_new_round()

    async def check_and_reward(self, round_id: int, results: dict) -> dict:
        tickets = await db.fetchall("SELECT ticket_id, user_id, number, quantity, total_cost FROM tickets WHERE round_id = ?", (round_id,))
        
        user_stats = {}
        winners_data = {}

        for t in tickets:
            uid = t["user_id"]
            if uid not in user_stats:
                user_stats[uid] = {"prizes": set(), "total_reward": 0, "total_cost": 0}

            user_stats[uid]["total_cost"] += t["total_cost"]

            wins = check_ticket(t["number"], results)
            for win in wins:
                reward = win["reward"] * t["quantity"]
                user_stats[uid]["total_reward"] += reward
                
                prize_name = next((p["name"] for p in PRIZE_STRUCTURE if p["key"] == win["prize_key"]), win["prize_key"])
                user_stats[uid]["prizes"].add(prize_name)

                await db.execute("INSERT INTO winnings (ticket_id, round_id, prize_key, winning_number, reward, paid) VALUES (?, ?, ?, ?, ?, 1)",
                                 (t["ticket_id"], round_id, win["prize_key"], win["winning_number"], reward))

        # Gửi DM và trả thưởng cho từng người
        for uid, stats in user_stats.items():
            if stats["total_reward"] > 0:
                await Wallet.give(uid, stats["total_reward"], f"Trúng vé số kỳ #{round_id}")
                winners_data[uid] = stats
                
                profit = stats["total_reward"] - stats["total_cost"]
                profit_str = f"lời {profit:,}" if profit >= 0 else f"lỗ {-profit:,}"
                prize_names_str = ", ".join(stats["prizes"])
                
                user = self.bot.get_user(uid)
                if user:
                    try:
                        await user.send(
                            f"<:Money:1555101675985834054> | **Xin chúc mừng**, bạn đã trúng **{prize_names_str}** "
                            f"của **Sổ Xổ Miền Nam** và lụm được **{stats['total_reward']:,}** ZenCash ({profit_str} ZenCash)"
                        )
                    except discord.Forbidden:
                        pass
            else:
                user = self.bot.get_user(uid)
                if user:
                    try:
                        await user.send("Rất tiếc bạn đã không trúng giải nào trong kì quay số lần này. **Chúc bạn may mắn lần sau**")
                    except discord.Forbidden:
                        pass

        return winners_data

    async def create_new_round(self):
        start_time = datetime.now()
        end_time = start_time + timedelta(minutes=ROUND_DURATION_MINUTES)
        cursor = await db.execute("INSERT INTO lottery_rounds (status, start_time, end_time) VALUES ('open', ?, ?)", (start_time, end_time))
        round_id = cursor.lastrowid
        asyncio.create_task(self.schedule_draw(round_id, ROUND_DURATION_MINUTES * 60))

async def setup(bot):
    await bot.add_cog(SoxoCog(bot))