"""Tu luyện, đột phá và cộng EXP."""
from __future__ import annotations

import random

from . import config, quests, systems
from .database import GameError, connect, guard, now as _now, one, tx
from .players import Profile, cd_set, check_cd, load_profile, save_vitals
from . import economy


async def grant_exp(db, uid: int, amount: int, now: int | None = None) -> dict:
    """Cộng EXP trong transaction đang mở. Tự lên tầng; chạm tầng cuối của cảnh giới thì dừng chờ đột phá."""
    now = now or _now()
    r = await one(db, "SELECT level, exp FROM game_players WHERE user_id=?", (uid,))
    level, exp = r["level"], r["exp"] + max(0, int(amount))
    ups = 0
    while level < config.MAX_LEVEL and not config.is_last_stage(level) and exp >= config.exp_req(level):
        exp -= config.exp_req(level)
        level += 1
        ups += 1
    cap = config.exp_req(level)
    wasted = max(0, exp - cap)
    exp = min(exp, cap)
    realm = config.realm_of(level)
    await db.execute("UPDATE game_players SET level=?, realm=?, stage=?, exp=? WHERE user_id=?",
                     (level, realm, config.stage_of(level), exp, uid))
    if ups:
        await quests.refresh(db, uid, now)
    return {"ups": ups, "level": level, "wasted": wasted}


def ready_to_break(level: int, exp: int) -> bool:
    return level < config.MAX_LEVEL and config.is_last_stage(level) and exp >= config.exp_req(level)


def progress_text(prof: Profile) -> str:
    req = config.exp_req(prof.level)
    if prof.level >= config.MAX_LEVEL and prof.exp >= req:
        return "Đã đạt cảnh giới tối thượng 🌠"
    if ready_to_break(prof.level, prof.exp):
        nxt = config.REALM_NAMES[prof.realm + 1]
        return f"Đủ EXP — hãy **Đột phá** lên **{nxt}**!"
    return f"{prof.exp:,}/{req:,} EXP"


GUARDIAN_PRICE = 500_000_000
GUARDIAN_BONUS = 0.27


def current_break_chance(prof: Profile) -> float:
    # NPC Hộ Pháp cộng 27 điểm phần trăm cho một lần đột phá.
    bonus = (prof.effect("break") or {}).get("value", 0.0)
    bonus += (prof.effect("guardian") or {}).get("value", 0.0)
    return config.break_chance(prof.level, prof.row["pity"], bonus)


async def hire_guardian(uid: int) -> str:
    """Thuê NPC Hộ Pháp: 500 triệu tiền Wallet, +27 điểm phần trăm lần đột phá kế tiếp."""
    now = _now()
    async with guard(uid):
        async with connect() as db:
            prof = await load_profile(db, uid, now)
            if not prof:
                raise GameError("Bạn chưa có nhân vật. Hãy dùng `/luyenbakhi khi`.")
            if prof.level >= config.MAX_LEVEL:
                raise GameError("Bạn đã đạt cảnh giới tối cao, không cần thuê Hộ Pháp.")
            if not config.is_last_stage(prof.level):
                raise GameError("Chỉ có thể thuê Hộ Pháp ở tầng cuối, khi chuẩn bị đột phá.")
            if prof.exp < config.exp_req(prof.level):
                raise GameError("Bạn chưa đủ EXP để đột phá, hãy tu luyện trước.")
            if prof.effect("guardian"):
                raise GameError("Bạn đã thuê Hộ Pháp cho lần đột phá kế tiếp rồi.")

        tx_id = await economy.charge(uid, GUARDIAN_PRICE, "Thuê NPC Hộ Pháp Đột Phá", "guardian", "npc_guardian")
        try:
            async with tx() as db:
                prof = await load_profile(db, uid, now)
                if not prof:
                    raise GameError("Bạn chưa có nhân vật.")
                if prof.level >= config.MAX_LEVEL or not config.is_last_stage(prof.level):
                    raise GameError("Bạn không còn ở trạng thái có thể đột phá.")
                if prof.exp < config.exp_req(prof.level):
                    raise GameError("Bạn chưa đủ EXP để đột phá.")
                if prof.effect("guardian"):
                    raise GameError("Bạn đã có Hộ Pháp cho lần đột phá kế tiếp.")
                await db.execute(
                    "INSERT INTO game_effects(user_id,kind,value,expires_ts) VALUES(?,?,?,0) "
                    "ON CONFLICT(user_id,kind) DO UPDATE SET value=excluded.value, expires_ts=0",
                    (uid, "guardian", GUARDIAN_BONUS))
                cur = await db.execute(economy.mark_done_sql(), (now, tx_id))
                if cur.rowcount != 1:
                    raise GameError("Không thể hoàn tất giao dịch thuê Hộ Pháp.")
        except Exception as e:
            refunded = await economy.refund(tx_id, "Hoàn tiền thuê Hộ Pháp lỗi")
            msg = str(e) if isinstance(e, GameError) else "Không thể thuê Hộ Pháp lúc này."
            raise GameError(f"{msg} " + ("Tiền đã được hoàn lại." if refunded else "Nếu đã bị trừ tiền, hãy liên hệ admin."))
    return (f"🛡️ Đã thuê **NPC Hộ Pháp** với giá **{GUARDIAN_PRICE:,} {config.MONEY}**. "
            "Lần đột phá kế tiếp được cộng **+27 điểm phần trăm** (tỉ lệ cuối cùng vẫn tuân theo giới hạn của game).")


