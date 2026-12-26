"""Luyện Bá Khí — game tu tiên Discord (Components V2 + SQLite + Wallet).

Được nạp bởi bot.py như extension `cogs.Bakhi` (bot tự duyệt thư mục `cogs/`).
"""
from __future__ import annotations

import logging

log = logging.getLogger("bakhi")


async def setup(bot) -> None:
    from . import database, economy, quests, systems
    from .cog_admin import BakhiAdmin
    from .cog_game import LuyenBaKhi, TheGioi

    await database.init()                 # tạo bảng / migration, đồng bộ danh mục vật phẩm
    await systems.init()
    from . import congphap
    await congphap.init()                  # tạo bảng bk_* (idempotent — an toàn khi gọi 2 lần)
    await quests.sync_quests()
    await economy.recover()               # hoàn tiền / trả thưởng cho giao dịch dang dở lần chạy trước
    await bot.add_cog(LuyenBaKhi(bot))
    await bot.add_cog(TheGioi(bot))
    await bot.add_cog(BakhiAdmin(bot))
    log.info("Đã nạp Luyện Bá Khí v2")
