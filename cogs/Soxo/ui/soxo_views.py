import discord
import random
import string
from config import TICKET_PRICE, MAX_TICKETS_PER_PURCHASE, PRIZE_STRUCTURE, PRIZES
from ..database import db  # FIX: import tương đối thay vì "Soxo.database" (Soxo nằm trong cogs/, không phải ở gốc project)
from wallet import Wallet  # Dùng chung Wallet với Tài Xỉu

class PurchaseModal(discord.ui.Modal, title="MUA VÉ SỐ MIỀN NAM"):
    def __init__(self, round_id: int):
        super().__init__()
        self.round_id = round_id
        self.add_item(discord.ui.TextInput(
            label=f"Số lượng (1 - {MAX_TICKETS_PER_PURCHASE})", placeholder=f"Tối đa {MAX_TICKETS_PER_PURCHASE} vé", min_length=1, max_length=2
        ))

    async def on_submit(self, interaction: discord.Interaction):
        qty_str = self.children[0].value

        if not qty_str.isdigit():
            return await interaction.response.send_message("Số lượng phải là chữ số!", ephemeral=True)

        qty = int(qty_str)
        if qty <= 0 or qty > MAX_TICKETS_PER_PURCHASE:
            return await interaction.response.send_message(f"Số lượng phải từ 1 đến {MAX_TICKETS_PER_PURCHASE}!", ephemeral=True)

        total_cost = qty * TICKET_PRICE

        # Trừ tiền bằng Wallet của hệ thống
        if not await Wallet.take(interaction.user.id, total_cost, f"Mua {qty} vé số"):
            return await interaction.response.send_message(f"Bạn không đủ tiền! Cần {total_cost:,} ZenCash.", ephemeral=True)

        # Bot tự động random cho mỗi vé 1 số 6 chữ số riêng (thay vì để người chơi tự nhập)
        numbers = [''.join(random.choices(string.digits, k=6)) for _ in range(qty)]
        for number in numbers:
            await db.execute(
                "INSERT INTO tickets (user_id, round_id, number, quantity, total_cost) VALUES (?, ?, ?, ?, ?)",
                (interaction.user.id, self.round_id, number, 1, TICKET_PRICE)
            )

        numbers_text = ", ".join(f"`{n}`" for n in numbers)
        await interaction.response.send_message(
            f"✅ Mua thành công {qty} vé với giá {total_cost:,} ZenCash.\nSố vé của bạn: {numbers_text}",
            ephemeral=True
        )

class DashboardView(discord.ui.LayoutView):
    def __init__(self, round_id: int, time_str: str):
        super().__init__(timeout=None)
        self.round_id = round_id

        buy_btn = discord.ui.Button(label="Mua vé số", emoji="🎫", style=discord.ButtonStyle.primary, custom_id="buy_ticket")
        async def buy_callback(interaction):
            await interaction.response.send_modal(PurchaseModal(self.round_id))
        buy_btn.callback = buy_callback

        tickets_btn = discord.ui.Button(label="Vé đã mua", emoji="📋", style=discord.ButtonStyle.secondary, custom_id="my_tickets")
        async def tickets_callback(interaction):
            rows = await db.fetchall("SELECT number, quantity, total_cost FROM tickets WHERE user_id = ? AND round_id = ?", (interaction.user.id, self.round_id))
            if not rows:
                return await interaction.response.send_message("Bạn chưa mua vé nào trong kỳ này.", ephemeral=True)
            text = "\n".join([f"Số: `{r['number']}` | Tiền: {r['total_cost']:,}" for r in rows])
            await interaction.response.send_message(f"**VÉ CỦA BẠN (Kỳ #{self.round_id}):**\n{text}", ephemeral=True)
        tickets_btn.callback = tickets_callback

        rules_btn = discord.ui.Button(label="Thể lệ", emoji="📖", style=discord.ButtonStyle.success, custom_id="rules")
        async def rules_callback(interaction):
            await interaction.response.send_message(
                "**THỂ LỆ XỔ SỐ MIỀN NAM**\n• Giá vé: 100,000 ZenCash/vé\n• Mở bán: 15 phút\n• Dò vé: So sánh số cuối.\n• Trúng nhận thưởng tự động!", ephemeral=True
            )
        rules_btn.callback = rules_callback

        container = discord.ui.Container(
            discord.ui.TextDisplay(content="# 🎫 XỔ SỐ KIẾN THIẾT MIỀN NAM"),
            discord.ui.Separator(),
            discord.ui.TextDisplay(
                content=f"**KỲ QUAY #{round_id:06d}**\n"
                        f"🎟️ Giá vé: `100.000 ZenCash`\n"
                        f"⏰ Thời gian mở bán: `15 phút`\n"
                        f"📊 Trạng thái: `ĐANG MỞ BÁN`\n"
                        f"⏳ Kết thúc sau: `{time_str}`"
            ),
            discord.ui.Separator(),
            discord.ui.TextDisplay(content="**🎯 CHỌN CHỨC NĂNG**"),
            discord.ui.ActionRow(buy_btn, tickets_btn, rules_btn),
            accent_colour=discord.Color.purple()
        )
        self.add_item(container)

def build_result_container(round_id: int, results: dict, published_index: int, completed: bool) -> discord.ui.Container:
    status_text = "✅ HOÀN TẤT" if completed else "🔴 ĐANG QUAY"
    color = discord.Color.green() if completed else discord.Color.red()
    
    children = [
        discord.ui.TextDisplay(content=f"# 🎰 KẾT QUẢ XỔ SỐ MIỀN NAM\nKỲ QUAY #{round_id:06d}\n`{status_text}`"),
        discord.ui.Separator()
    ]
    
    for i, prize in enumerate(PRIZE_STRUCTURE):
        key = prize["key"]
        name = prize["name"]
        if i < published_index:
            nums = " · ".join([f"`{n}`" for n in results[key]])
            content = f"**{name}:** {nums}"
        elif i == published_index and not completed:
            nums = " · ".join([f"`{n}`" for n in results[key]])
            content = f"**{name}:** {nums} ⬅️"
        else:
            content = f"**{name}:** `Đang chờ...`"
        children.append(discord.ui.TextDisplay(content=content))
    
    children.append(discord.ui.Separator())
    children.append(discord.ui.TextDisplay(content=f"-# Tiền thưởng Đặc biệt: {PRIZES['dac_biet']:,} ZenCash"))
    
    return discord.ui.Container(*children, accent_colour=color)