async def cultivate(uid: int) -> str:
    now = _now()
    async with guard(uid):
        async with tx() as db:
            prof = await load_profile(db, uid, now)
            if not prof:
                raise GameError("Bạn chưa có nhân vật. Hãy dùng `/luyenbakhi khi`.")
            if await systems.seclusion_active(uid):
                raise GameError("🧘 Bạn đang **bế quan** — hãy nhận thành quả trước khi hành động.")
            await db.execute("DELETE FROM game_effects WHERE expires_ts>0 AND expires_ts<=? AND user_id=?", (now, uid))
            await check_cd(db, uid, "cult", now, "Tu luyện")
            req = config.exp_req(prof.level)
            if ready_to_break(prof.level, prof.exp):
                raise GameError("Bạn đã đủ EXP của tầng cuối — hãy **Đột phá** (vượt Thiên Kiếp) để lên cảnh giới mới.")
            if prof.level >= config.MAX_LEVEL and prof.exp >= req:
                raise GameError("Bạn đã đạt cảnh giới tối thượng, không thể tu luyện thêm.")
            cost = max(1, int(prof.max_qi * config.CULT_QI_COST))
            if prof.qi < cost:
                need = int((cost - prof.qi) / prof.max_qi * config.QI_REGEN_SECS) + 1
                raise GameError(f"🔹 Linh lực không đủ ({prof.qi}/{cost}). Hồi đủ sau khoảng **{need}s** hoặc dùng Hồi Linh Đan.")
            inherit = (await systems.inheritance_row(uid)) or (None, 0)
            mult = 1.0 + (prof.effect("exp") or {}).get("value", 0.0)
            mult += await systems.pet_effect(uid, "exp")                 # Linh Thú Trợ Tu
            mult += await systems.sect_exp_buff(uid)                      # Tông Môn
            mult += config.INHERITANCE_EXP if inherit[0] else 0.0         # Truyền Thừa
            gain = max(1, int(req * config.CULT_EXP_PCT * random.uniform(0.9, 1.1) * mult))
            await save_vitals(db, uid, prof.hp, prof.qi - cost, now)
            res = await grant_exp(db, uid, gain, now)
            await db.execute("UPDATE game_players SET cult_count=cult_count+1 WHERE user_id=?", (uid,))
            await cd_set(db, uid, "cult", config.CD["cult"], now)
            await quests.track(db, uid, "cultivate", 1, now)
            await quests.refresh(db, uid, now)
    msg = f"🧘 Tu luyện thành công: **+{gain:,} EXP** (tốn {cost} linh lực)"
    if mult > 1:
        msg += f" • x{mult:.1f} nhờ đan dược"
    if res["ups"]:
        msg += f"\n🎉 Lên **{res['ups']}** tầng! Hiện tại: **{config.realm_label(res['level'])}**"
    if res["wasted"]:
        msg += "\n⚠️ EXP đã đầy, hãy đột phá để không phí công tu luyện."
    return msg


async def breakthrough_notice(uid: int) -> str:
    """Thông báo trạng thái đột phá (dùng khi chưa đủ điều kiện mở lôi kiếp)."""
    prof = await load_profile_uid(uid)
    if not prof:
        raise GameError("Bạn chưa có nhân vật.")
    if prof.level >= config.MAX_LEVEL and prof.exp >= config.exp_req(prof.level):
        return "🌠 Bạn đã đạt cảnh giới tối thượng — không còn kiếp nào để vượt."
    if not config.is_last_stage(prof.level):
        return (f"Chưa tới tầng cuối của **{config.REALM_NAMES[prof.realm]}** (tầng {config.REALM_STAGES[prof.realm]}). "
                "Tiếp tục tu luyện để lên tầng.")
    if prof.exp < config.exp_req(prof.level):
        return f"Chưa đủ EXP để đột phá ({prof.exp:,}/{config.exp_req(prof.level):,})."
    return "⚡ Bạn đã đủ điều kiện đột phá!"


async def load_profile_uid(uid: int):
    async with connect() as db:
        return await load_profile(db, uid)
