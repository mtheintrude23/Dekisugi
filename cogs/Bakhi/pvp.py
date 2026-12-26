"""PvP: thách đấu có xác nhận, không chuyển tiền, có chống farm bằng tài khoản phụ."""
from __future__ import annotations

from . import combat_engine as ce, config, congphap, quests
from .cultivation import grant_exp
from .database import GameError, guard, many, now as _now, one, tx
from .pve import record_battle
from .players import cd_set, cd_remaining, load_profile, get_profile

MIN_LEVEL = 4           # từ Luyện Khí trở lên mới được PvP


async def can_challenge(challenger: int, target: int) -> None:
    """Kiểm tra nhanh trước khi gửi lời thách đấu."""
    if challenger == target:
        raise GameError("Bạn không thể tự thách đấu chính mình.")
    a, b = await get_profile(challenger), await get_profile(target)
    if not a:
        raise GameError("Bạn chưa có nhân vật.")
    if not b:
        raise GameError("Đối thủ chưa có nhân vật Luyện Bá Khí.")
    _check_ready(a, "Bạn")
    _check_ready(b, "Đối thủ")
    now = _now()
    from .database import connect
    async with connect() as db:
        for uid, who in ((challenger, "Bạn"), (target, "Đối thủ")):
            left = await cd_remaining(db, uid, "pvp", now)
            if left:
                raise GameError(f"⏳ {who} còn phải chờ **{left}s** mới được PvP tiếp.")


def _check_ready(p, who: str) -> None:
    if p.level < MIN_LEVEL:
        raise GameError(f"{who} cần đạt Luyện Khí (cấp {MIN_LEVEL}) để tham gia PvP.")
    if p.hp < p.stats.hp * config.MIN_HP_TO_FIGHT:
        raise GameError(f"{who} đang bị thương nặng (HP < 30%), chưa thể chiến đấu.")


def _expected(ra: int, rb: int) -> float:
    return 1 / (1 + 10 ** ((rb - ra) / 400))


async def duel(a_uid: int, b_uid: int) -> dict:
    """a = người thách đấu, b = người nhận. Cả hai được khóa trong lúc tính trận."""
    if a_uid == b_uid:
        raise GameError("Không thể tự đấu với chính mình.")
    now = _now()
    async with guard(a_uid, b_uid):
        async with tx() as db:
            pa, pb = await load_profile(db, a_uid, now), await load_profile(db, b_uid, now)
            if not pa or not pb:
                raise GameError("Một trong hai người chơi chưa có nhân vật.")
            _check_ready(pa, pa.name or "Người thách đấu")
            _check_ready(pb, pb.name or "Đối thủ")
            for uid in (a_uid, b_uid):
                left = await cd_remaining(db, uid, "pvp", now)
                if left:
                    raise GameError(f"⏳ Có người còn phải chờ {left}s mới được PvP tiếp.")
            fa = ce.fighter_from_profile(pa.name or "Người A", pa.stats)       # PvP dùng HP đầy, không tiêu HP
            fb = ce.fighter_from_profile(pb.name or "Người B", pb.stats)
            await congphap.attach(db, a_uid, fa)
            await congphap.attach(db, b_uid, fb)
            res = ce.simulate(fa, fb)
            winner = res.winner
            if winner == "draw":
                winner = "a" if res.dmg_a >= res.dmg_b else "b"
            w, l = (pa, pb) if winner == "a" else (pb, pa)
            # chống farm: giới hạn số trận được tính / cặp / 24h + chênh lệch cấp
            pair = await one(db, "SELECT COUNT(*) c FROM game_battles WHERE kind='pvp' AND user_id=? AND opponent_id=? "
                                 "AND rewarded=1 AND ts>?", (a_uid, b_uid, now - 86400))
            rewarded = pair["c"] < config.PVP_PAIR_LIMIT and abs(pa.level - pb.level) <= config.PVP_MAX_LEVEL_GAP
            d_w = d_l = 0
            exp_w = exp_l = 0
            if rewarded:
                rw, rl = w.row["pvp_rating"], l.row["pvp_rating"]
                d_w = max(1, round(config.PVP_K * (1 - _expected(rw, rl))))
                d_l = round(config.PVP_K * _expected(rl, rw))
                await db.execute("UPDATE game_players SET pvp_wins=pvp_wins+1, wins=wins+1, pvp_rating=pvp_rating+? WHERE user_id=?",
                                 (d_w, w.uid))
                await db.execute("UPDATE game_players SET pvp_losses=pvp_losses+1, losses=losses+1, "
                                 "pvp_rating=MAX(0, pvp_rating-?) WHERE user_id=?", (d_l, l.uid))
                exp_w, exp_l = config.pvp_exp(w.level, True), config.pvp_exp(l.level, False)
                await grant_exp(db, w.uid, exp_w, now)
                await grant_exp(db, l.uid, exp_l, now)
                await quests.track(db, w.uid, "pvp_win", 1, now)
                await quests.track(db, w.uid, "win", 1, now)
            for uid in (a_uid, b_uid):
                await cd_set(db, uid, "pvp", config.CD["pvp"], now)
                await quests.refresh(db, uid, now)
            log = res.log
            await record_battle(db, "pvp", a_uid, b_uid, pb.name, "win" if winner == "a" else "lose", res.rounds,
                                exp_w if winner == "a" else exp_l, 0, log, now, int(rewarded))
            await record_battle(db, "pvp", b_uid, a_uid, pa.name, "win" if winner == "b" else "lose", res.rounds,
                                exp_w if winner == "b" else exp_l, 0, [], now, int(rewarded))
    return {"winner": w.name, "loser": l.name, "winner_id": w.uid, "log": res.log, "rounds": res.rounds,
            "rewarded": rewarded, "elo": (d_w, d_l), "exp": (exp_w, exp_l),
            "hp": (res.a_hp, res.b_hp), "names": (pa.name, pb.name)}


async def pvp_stats(uid: int) -> dict:
    from .database import connect
    async with connect() as db:
        p = await one(db, "SELECT pvp_wins, pvp_losses, pvp_rating FROM game_players WHERE user_id=?", (uid,))
        left = await cd_remaining(db, uid, "pvp", _now())
    if not p:
        return {}
    total = p["pvp_wins"] + p["pvp_losses"]
    return {"wins": p["pvp_wins"], "losses": p["pvp_losses"], "rating": p["pvp_rating"],
            "rate": (p["pvp_wins"] / total) if total else 0.0, "cd": left}
