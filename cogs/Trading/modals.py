"""Modal kiểu cũ: một ô nhập. Logic xử lý nằm trong views.py (import trì hoãn để tránh vòng lặp)."""
import traceback
from decimal import Decimal, InvalidOperation

import discord


def parse_amount(text: str, all_value: int | None = None) -> int | None:
    t = str(text).strip().lower().replace(",", "").replace("_", "").replace(" ", "")
    if t in ("all", "tatca", "het", "max"):
        return all_value
    mult = 1
    if t.endswith("k"): mult, t = 1_000, t[:-1]
    elif t.endswith("m"): mult, t = 1_000_000, t[:-1]
    elif t.endswith("b"): mult, t = 1_000_000_000, t[:-1]
    return int(t) * mult if t.isdigit() else None


def parse_decimal(text: str) -> Decimal | None:
    try:
        v = Decimal(str(text).strip().replace(",", ""))
    except InvalidOperation:
        return None
    return v if v.is_finite() and v > 0 else None


class _Base(discord.ui.Modal):
    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        traceback.print_exception(type(error), error, error.__traceback__)
        msg = "Có lỗi khi xử lý. Hãy kiểm tra mục Lịch sử trước khi thử lại."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass


class AmountModal(_Base):
    def __init__(self, cog, owner_id: int, action: str):      # action: DEPOSIT | WITHDRAW
        super().__init__(title="Nạp ZenCash" if action == "DEPOSIT" else "Rút ZenCash", timeout=300)
        self.cog, self.owner_id, self.action = cog, owner_id, action
        self.amount = discord.ui.TextInput(label="Số tiền ZenCash", placeholder="Ví dụ: 50000 hoặc 50k, 2m, all", min_length=1, max_length=15)
        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from .views import do_money
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message("Đây không phải bảng giao dịch của bạn.", ephemeral=True)
        await do_money(self.cog, interaction, self.action, str(self.amount.value))


class QuantityModal(_Base):
    def __init__(self, cog, owner_id: int, symbol: str, side: str):
        super().__init__(title=f"{'Mua' if side == 'BUY' else 'Bán'} {symbol}", timeout=300)
        self.cog, self.owner_id, self.symbol, self.side = cog, owner_id, symbol, side
        self.quantity = discord.ui.TextInput(label="Số lượng", placeholder="Cổ phiếu: lô 100 (VD 100); crypto: VD 0.01", min_length=1, max_length=30)
        self.add_item(self.quantity)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from .views import start_trade
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message("Đây không phải bảng giao dịch của bạn.", ephemeral=True)
        await start_trade(self.cog, interaction, self.symbol, self.side, str(self.quantity.value))
