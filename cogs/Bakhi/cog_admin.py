"""Lệnh quản trị — chỉ chủ bot (owner) dùng được."""
from __future__ import annotations

import logging
import time

import discord
from discord import app_commands
from discord.ext import commands
from wallet import Wallet

from . import boss, config, inventory, items
from .database import GameError, guard, tx, one
from .players import ensure_player

log = logging.getLogger("bakhi.admin")


def owner_only():
    async def pred(interaction: discord.Interaction) -> bool:
        if await interaction.client.is_owner(interaction.user):
            return True
        raise app_commands.CheckFailure("Chỉ chủ bot mới dùng được lệnh này.")
    return app_commands.check(pred)


@app_commands.default_permissions(administrator=True)
class BakhiAdmin(commands.GroupCog, group_name="bkadmin", group_description="Quản trị Luyện Bá Khí (chỉ chủ bot)"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        super().__init__()

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        err = getattr(error, "original", error)
        msg = f"⚠️ {err}" if isinstance(err, (GameError, app_commands.CheckFailure)) else "❌ Có lỗi xảy ra."
        if not isinstance(err, (GameError, app_commands.CheckFailure)):
            log.exception("Lỗi lệnh admin", exc_info=error)
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    @app_commands.command(name="tang-vat-pham", description="Tặng vật phẩm cho người chơi")
    @owner_only()
    async def tang_vat_pham(self, interaction: discord.Interaction, nguoi: discord.Member, item: str,
                            so_luong: app_commands.Range[int, 1, 99] = 1) -> None:
        if item not in items.CATALOG:
            raise GameError("Vật phẩm không tồn tại.")
        await ensure_player(nguoi.id, nguoi.display_name)
        async with guard(nguoi.id):
            async with tx() as db:
                n = await inventory.grant_item(db, nguoi.id, item, so_luong)
        await interaction.response.send_message(f"✅ Đã tặng {items.CATALOG[item].label} x{n} cho {nguoi.display_name}.", ephemeral=True)

    @tang_vat_pham.autocomplete("item")
    async def _ac(self, interaction: discord.Interaction, current: str):
        cur = current.lower()
        return [app_commands.Choice(name=f"{i.name} ({i.id})"[:100], value=i.id) for i in items.CATALOG.values()
                if cur in i.name.lower() or cur in i.id][:25]

    @app_commands.command(name="tang-tien", description="Tặng tiền (qua Wallet)")
    @owner_only()
    async def tang_tien(self, interaction: discord.Interaction, nguoi: discord.Member,
                        so_tien: app_commands.Range[int, 1, 10 ** 9]) -> None:
        bal = await Wallet.give(nguoi.id, so_tien, f"Admin tặng ({interaction.user.id})")
        await interaction.response.send_message(f"✅ Đã tặng {so_tien:,} {config.MONEY} cho {nguoi.display_name} (số dư {bal:,}).", ephemeral=True)

    @app_commands.command(name="dat-cap", description="Đặt cấp độ cho người chơi")
    @owner_only()
    async def dat_cap(self, interaction: discord.Interaction, nguoi: discord.Member,
                      cap: app_commands.Range[int, 1, config.MAX_LEVEL]) -> None:
        await ensure_player(nguoi.id, nguoi.display_name)
        async with guard(nguoi.id):
            async with tx() as db:
                await db.execute("UPDATE game_players SET level=?, realm=?, stage=?, exp=0, pity=0 WHERE user_id=?",
                                 (cap, config.realm_of(cap), config.stage_of(cap), nguoi.id))
        await interaction.response.send_message(f"✅ {nguoi.display_name} giờ ở **{config.realm_label(cap)}** (Lv.{cap}).", ephemeral=True)

    @app_commands.command(name="xoa-ho-so", description="Xóa nhân vật game của người chơi (không đụng tới Wallet)")
    @owner_only()
    async def xoa_ho_so(self, interaction: discord.Interaction, nguoi: discord.Member) -> None:
        async with guard(nguoi.id):
            async with tx() as db:
                await db.execute("DELETE FROM game_cooldowns WHERE user_id=?", (nguoi.id,))
                await db.execute("DELETE FROM game_players WHERE user_id=?", (nguoi.id,))
        await interaction.response.send_message(f"🗑️ Đã xóa hồ sơ game của {nguoi.display_name}.", ephemeral=True)

    @app_commands.command(name="su-kien", description="Mở sự kiện 'festival' trong N giờ (0 = đóng)")
    @owner_only()
    async def su_kien(self, interaction: discord.Interaction, gio: app_commands.Range[int, 0, 720]) -> None:
        now = int(time.time())
        async with tx() as db:
            if gio == 0:
                await db.execute("DELETE FROM game_events WHERE event='festival'")
                msg = "🔒 Đã đóng sự kiện."
            else:
                await db.execute("INSERT INTO game_events(event,name,start_ts,end_ts) VALUES ('festival','Lễ hội Bá Khí',?,?) "
                                 "ON CONFLICT(event) DO UPDATE SET start_ts=excluded.start_ts, end_ts=excluded.end_ts", (now, now + gio * 3600))
                msg = f"🎉 Sự kiện Lễ hội Bá Khí mở trong **{gio} giờ** (kết thúc <t:{now + gio * 3600}:R>)."
        await interaction.response.send_message(msg, ephemeral=True)

    @app_commands.command(name="boss-xuat-hien", description="Cho boss thế giới xuất hiện ngay")
    @owner_only()
    @app_commands.choices(boss_key=[app_commands.Choice(name=b["name"], value=b["key"]) for b in config.WORLD_BOSSES])
    async def boss_xuat_hien(self, interaction: discord.Interaction, boss_key: app_commands.Choice[str]) -> None:
        ok = await boss.force_spawn(boss_key.value)
        await interaction.response.send_message("✅ Boss đã xuất hiện." if ok else "⚠️ Boss này đang tồn tại rồi.", ephemeral=True)

    @app_commands.command(name="bat-tat-vat-pham", description="Bật/tắt bán một vật phẩm trong shop")
    @owner_only()
    async def bat_tat(self, interaction: discord.Interaction, item: str, bat: bool) -> None:
        it = items.CATALOG.get(item)
        if not it or not it.buyable:
            raise GameError("Vật phẩm không tồn tại hoặc không bán trong shop.")
        async with tx() as db:
            await db.execute("UPDATE game_items SET enabled=? WHERE item_id=?", (int(bat), item))
        await interaction.response.send_message(f"✅ {it.label}: {'đang bán' if bat else 'đã ngừng bán'}.", ephemeral=True)

    @bat_tat.autocomplete("item")
    async def _ac2(self, interaction: discord.Interaction, current: str):
        cur = current.lower()
        return [app_commands.Choice(name=f"{i.name} ({i.id})"[:100], value=i.id) for i in items.CATALOG.values()
                if i.buyable and (cur in i.name.lower() or cur in i.id)][:25]
