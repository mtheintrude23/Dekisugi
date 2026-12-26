"""Ma Soi (Werewolf) - toàn bộ logic game gộp trong một file.

Gồm: enums, config, 29 role, engine luật, voting, victory, database SQLite (aiosqlite, file .db), lời dẫn truyện, view và GameManager.
Chỉ lobby dùng Components V2; mọi thứ khác là tin nhắn thường (ctx.send) + nút/menu cổ điển.
Đặt tại utils/Masoi.py; cog nằm ở cogs/Masoi.py.
"""
from __future__ import annotations

import asyncio
import discord
import json
import logging
import os
import random
import aiosqlite
import time
import uuid
from collections import Counter
from collections import deque
from dataclasses import dataclass
from dataclasses import dataclass, field
from dataclasses import dataclass, field, asdict, fields
from discord import ui
from enum import Enum
from pathlib import Path
from typing import Any
from typing import Any, Optional
from typing import Iterable, Optional
from typing import Optional
from typing import TYPE_CHECKING
from typing import TYPE_CHECKING, Optional

# ==========================================================================
# exceptions
# ==========================================================================
class MasoiError(Exception):
    """Base error for the Ma Soi package."""


class RuleError(MasoiError):
    """An action or request violates the game rules. Message is shown to the user (Vietnamese)."""


class RoomError(MasoiError):
    """Lobby / room level error."""

# ==========================================================================
# enums
# ==========================================================================
class Team(str, Enum):
    VILLAGE = "village"
    WOLF = "wolf"
    WHITE_WOLF = "white_wolf"
    PIPER = "piper"
    VAMPIRE = "vampire"
    STALKER = "stalker"
    TRAITOR = "traitor"
    LOVERS = "lovers"


class Role(str, Enum):
    WEREWOLF = "werewolf"
    WOLF_CUB = "wolf_cub"
    WHITE_WOLF = "white_wolf"
    ALPHA_WOLF = "alpha_wolf"
    HALF_WOLF = "half_wolf"
    WOLF_SEER = "wolf_seer"
    DEMON_WOLF = "demon_wolf"
    VILLAGER = "villager"
    SEER = "seer"
    BODYGUARD = "bodyguard"
    WITCH = "witch"
    HUNTER = "hunter"
    GUARDIAN_OF_LOVE = "guardian_of_love"
    ELDER = "elder"
    LITTLE_GIRL = "little_girl"
    RELIC_KNIGHT = "relic_knight"
    MEDIUM = "medium"
    DEMIGOD = "demigod"
    PRIEST = "priest"
    TWINS = "twins"
    BIOLOGIST = "biologist"
    PIED_PIPER = "pied_piper"
    THIEF = "thief"
    IDIOT = "idiot"
    TRAITOR = "traitor"
    VAMPIRE = "vampire"
    CUPID = "cupid"
    STALKER = "stalker"
    WEREWOLF_IN_TRANSITION = "werewolf_in_transition"


class Phase(str, Enum):
    LOBBY = "lobby"
    SETUP = "setup"
    NIGHT = "night"
    DAY_DISCUSS = "day_discuss"
    DAY_VOTE = "day_vote"
    HUNTER = "hunter"
    ENDED = "ended"


class DamageType(str, Enum):
    WOLF_ATTACK = "WOLF_ATTACK"
    WHITE_WOLF_ATTACK = "WHITE_WOLF_ATTACK"
    WITCH_POISON = "WITCH_POISON"
    VAMPIRE_BITE = "VAMPIRE_BITE"
    EXECUTION = "EXECUTION"
    HUNTER_SHOT = "HUNTER_SHOT"
    ROLE_SPECIAL = "ROLE_SPECIAL"
    ALPHA_BITE = "ALPHA_BITE"
    LOVER_GRIEF = "LOVER_GRIEF"
    BOND = "BOND"


# Roles that take part in the shared wolf vote (white wolf votes too).
WOLF_VOTERS = {
    Role.WEREWOLF, Role.WOLF_CUB, Role.ALPHA_WOLF, Role.WOLF_SEER,
    Role.DEMON_WOLF, Role.WHITE_WOLF,
}

D = DamageType

# ==========================================================================
# config
# ==========================================================================
_SET_FIELDS = ("bodyguard_blocks", "demigod_absorbs", "priest_blocks", "vampire_bite_blockers")


@dataclass
class GameConfig:
    """Every tunable rule. Defaults == 'luật mặc định' documented in README."""

    # --- room ---
    min_players: int = 3
    max_players: int = 20
    lobby_timeout: int = 300          # seconds to wait for players before the room is closed
    host_leaves_policy: str = "transfer"  # transfer | close
    admin_can_close: bool = True

    # --- timing (seconds) ---
    setup_seconds: int = 45
    night_seconds: int = 60
    witch_seconds: int = 30
    discuss_seconds: int = 90
    vote_seconds: int = 45
    hunter_seconds: int = 30
    early_end_night: bool = False      # False = night always lasts full time (no timing leak)
    max_nights: int = 40               # stalemate guard -> draw

    # --- reveal ---
    reveal_role_on_death: bool = True
    reveal_death_cause: bool = False
    allow_leave_mid_game: bool = True
    leave_server_policy: str = "die"   # die | afk

    # --- voting ---
    vote_tie_policy: str = "none"      # none | runoff
    allow_abstain: bool = True
    twin_survivor_vote_weight: int = 1

    # --- wolves ---
    wolves_know_each_other: bool = True
    wolf_tie_policy: str = "alpha_then_none"  # alpha_then_none | none | random
    wolf_can_target_wolf: bool = False
    cub_extra_attack_blockable: bool = True
    white_wolf_knows_wolves: bool = True
    white_wolf_interval: int = 2
    alpha_bite_mode: str = "to_half_wolf"     # to_half_wolf | direct_wolf
    alpha_bite_uses: int = 1
    demon_curse_uses: int = 1
    half_wolf_seen_as_wolf: bool = False
    traitor_seen_as_wolf: bool = False
    traitor_knows_wolves: bool = False
    traitor_counts_for_parity: bool = False
    wolf_seer_mode: str = "role"       # role | team

    # --- village ---
    seer_reveals_role: bool = False
    bodyguard_self_guard_once: bool = True
    bodyguard_blocks: set[str] = field(default_factory=lambda: {DamageType.WOLF_ATTACK.value})
    witch_self_save: bool = True
    hunter_triggers_on_any_death: bool = True
    guardian_bond_acts_first_night: bool = False
    guardian_self_bond: bool = False
    elder_vote_penalty: str = "lose_powers"   # lose_powers | die_normally
    demigod_mode: str = "two_lives"           # two_lives | wolf_immunity
    demigod_absorbs: set[str] = field(default_factory=lambda: {
        DamageType.WOLF_ATTACK.value, DamageType.WHITE_WOLF_ATTACK.value,
        DamageType.WITCH_POISON.value, DamageType.HUNTER_SHOT.value,
        DamageType.ROLE_SPECIAL.value, DamageType.VAMPIRE_BITE.value})
    priest_blocks: set[str] = field(default_factory=lambda: {
        DamageType.WOLF_ATTACK.value, DamageType.WHITE_WOLF_ATTACK.value,
        DamageType.VAMPIRE_BITE.value, DamageType.ALPHA_BITE.value})
    priest_self: bool = True
    knight_curse_days: int = 1
    medium_uses: int = 3
    biologist_uses: int = 0            # 0 = unlimited
    twin_survivor_gets_power: bool = True

    # --- little girl ---
    little_girl_mode: str = "advanced"          # classic | advanced
    little_girl_detectable: bool = True
    little_girl_classic_name_chance: float = 0.5
    little_girl_classic_detect_chance: float = 0.15
    little_girl_covert_detect_chance: float = 0.10
    little_girl_deep_detect_chance: float = 0.35
    little_girl_detect_effect: str = "redirect"  # redirect | notify_only

    # --- transformations ---
    infection_delay_nights: int = 2
    transition_keeps_role_name: bool = False
    vampire_turn_delay_nights: int = 2
    vampires_know_each_other: bool = True
    vampire_bite_blockers: set[str] = field(default_factory=set)

    # --- others ---
    piper_per_night: int = 2
    cupid_can_pick_self: bool = True
    thief_avoid_two_wolves: bool = True

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in _SET_FIELDS:
            d[k] = sorted(d[k])
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GameConfig":
        names = {f.name for f in fields(cls)}
        kwargs = {k: (set(v) if k in _SET_FIELDS else v) for k, v in data.items() if k in names}
        return cls(**kwargs)

# ==========================================================================
# role_definitions
# ==========================================================================
@dataclass(frozen=True)
class ActionSpec:
    kind: str
    label: str
    n_min: int = 1
    n_max: int = 1
    pool: str = "alive_other"      # alive_other | alive_any | dead | wolf_target | wolf_ally | victims
    stage: str = "A"               # S1 (thief) | S2 (cupid/guardian) | A | B (witch)
    prompt: str = ""


@dataclass(frozen=True)
class RoleDef:
    id: Role
    name: str
    name_en: str
    team: Team
    summary: str
    rules: str
    actions: tuple[ActionSpec, ...] = ()
    wolf_nature: bool = False
    emoji: str = "🎴"

    @property
    def image(self) -> str:
        return f"{self.id.value}.png"


A = ActionSpec
_R = Role
_T = Team

_DEFS = [
    # ---------------- WOLF ----------------
    RoleDef(_R.WEREWOLF, "Ma Sói Thường", "Werewolf", _T.WOLF,
            "Mỗi đêm cùng bầy sói chọn một nạn nhân.",
            "Đa số phiếu của sói quyết định nạn nhân. Hòa phiếu: Sói Đầu Đàn phá hòa, nếu không có thì không ai chết.",
            (A("wolf_vote", "Chọn nạn nhân", 1, 1, "wolf_target", "A"),), True, "🐺"),
    RoleDef(_R.WOLF_CUB, "Sói Con", "Wolf Cub", _T.WOLF,
            "Khi chết, đêm sau bầy sói được cắn thêm một người.",
            "Vẫn bỏ phiếu cùng bầy. Chết -> đêm kế tiếp sói có thêm một nạn nhân (một lần).",
            (A("wolf_vote", "Chọn nạn nhân", 1, 1, "wolf_target", "A"),), True, "🐺"),
    RoleDef(_R.WHITE_WOLF, "Sói Trắng", "White Wolf", _T.WHITE_WOLF,
            "Sói đơn độc: cứ 2 đêm được giết một sói khác. Thắng khi là người sống cuối cùng.",
            "Vẫn bỏ phiếu cùng bầy. Đêm chẵn (cấu hình) có thể giết một Ma Sói khác.",
            (A("wolf_vote", "Chọn nạn nhân", 1, 1, "wolf_target", "A"),
             A("white_wolf_kill", "Giết một sói khác", 1, 1, "wolf_ally", "A")), True, "🤍"),
    RoleDef(_R.ALPHA_WOLF, "Sói Đầu Đàn", "Alpha Wolf", _T.WOLF,
            "Phá hòa phiếu sói. Một lần cắn để chuyển hóa.",
            "Phiếu của Sói Đầu Đàn là phiếu phá hòa. Một lần/ván cắn một người: biến thành Bán Sói (Bán Sói bị cắn -> thành Sói).",
            (A("wolf_vote", "Chọn nạn nhân", 1, 1, "wolf_target", "A"),
             A("alpha_bite", "Cắn chuyển hóa (1 lần)", 1, 1, "wolf_target", "A")), True, "👑"),
    RoleDef(_R.HALF_WOLF, "Bán Sói", "Half-Wolf", _T.VILLAGE,
            "Thuộc phe Dân Làng cho đến khi bị Sói Đầu Đàn cắn chuyển hóa.",
            "Không có kỹ năng chủ động. Bị đòn cắn hợp lệ của Sói Đầu Đàn -> trở thành Ma Sói thay vì chết.",
            (), False, "🌗"),
    RoleDef(_R.WOLF_SEER, "Sói Tiên Tri", "Wolf Seer", _T.WOLF,
            "Mỗi đêm soi một người để biết vai trò.",
            "Kết quả chỉ gửi riêng bạn (mặc định: vai trò chính xác).",
            (A("wolf_vote", "Chọn nạn nhân", 1, 1, "wolf_target", "A"),
             A("wolf_seer", "Soi một người", 1, 1, "alive_other", "A")), True, "🔮"),
    RoleDef(_R.DEMON_WOLF, "Sói Quỷ", "Demon Wolf", _T.WOLF,
            "Một lần nguyền một người: mất kỹ năng đêm kế tiếp.",
            "Mục tiêu bị nguyền không thể hành động ở đêm kế tiếp. Không nguyền cùng người hai lần.",
            (A("wolf_vote", "Chọn nạn nhân", 1, 1, "wolf_target", "A"),
             A("demon_curse", "Nguyền (1 lần)", 1, 1, "alive_other", "A")), True, "😈"),
    # ---------------- VILLAGE ----------------
    RoleDef(_R.VILLAGER, "Dân Làng Thường", "Villager", _T.VILLAGE,
            "Không có kỹ năng. Dùng lý trí để tìm sói.", "Thảo luận và bỏ phiếu ban ngày.", (), False, "🧑‍🌾"),
    RoleDef(_R.SEER, "Tiên Tri", "Seer", _T.VILLAGE,
            "Mỗi đêm soi một người có phải Ma Sói hay không.",
            "Chỉ trả về phe Ma Sói / không phải (mặc định).",
            (A("seer", "Soi một người", 1, 1, "alive_other", "A"),), False, "🔮"),
    RoleDef(_R.BODYGUARD, "Bảo Vệ", "Bodyguard", _T.VILLAGE,
            "Mỗi đêm bảo vệ một người khỏi đòn sói.",
            "Không bảo vệ cùng người 2 đêm liên tiếp. Tự bảo vệ 1 lần/ván. Chỉ chặn đòn sói thường.",
            (A("bodyguard", "Bảo vệ", 1, 1, "alive_any", "A"),), False, "🛡️"),
    RoleDef(_R.WITCH, "Phù Thủy", "Witch", _T.VILLAGE,
            "Một bình cứu, một bình độc (mỗi bình 1 lần).",
            "Biết nạn nhân của sói trước khi chọn. Có thể dùng một, cả hai hoặc không dùng.",
            (A("witch_save", "Bình cứu", 1, 1, "victims", "B"),
             A("witch_poison", "Bình độc", 1, 1, "alive_other", "B")), False, "🧪"),
    RoleDef(_R.HUNTER, "Thợ Săn", "Hunter", _T.VILLAGE,
            "Khi chết được bắn chết một người.",
            "Có thời gian riêng để chọn; không chọn kịp thì mất lượt.",
            (A("hunter_shot", "Bắn một người", 1, 1, "alive_other", "DEATH"),), False, "🏹"),
    RoleDef(_R.GUARDIAN_OF_LOVE, "Thần Tình Yêu", "Guardian of Love", _T.VILLAGE,
            "Một lần liên kết hai người: một người chết thì người kia chết theo.",
            "Khác Cupid: không tạo phe tình nhân, hai người giữ nguyên phe gốc.",
            (A("guardian_love", "Liên kết hai người", 2, 2, "alive_any", "A"),), False, "💞"),
    RoleDef(_R.ELDER, "Già Làng", "Elder", _T.VILLAGE,
            "Sống sót qua đòn sói thường đầu tiên.",
            "Bị dân làng treo cổ: các role Dân Làng mất kỹ năng (cấu hình).", (), False, "👴"),
    RoleDef(_R.LITTLE_GIRL, "Cô Bé", "Little Girl", _T.VILLAGE,
            "Bí mật nhìn trộm cuộc họp của sói.",
            "Quan sát kín: ít thông tin, rủi ro thấp. Quan sát sâu: nhiều thông tin, dễ bị phát hiện.",
            (A("little_girl_peek", "Nhìn trộm", 1, 1, "mode", "A"),), False, "👧"),
    RoleDef(_R.RELIC_KNIGHT, "Hiệp Sĩ Thánh Tích", "Knight of the Relic", _T.VILLAGE,
            "Một lần thách đấu: trúng sói thì sói chết, trượt thì bị nguyền.",
            "Trượt: không được bỏ phiếu ngày kế tiếp.",
            (A("knight_duel", "Thách đấu (1 lần)", 1, 1, "alive_other", "A"),), False, "⚔️"),
    RoleDef(_R.MEDIUM, "Thầy Đồng", "Medium", _T.VILLAGE,
            "Hỏi người đã chết một câu theo mẫu có sẵn.",
            "Tối đa 3 lần/ván. Câu trả lời do hệ thống sinh từ sự kiện thật.",
            (A("medium_ask", "Gọi hồn", 1, 1, "dead", "A"),), False, "🕯️"),
    RoleDef(_R.DEMIGOD, "Á Thần", "Demigod", _T.VILLAGE,
            "Có hai lớp sinh mệnh.", "Đòn tấn công hợp lệ đầu tiên chỉ làm mất một lớp. Không chống được treo cổ.",
            (), False, "✨"),
    RoleDef(_R.PRIEST, "Giáo Sĩ", "Priest", _T.VILLAGE,
            "Một lần ban phép thanh tẩy/bảo vệ.",
            "Chặn sói, sói trắng, ma cà rồng và đòn cắn chuyển hóa; thanh tẩy dấu cắn ma cà rồng.",
            (A("priest_bless", "Ban phép (1 lần)", 1, 1, "alive_any", "A"),), False, "⛪"),
    RoleDef(_R.TWINS, "Sinh Đôi", "Twins", _T.VILLAGE,
            "Hai người chơi biết nhau từ đầu.", "Khi một người chết, người kia nhận thông báo riêng.", (), False, "👯"),
    RoleDef(_R.BIOLOGIST, "Nhà Sinh Vật Học", "Biologist", _T.VILLAGE,
            "Mỗi đêm nghiên cứu dấu hiệu thú tính của một người.",
            "Kết quả: có / không có / không xác định (ma cà rồng, Bán Sói).",
            (A("biologist", "Nghiên cứu", 1, 1, "alive_other", "A"),), False, "🔬"),
    # ---------------- THIRD / SPECIAL ----------------
    RoleDef(_R.PIED_PIPER, "Kẻ Thổi Sáo", "Pied Piper", _T.PIPER,
            "Mê hoặc tối đa 2 người mỗi đêm.", "Thắng khi mọi người còn sống khác đều bị mê hoặc.",
            (A("piper_charm", "Mê hoặc", 1, 2, "alive_other", "A"),), False, "🎶"),
    RoleDef(_R.THIEF, "Ăn Trộm", "Thief", _T.VILLAGE,
            "Đầu game được chọn một trong hai role dư.", "Hoàn tất trước đêm đầu tiên; role còn lại bị loại.",
            (A("thief_choose", "Chọn role dư", 1, 1, "spare", "S1"),), False, "🦝"),
    RoleDef(_R.IDIOT, "Chán Đời (Thằng Ngốc)", "Village Idiot", _T.VILLAGE,
            "Bị treo cổ lần đầu thì sống sót nhưng mất quyền bỏ phiếu.", "Chết bình thường khi bị sói/độc.",
            (), False, "🤪"),
    RoleDef(_R.TRAITOR, "Kẻ Phản Bội", "Traitor", _T.TRAITOR,
            "Thắng cùng phe Ma Sói nhưng không biết ai là sói.", "Không tham gia bỏ phiếu đêm.", (), False, "🎭"),
    RoleDef(_R.VAMPIRE, "Ma Cà Rồng", "Vampire", _T.VAMPIRE,
            "Mỗi đêm cắn một người, sau 2 đêm biến thành ma cà rồng.",
            "Thắng khi mọi người còn sống đều là ma cà rồng.",
            (A("vampire_bite", "Cắn", 1, 1, "alive_other", "A"),), False, "🧛"),
    RoleDef(_R.CUPID, "Cupid", "Cupid", _T.VILLAGE,
            "Đêm đầu ghép đôi hai người tình.", "Một người chết, người kia chết theo. Khác phe -> tạo phe Tình nhân.",
            (A("cupid_link", "Ghép đôi", 2, 2, "alive_any", "S2"),), False, "💘"),
    RoleDef(_R.STALKER, "Kẻ Săn Đuổi", "Stalker", _T.STALKER,
            "Theo dõi và săn một mục tiêu bí mật.",
            "Biết mục tiêu bí mật từ đầu. Thắng nếu mục tiêu chết và bạn còn sống lúc kết thúc.",
            (A("stalker_follow", "Theo dõi", 1, 1, "alive_other", "A"),), False, "👁️"),
    RoleDef(_R.WEREWOLF_IN_TRANSITION, "Người Hóa Sói", "Werewolf-in-Transition", _T.VILLAGE,
            "Bị sói cắn lần đầu không chết mà nhiễm bệnh, vài đêm sau thành sói.",
            "Được cứu/bảo vệ thì không nhiễm. Khác Bán Sói.", (), False, "🐾"),
]

ROLE_DEFS: dict[Role, RoleDef] = {d.id: d for d in _DEFS}
assert len(ROLE_DEFS) == 29 and set(ROLE_DEFS) == set(Role)


def get_def(role: Role) -> RoleDef:
    return ROLE_DEFS[role]


def team_label(team: Team) -> str:
    return {
        Team.VILLAGE: "Dân Làng", Team.WOLF: "Ma Sói", Team.WHITE_WOLF: "Sói Trắng",
        Team.PIPER: "Kẻ Thổi Sáo", Team.VAMPIRE: "Ma Cà Rồng", Team.STALKER: "Kẻ Săn Đuổi",
        Team.TRAITOR: "Kẻ Phản Bội (phe Sói)", Team.LOVERS: "Tình Nhân",
    }[team]

# ==========================================================================
# models
# ==========================================================================
@dataclass
class DeathRecord:
    user_id: int
    role: str
    team: str
    cause: str
    night: int
    day: int

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class Action:
    actor: int
    kind: str
    targets: list[int] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"actor": self.actor, "kind": self.kind, "targets": list(self.targets), "extra": dict(self.extra)}


@dataclass
class Player:
    user_id: int
    name: str
    seat: int
    role: Optional[Role] = None
    original_role: Optional[Role] = None
    team: Team = Team.VILLAGE
    original_team: Team = Team.VILLAGE
    alive: bool = True
    lives: int = 1
    # passive / status flags
    elder_shield: bool = False
    demigod_shield: bool = False
    idiot_revealed: bool = False
    powers_lost: bool = False
    charmed: bool = False
    vampire_mark_night: Optional[int] = None
    infection_night: Optional[int] = None
    cursed_night: Optional[int] = None       # night number on which actions are blocked
    ever_cursed: bool = False
    vote_ban_day: Optional[int] = None
    lovers_with: Optional[int] = None
    bond_with: list[int] = field(default_factory=list)
    twin_with: Optional[int] = None
    stalker_target: Optional[int] = None
    stalker_done: bool = False
    last_guarded: Optional[int] = None
    self_guard_used: bool = False
    last_white_wolf_night: int = 0
    uses: dict[str, int] = field(default_factory=dict)
    team_history: list[str] = field(default_factory=list)
    death: Optional[DeathRecord] = None

    # --- helpers ---
    @property
    def role_name(self) -> str:
        return get_def(self.role).name if self.role else "?"

    def set_role(self, role: Role, team: Optional[Team] = None) -> None:
        self.role = role
        self.team = team if team is not None else get_def(role).team

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["role"] = self.role.value if self.role else None
        d["original_role"] = self.original_role.value if self.original_role else None
        d["team"] = self.team.value
        d["original_team"] = self.original_team.value
        d["death"] = self.death.to_dict() if self.death else None
        d["bond_with"] = list(self.bond_with)
        d["uses"] = dict(self.uses)
        d["team_history"] = list(self.team_history)
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Player":
        d = dict(d)
        d["role"] = Role(d["role"]) if d.get("role") else None
        d["original_role"] = Role(d["original_role"]) if d.get("original_role") else None
        d["team"] = Team(d["team"])
        d["original_team"] = Team(d["original_team"])
        d["death"] = DeathRecord(**d["death"]) if d.get("death") else None
        return cls(**d)


@dataclass
class NightContext:
    """Facts computed at the end of night stage A, visible to the witch in stage B."""
    victims: list[int] = field(default_factory=list)
    extra_attack: bool = False
    lg_detected: Optional[int] = None
    lg_messages: list[tuple[int, str]] = field(default_factory=list)
    wolf_messages: list[tuple[int, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"victims": list(self.victims), "extra_attack": self.extra_attack, "lg_detected": self.lg_detected,
                "lg_messages": [list(x) for x in self.lg_messages],
                "wolf_messages": [list(x) for x in self.wolf_messages]}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "NightContext":
        return cls(d.get("victims", []), d.get("extra_attack", False), d.get("lg_detected"),
                   [tuple(x) for x in d.get("lg_messages", [])], [tuple(x) for x in d.get("wolf_messages", [])])


@dataclass
class Message:
    to: Optional[int]       # None = public
    text: str


@dataclass
class VictoryResult:
    teams: list[str]
    winners: list[int]
    reason: str
    draw: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"teams": self.teams, "winners": self.winners, "reason": self.reason, "draw": self.draw}


@dataclass
class NightReport:
    night: int
    deaths: list[DeathRecord] = field(default_factory=list)
    messages: list[Message] = field(default_factory=list)
    pending_hunters: list[int] = field(default_factory=list)
    victory: Optional[VictoryResult] = None


@dataclass
class GameState:
    game_id: str
    guild_id: int
    channel_id: int
    host_id: int
    cfg: GameConfig
    players: dict[int, Player] = field(default_factory=dict)
    phase: Phase = Phase.LOBBY
    phase_id: int = 0
    night: int = 0
    day: int = 0
    stage: str = ""
    spare_roles: list[Role] = field(default_factory=list)
    thief_id: Optional[int] = None
    actions: dict[str, Action] = field(default_factory=dict)
    ctx: NightContext = field(default_factory=NightContext)
    lovers: list[int] = field(default_factory=list)
    extra_wolf_attacks: int = 0
    cub_triggered: bool = False
    alpha_in_game: bool = False
    pending_hunters: list[int] = field(default_factory=list)
    hunter_queue_log: list[int] = field(default_factory=list)
    deaths: list[DeathRecord] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)
    victory: Optional[VictoryResult] = None
    started_at: float = 0.0
    ended_at: float = 0.0
    phase_deadline: float = 0.0
    status: str = "lobby"   # lobby | running | ended | interrupted
    rng: random.Random = field(default_factory=random.Random, repr=False)

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex[:8]

    # --- helpers ---
    def alive_players(self) -> list[Player]:
        return [p for p in self.players.values() if p.alive]

    def get(self, uid: int) -> Player:
        return self.players[uid]

    def log(self, kind: str, **data: Any) -> None:
        self.history.append({"t": time.time(), "night": self.night, "day": self.day, "kind": kind, **data})

    def to_dict(self) -> dict[str, Any]:
        return {
            "game_id": self.game_id, "guild_id": self.guild_id, "channel_id": self.channel_id,
            "host_id": self.host_id, "cfg": self.cfg.to_dict(),
            "players": [p.to_dict() for p in self.players.values()],
            "phase": self.phase.value, "phase_id": self.phase_id, "night": self.night, "day": self.day,
            "stage": self.stage, "spare_roles": [r.value for r in self.spare_roles], "thief_id": self.thief_id,
            "actions": {k: a.to_dict() for k, a in self.actions.items()}, "ctx": self.ctx.to_dict(),
            "lovers": list(self.lovers), "extra_wolf_attacks": self.extra_wolf_attacks,
            "cub_triggered": self.cub_triggered, "alpha_in_game": self.alpha_in_game,
            "pending_hunters": list(self.pending_hunters), "hunter_queue_log": list(self.hunter_queue_log),
            "deaths": [d.to_dict() for d in self.deaths], "history": list(self.history),
            "victory": self.victory.to_dict() if self.victory else None,
            "started_at": self.started_at, "ended_at": self.ended_at, "phase_deadline": self.phase_deadline,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "GameState":
        s = cls(game_id=d["game_id"], guild_id=d["guild_id"], channel_id=d["channel_id"],
                host_id=d["host_id"], cfg=GameConfig.from_dict(d["cfg"]))
        for pd in d["players"]:
            p = Player.from_dict(pd)
            s.players[p.user_id] = p
        s.phase = Phase(d["phase"]); s.phase_id = d["phase_id"]; s.night = d["night"]; s.day = d["day"]
        s.stage = d["stage"]; s.spare_roles = [Role(r) for r in d["spare_roles"]]; s.thief_id = d["thief_id"]
        s.actions = {k: Action(**a) for k, a in d["actions"].items()}
        s.ctx = NightContext.from_dict(d["ctx"]); s.lovers = list(d["lovers"])
        s.extra_wolf_attacks = d["extra_wolf_attacks"]; s.cub_triggered = d["cub_triggered"]
        s.alpha_in_game = d["alpha_in_game"]; s.pending_hunters = list(d["pending_hunters"])
        s.hunter_queue_log = list(d["hunter_queue_log"])
        s.deaths = [DeathRecord(**x) for x in d["deaths"]]; s.history = list(d["history"])
        v = d.get("victory")
        s.victory = VictoryResult(**v) if v else None
        s.started_at = d["started_at"]; s.ended_at = d["ended_at"]
        s.phase_deadline = d["phase_deadline"]; s.status = d["status"]
        return s

# ==========================================================================
# role_registry
# ==========================================================================
WOLF_TEAMS = {Team.WOLF, Team.WHITE_WOLF}
HOSTILE_TEAMS = {Team.WOLF, Team.WHITE_WOLF, Team.VAMPIRE, Team.PIPER}

# (role, minimum players). The bot only ever uses this "ultimate" composition and scales it by player count.
_WOLF_UPGRADES = [(Role.WOLF_CUB, 7), (Role.ALPHA_WOLF, 10), (Role.WOLF_SEER, 12), (Role.WHITE_WOLF, 13), (Role.DEMON_WOLF, 14)]
_INDEPENDENT_HOSTILE = [(Role.VAMPIRE, 16), (Role.PIED_PIPER, 18)]
_SPECIALS = [
    (Role.SEER, 3), (Role.WITCH, 4), (Role.BODYGUARD, 5), (Role.HUNTER, 6), (Role.CUPID, 7), (Role.LITTLE_GIRL, 7),
    (Role.ELDER, 8), (Role.THIEF, 13), (Role.TWINS, 14), (Role.IDIOT, 8), (Role.PRIEST, 9), (Role.DEMIGOD, 9),
    (Role.TRAITOR, 9), (Role.HALF_WOLF, 10), (Role.MEDIUM, 10), (Role.BIOLOGIST, 10), (Role.STALKER, 11),
    (Role.GUARDIAN_OF_LOVE, 11), (Role.RELIC_KNIGHT, 11), (Role.WEREWOLF_IN_TRANSITION, 12),
]


def wolf_count(n: int) -> int:
    """About one wolf per four players (never fewer than one)."""
    return max(1, (n + 2) // 4)


def build_role_list(n: int) -> list[Role]:
    """Auto-balanced role list for n players (n >= 3). Includes 2 spare roles when a Thief is present."""
    independents = [r for r, m in _INDEPENDENT_HOSTILE if n >= m]
    w = max(1, wolf_count(n) - len(independents))
    wolves = [Role.WEREWOLF] * w
    slot = 1
    for role, minimum in _WOLF_UPGRADES:
        if n >= minimum and slot < w:
            wolves[slot] = role
            slot += 1
    roles: list[Role] = wolves + independents
    free = n - len(roles) - max(1, n // 6)          # keep some plain villagers
    for role, minimum in _SPECIALS:
        need = 2 if role == Role.TWINS else 1
        if n >= minimum and free >= need:
            roles += [role] * need
            free -= need
    roles += [Role.VILLAGER] * (n - len(roles))
    roles = roles[:n]
    if Role.THIEF in roles:
        roles += [Role.VILLAGER, Role.VILLAGER]
    return roles


def validate_role_list(roles: list[Role], n: int, cfg: GameConfig) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Errors block game start."""
    errors: list[str] = []
    warnings: list[str] = []
    c = Counter(roles)
    expected = n + (2 if c[Role.THIEF] else 0)
    if len(roles) != expected:
        errors.append(f"Tổng số role ({len(roles)}) phải bằng số người chơi ({n})"
                      + (" + 2 role dư cho Ăn Trộm." if c[Role.THIEF] else "."))
    if c[Role.THIEF] > 1:
        errors.append("Chỉ được có tối đa 1 Ăn Trộm.")
    if c[Role.TWINS] not in (0, 2):
        errors.append("Sinh Đôi phải có đúng 2 người (một cặp).")
    for r in (Role.CUPID, Role.ALPHA_WOLF, Role.WHITE_WOLF, Role.PIED_PIPER, Role.STALKER,
              Role.GUARDIAN_OF_LOVE, Role.WITCH):
        if c[r] > 1:
            errors.append(f"Chỉ nên có tối đa 1 {get_def(r).name}.")
    wolves = sum(v for r, v in c.items() if get_def(r).team in WOLF_TEAMS)
    hostile = sum(v for r, v in c.items() if get_def(r).team in HOSTILE_TEAMS)
    if hostile == 0:
        errors.append("Không có phe đối địch nào nên không có điều kiện thắng hợp lệ.")
    if wolves * 2 >= max(n, 1):
        errors.append("Số Sói vượt giới hạn (phải ít hơn một nửa số người chơi).")
    if c[Role.TRAITOR] and wolves == 0:
        errors.append("Kẻ Phản Bội cần có ít nhất một Ma Sói.")
    return errors, warnings


def roles_summary(roles: list[Role]) -> str:
    c = Counter(roles)
    return ", ".join(f"{get_def(r).name} ×{v}" if v > 1 else get_def(r).name for r, v in c.items())

# ==========================================================================
# victory
# ==========================================================================
WOLF_CAMP = {Team.WOLF, Team.TRAITOR}


def camp(team: Team) -> str:
    """Lovers are 'mixed' when their camps differ (wolf side = WOLF+TRAITOR)."""
    return "wolf" if team in WOLF_CAMP else team.value


def lovers_mixed(s: GameState) -> bool:
    if len(s.lovers) != 2:
        return False
    a, b = (s.players[i] for i in s.lovers)
    return camp(a.team) != camp(b.team)


def _team_winners(s: GameState, teams: set[Team]) -> list[int]:
    return [p.user_id for p in s.players.values() if p.team in teams]


def _stalker_cowinners(s: GameState) -> list[int]:
    return [p.user_id for p in s.players.values()
            if p.role == Role.STALKER and p.alive and p.stalker_done]


def evaluate_victory(s: GameState) -> VictoryResult | None:
    alive = s.alive_players()
    if not alive:
        return VictoryResult([], [], "Không còn ai sống sót.", draw=True)

    # 1. Mixed lovers: last two alive.
    if lovers_mixed(s) and len(alive) == 2 and all(p.user_id in s.lovers for p in alive):
        return VictoryResult([Team.LOVERS.value], list(s.lovers) + _stalker_cowinners(s), "Đôi tình nhân là hai người sống cuối cùng.")

    # 2. White wolf: last one alive.
    if len(alive) == 1 and alive[0].team == Team.WHITE_WOLF:
        return VictoryResult([Team.WHITE_WOLF.value], [alive[0].user_id], "Sói Trắng là người sống cuối cùng.")

    # 3. Piper: every other living player is charmed.
    pipers = [p for p in alive if p.role == Role.PIED_PIPER]
    if pipers:
        others = [p for p in alive if p.role != Role.PIED_PIPER]
        if all(p.charmed for p in others):
            ids = [p.user_id for p in pipers] + _stalker_cowinners(s)
            return VictoryResult([Team.PIPER.value], ids, "Mọi người còn sống đã bị mê hoặc.")

    # 4. Vampires: everyone alive is a vampire.
    if all(p.team == Team.VAMPIRE for p in alive):
        return VictoryResult([Team.VAMPIRE.value], _team_winners(s, {Team.VAMPIRE}) + _stalker_cowinners(s),
                             "Mọi người còn sống đều là Ma Cà Rồng.")

    wolves = [p for p in alive if p.team == Team.WOLF]
    blockers = [p for p in alive if p.team in (Team.WHITE_WOLF, Team.VAMPIRE, Team.PIPER)]

    # 5. Wolves: parity reached and no hostile independent alive.
    if wolves and not blockers:
        side = len(wolves) + (len([p for p in alive if p.team == Team.TRAITOR])
                              if s.cfg.traitor_counts_for_parity else 0)
        others = len(alive) - side      # everyone not on the counted wolf side
        if len(wolves) >= others:
            return VictoryResult([Team.WOLF.value, Team.TRAITOR.value],
                                 _team_winners(s, {Team.WOLF, Team.TRAITOR}) + _stalker_cowinners(s),
                                 "Ma Sói đã chiếm ưu thế trong làng.")

    # 6. Village: no hostile faction left alive.
    if not wolves and not blockers:
        return VictoryResult([Team.VILLAGE.value], _team_winners(s, {Team.VILLAGE}) + _stalker_cowinners(s),
                             "Toàn bộ phe đối địch đã bị loại.")

    # 7. Stalemate guard.
    if s.cfg.max_nights and s.night >= s.cfg.max_nights:
        return VictoryResult([], [], "Ván đấu kéo dài quá lâu, hai bên hòa.", draw=True)
    return None

# ==========================================================================
# voting
# ==========================================================================
ABSTAIN = 0


@dataclass
class VoteResult:
    counts: dict[int, int]
    abstain: int
    executed: Optional[int]
    tied: list[int]
    needs_runoff: bool = False


@dataclass
class VoteBox:
    state: GameState
    candidates: list[int]
    voters: list[int]
    votes: dict[int, int] = field(default_factory=dict)     # voter -> target (0 = abstain)
    locked: bool = False

    @classmethod
    def open(cls, s: GameState, candidates: Optional[list[int]] = None) -> "VoteBox":
        voters = [p.user_id for p in s.alive_players() if can_vote(s, p.user_id)]
        cands = candidates if candidates is not None else [p.user_id for p in s.alive_players()]
        return cls(s, list(cands), voters)

    def cast(self, voter: int, target: int) -> None:
        if self.locked:
            raise RuleError("Phiếu bầu đã bị khóa.")
        if voter not in self.voters:
            raise RuleError("Bạn không có quyền bỏ phiếu lúc này.")
        if target == ABSTAIN:
            if not self.state.cfg.allow_abstain:
                raise RuleError("Phòng này không cho bỏ phiếu trắng.")
        elif target not in self.candidates:
            raise RuleError("Mục tiêu không hợp lệ.")
        self.votes[voter] = target

    def weight(self, voter: int) -> int:
        p = self.state.players[voter]
        if p.twin_with is not None and not self.state.players[p.twin_with].alive and self.state.cfg.twin_survivor_gets_power:
            return max(1, self.state.cfg.twin_survivor_vote_weight)
        return 1

    def tally(self) -> VoteResult:
        self.locked = True
        counts: dict[int, int] = {}
        abstain = 0
        for voter, target in self.votes.items():
            w = self.weight(voter)
            if target == ABSTAIN:
                abstain += w
            else:
                counts[target] = counts.get(target, 0) + w
        if not counts:
            return VoteResult(counts, abstain, None, [])
        top = max(counts.values())
        leaders = sorted(t for t, c in counts.items() if c == top)
        if abstain > top:
            return VoteResult(counts, abstain, None, [])
        if len(leaders) == 1:
            return VoteResult(counts, abstain, leaders[0], [])
        return VoteResult(counts, abstain, None, leaders, needs_runoff=self.state.cfg.vote_tie_policy == "runoff")


def can_vote(s: GameState, uid: int) -> bool:
    p = s.players[uid]
    if not p.alive or p.idiot_revealed:
        return False
    if p.vote_ban_day is not None and s.day <= p.vote_ban_day:
        return False
    return True

# ==========================================================================
# effect_resolver
# ==========================================================================
CAUSE_TEXT = {
    D.WOLF_ATTACK.value: "bị Ma Sói cắn", D.WHITE_WOLF_ATTACK.value: "bị Sói Trắng xé xác",
    D.WITCH_POISON.value: "bị đầu độc", D.VAMPIRE_BITE.value: "bị Ma Cà Rồng hút máu",
    D.EXECUTION.value: "bị dân làng treo cổ", D.HUNTER_SHOT.value: "bị Thợ Săn bắn",
    D.ROLE_SPECIAL.value: "bị hạ gục bởi một kỹ năng đặc biệt", D.LOVER_GRIEF.value: "chết vì đau buồn theo người yêu",
    D.BOND.value: "chết theo người được liên kết",
}


class EffectResolver:
    def __init__(self, state: GameState, rng: random.Random | None = None) -> None:
        self.s = state
        self.rng = rng or state.rng
        self._rep = NightReport(state.night)

    # ---------- reporting ----------
    def new_report(self) -> NightReport:
        self._rep = NightReport(self.s.night)
        return self._rep

    def msg(self, to: int | None, text: str) -> None:
        self._rep.messages.append(Message(to, text))

    def name(self, uid: int) -> str:
        return self.s.players[uid].name

    def describe_death(self, rec: DeathRecord) -> str:
        p = self.s.players[rec.user_id]
        text = f"💀 **{p.name}** đã chết"
        if self.s.cfg.reveal_death_cause:
            text += f" ({CAUSE_TEXT.get(rec.cause, rec.cause)})"
        if self.s.cfg.reveal_role_on_death:
            text += f" — vai trò: **{get_def(Role(rec.role)).name}**"
        return text + "."

    # ---------- team helpers ----------
    def wolf_team(self, alive_only: bool = True) -> list[Player]:
        return [p for p in self.s.players.values() if p.team == Team.WOLF and (p.alive or not alive_only)]

    def tell_team(self, team: Team, text: str, exclude: int | None = None) -> None:
        for p in self.s.alive_players():
            if p.team == team and p.user_id != exclude:
                self.msg(p.user_id, text)

    # ---------- damage ----------
    def absorb(self, p: Player, cause: str) -> bool:
        """Return True if a life/shield absorbed the damage (target survives)."""
        cfg = self.s.cfg
        if p.role == Role.ELDER and p.elder_shield and cause == D.WOLF_ATTACK.value:
            p.elder_shield = False
            self.msg(p.user_id, "🛡️ Bạn vừa bị Ma Sói tấn công nhưng **Già Làng** sống sót! Lớp chống chịu đã mất.")
            return True
        if p.role == Role.DEMIGOD:
            if cfg.demigod_mode == "two_lives" and p.lives > 1 and cause in cfg.demigod_absorbs:
                p.lives -= 1
                self.msg(p.user_id, "✨ Bạn bị tấn công nhưng **Á Thần** sống sót! Bạn đã mất một lớp sinh mệnh.")
                return True
            if cfg.demigod_mode == "wolf_immunity" and p.demigod_shield and cause == D.WOLF_ATTACK.value:
                p.demigod_shield = False
                self.msg(p.user_id, "✨ Bạn miễn nhiễm với đòn sói lần này (đã dùng hết).")
                return True
        return False

    def damage(self, uid: int, cause: str) -> bool:
        """Apply damage honouring absorbs. Returns True if the target died."""
        p = self.s.players[uid]
        if not p.alive:
            return False
        if self.absorb(p, cause):
            return False
        self.kill(uid, cause)
        return True

    # ---------- kill queue ----------
    def kill(self, uid: int, cause: str) -> None:
        q: deque[tuple[int, str]] = deque([(uid, cause)])
        while q:
            vid, why = q.popleft()
            p = self.s.players[vid]
            if not p.alive:
                continue                      # never process a death twice
            p.alive = False
            rec = DeathRecord(vid, p.role.value, p.team.value, why, self.s.night, self.s.day)
            p.death = rec
            self.s.deaths.append(rec)
            self._rep.deaths.append(rec)
            self.s.log("death", user=vid, cause=why, role=p.role.value)
            # chain: lovers
            if p.lovers_with is not None and self.s.players[p.lovers_with].alive:
                self.msg(p.lovers_with, f"💔 Người yêu của bạn (**{p.name}**) đã chết. Bạn chết theo.")
                q.append((p.lovers_with, D.LOVER_GRIEF.value))
            for b in p.bond_with:
                if self.s.players[b].alive:
                    self.msg(b, f"🔗 Người được liên kết với bạn (**{p.name}**) đã chết. Bạn chết theo.")
                    q.append((b, D.BOND.value))
            # twins
            if p.twin_with is not None and self.s.players[p.twin_with].alive:
                self.msg(p.twin_with, f"👯 Anh/chị em sinh đôi của bạn (**{p.name}**) đã chết.")
            # wolf cub revenge (once)
            if p.role == Role.WOLF_CUB and not self.s.cub_triggered:
                self.s.cub_triggered = True
                self.s.extra_wolf_attacks += 1
            # hunter
            if (p.role == Role.HUNTER and not p.powers_lost and self.s.cfg.hunter_triggers_on_any_death
                    and vid not in self.s.pending_hunters):
                self.s.pending_hunters.append(vid)
                self.s.hunter_queue_log.append(vid)
            # stalker mission
            for sp in self.s.players.values():
                if sp.role == Role.STALKER and sp.alive and sp.stalker_target == vid:
                    sp.stalker_done = True
                    self.msg(sp.user_id, "🎯 Mục tiêu bí mật của bạn đã chết. Hãy sống sót đến hết ván!")

    # ---------- conversions ----------
    def convert_to_wolf(self, p: Player, reason: str) -> None:
        old = p.team
        keep = self.s.cfg.transition_keeps_role_name and p.role == Role.WEREWOLF_IN_TRANSITION
        p.set_role(p.role if keep else Role.WEREWOLF, Team.WOLF)
        p.infection_night = None
        p.team_history.append(Team.WOLF.value)
        self.s.log("convert", user=p.user_id, frm=old.value, to="wolf", why=reason)
        mates = [w for w in self.wolf_team() if w.user_id != p.user_id]
        listing = ", ".join(f"**{w.name}**" for w in mates) or "(không còn ai)"
        self.msg(p.user_id, f"🐺 {reason} Bạn đã trở thành **Ma Sói**! Đồng đội: {listing}. Từ đêm sau bạn tham gia bỏ phiếu của bầy.")
        if self.s.cfg.wolves_know_each_other:
            for w in mates:
                self.msg(w.user_id, f"🐺 **{p.name}** đã gia nhập bầy sói.")

    def convert_to_vampire(self, p: Player) -> None:
        p.set_role(Role.VAMPIRE, Team.VAMPIRE)
        p.vampire_mark_night = None
        p.team_history.append(Team.VAMPIRE.value)
        self.s.log("convert", user=p.user_id, to="vampire")
        mates = [v for v in self.s.alive_players() if v.team == Team.VAMPIRE and v.user_id != p.user_id]
        listing = ", ".join(f"**{v.name}**" for v in mates) if self.s.cfg.vampires_know_each_other else "(không biết)"
        self.msg(p.user_id, f"🧛 Dấu cắn đã hoàn tất: bạn trở thành **Ma Cà Rồng**! Đồng loại: {listing or '(chưa có)'}.")
        if self.s.cfg.vampires_know_each_other:
            for v in mates:
                self.msg(v.user_id, f"🧛 **{p.name}** vừa biến thành Ma Cà Rồng.")

    # ---------- victory ----------
    def finish(self, rep: NightReport) -> NightReport:
        rep.pending_hunters = list(self.s.pending_hunters)
        if not self.s.pending_hunters:
            res = evaluate_victory(self.s)
            if res:
                self.s.victory = res
                rep.victory = res
        return rep

# ==========================================================================
# night_actions
# ==========================================================================
WOLF_VOTE_SPEC = ActionSpec("wolf_vote", "Chọn nạn nhân", 1, 1, "wolf_target", "A")
MEDIUM_QUESTIONS = {
    "team": "Bạn thuộc phe nào?",
    "cause": "Bạn chết vì nguyên nhân gì?",
    "wolf": "Bạn có phải Ma Sói không?",
}
LG_MODES = {1: "covert", 2: "deep"}
WOLFISH = (Team.WOLF, Team.WHITE_WOLF)


def akey(actor: int, kind: str) -> str:
    return f"{actor}:{kind}"


@dataclass
class Effect:
    type: str
    source: Optional[int]
    target: int
    priority: int
    extra: dict = field(default_factory=dict)

    @property
    def sort_key(self) -> tuple:
        return (self.priority, self.source or 0, self.target)


class NightResolver(EffectResolver):
    # ================= availability =================
    def specs_for(self, p: Player) -> list[ActionSpec]:
        specs = list(get_def(p.role).actions)
        if p.team == Team.WOLF and not any(sp.kind == "wolf_vote" for sp in specs):
            specs.insert(0, WOLF_VOTE_SPEC)
        return specs

    def stage_of(self, spec: ActionSpec, p: Player) -> str:
        if spec.kind == "guardian_love" and self.s.cfg.guardian_bond_acts_first_night:
            return "S2"
        return spec.stage

    def unavailable_reason(self, p: Player, spec: ActionSpec) -> Optional[str]:
        s, cfg, k = self.s, self.s.cfg, spec.kind
        if not p.alive:
            return "Bạn đã chết."
        if spec.stage not in ("S1", "S2") and p.cursed_night == s.night:
            return "🌑 Bạn đang bị nguyền nên không thể dùng kỹ năng đêm nay."
        if p.powers_lost and p.team == Team.VILLAGE and k not in ("thief_choose", "cupid_link"):
            return "Kỹ năng của Dân Làng đã bị mất."
        u = p.uses
        if k == "white_wolf_kill":
            if s.night % max(1, cfg.white_wolf_interval) != 0:
                return "Đêm nay chưa đến lượt đòn riêng của Sói Trắng."
        elif k == "alpha_bite" and u.get("alpha_bite", 0) >= cfg.alpha_bite_uses:
            return "Bạn đã dùng hết đòn cắn chuyển hóa."
        elif k == "demon_curse" and u.get("curse", 0) >= cfg.demon_curse_uses:
            return "Bạn đã dùng lời nguyền."
        elif k == "knight_duel" and u.get("duel", 0) >= 1:
            return "Bạn đã dùng lượt thách đấu."
        elif k == "priest_bless" and u.get("priest", 0) >= 1:
            return "Bạn đã dùng phép thanh tẩy."
        elif k == "guardian_love" and u.get("bond", 0) >= 1:
            return "Bạn đã liên kết hai người rồi."
        elif k == "cupid_link" and u.get("cupid", 0) >= 1:
            return "Bạn đã ghép đôi rồi."
        elif k == "medium_ask":
            if u.get("medium", 0) >= cfg.medium_uses:
                return "Bạn đã hết lượt gọi hồn."
            if not any(not q.alive for q in s.players.values()):
                return "Chưa có ai chết để gọi hồn."
        elif k == "biologist" and cfg.biologist_uses and u.get("bio", 0) >= cfg.biologist_uses:
            return "Bạn đã hết lượt nghiên cứu."
        elif k == "witch_save":
            if u.get("save", 0) >= 1:
                return "Bình cứu đã hết."
            if not s.ctx.victims:
                return "Đêm nay không có nạn nhân để cứu."
        elif k == "witch_poison" and u.get("poison", 0) >= 1:
            return "Bình độc đã hết."
        elif k == "wolf_vote" and not (p.team == Team.WOLF or p.role == Role.WHITE_WOLF):
            return "Bạn không thuộc bầy sói."
        return None

    def options(self, p: Player, spec: ActionSpec) -> list[tuple[int, str]]:
        """Valid target choices as (id, label)."""
        s, cfg = self.s, self.s.cfg
        alive = s.alive_players()
        pool = spec.pool
        if pool == "alive_other":
            res = [q for q in alive if q.user_id != p.user_id]
            if spec.kind == "alpha_bite":
                res = [q for q in res if q.team not in WOLFISH]
            if spec.kind == "demon_curse":
                res = [q for q in res if not q.ever_cursed]
            if spec.kind == "piper_charm":
                res = [q for q in res if not q.charmed]
            if spec.kind == "vampire_bite":
                res = [q for q in res if q.team != Team.VAMPIRE]
            return [(q.user_id, q.name) for q in res]
        if pool == "alive_any":
            res = list(alive)
            if spec.kind == "bodyguard":
                res = [q for q in res if q.user_id != p.last_guarded
                       and not (q.user_id == p.user_id and cfg.bodyguard_self_guard_once and p.self_guard_used)]
            elif spec.kind == "priest_bless" and not cfg.priest_self:
                res = [q for q in res if q.user_id != p.user_id]
            elif spec.kind == "guardian_love" and not cfg.guardian_self_bond:
                res = [q for q in res if q.user_id != p.user_id]
            elif spec.kind == "cupid_link" and not cfg.cupid_can_pick_self:
                res = [q for q in res if q.user_id != p.user_id]
            return [(q.user_id, q.name) for q in res]
        if pool == "wolf_target":
            res = [q for q in alive if q.user_id != p.user_id]
            if spec.kind == "alpha_bite":
                res = [q for q in res if q.team not in WOLFISH]
            elif not cfg.wolf_can_target_wolf:
                res = [q for q in res if q.team not in WOLFISH]
            return [(q.user_id, q.name) for q in res]
        if pool == "wolf_ally":
            return [(q.user_id, q.name) for q in alive if q.team == Team.WOLF and q.user_id != p.user_id]
        if pool == "dead":
            return [(q.user_id, q.name) for q in s.players.values() if not q.alive]
        if pool == "victims":
            res = [self.s.players[v] for v in s.ctx.victims]
            if not cfg.witch_self_save:
                res = [q for q in res if q.user_id != p.user_id]
            return [(q.user_id, q.name) for q in res]
        if pool == "spare":
            return [(i, get_def(r).name) for i, r in enumerate(s.spare_roles)]
        if pool == "mode":
            if cfg.little_girl_mode == "classic":
                return [(1, "Quan sát")]
            return [(1, "Quan sát kín (ít thông tin, ít rủi ro)"), (2, "Quan sát sâu (nhiều thông tin, dễ bị lộ)")]
        return []

    def prompts_for(self, uid: int) -> list[tuple[ActionSpec, list[tuple[int, str]], Optional[str]]]:
        """(spec, options, blocked_reason) for every action the player could use in the current stage."""
        s = self.s
        p = s.players[uid]
        if not p.alive:
            return []
        out = []
        for spec in self.specs_for(p):
            if spec.stage == "DEATH" or self.stage_of(spec, p) != s.stage:
                continue
            reason = self.unavailable_reason(p, spec)
            opts = [] if reason else self.options(p, spec)
            if not reason and not opts:
                reason = "Không có mục tiêu hợp lệ."
            out.append((spec, opts, reason))
        return out

    # ================= submission =================
    def submit(self, actor: int, kind: str, targets: list[int], extra: Optional[dict] = None) -> Action:
        s = self.s
        p = s.players.get(actor)
        if p is None:
            raise RuleError("Bạn không ở trong ván này.")
        if s.phase not in (Phase.NIGHT, Phase.SETUP):
            raise RuleError("Hiện không phải lúc dùng kỹ năng.")
        spec = next((sp for sp in self.specs_for(p) if sp.kind == kind), None)
        if spec is None:
            raise RuleError("Bạn không có kỹ năng này.")
        if self.stage_of(spec, p) != s.stage:
            raise RuleError("Chưa đến (hoặc đã qua) lượt dùng kỹ năng này.")
        reason = self.unavailable_reason(p, spec)
        if reason:
            raise RuleError(reason)
        targets = list(targets)
        if len(set(targets)) != len(targets):
            raise RuleError("Không được chọn trùng mục tiêu.")
        n_max = spec.n_max
        if kind == "wolf_vote" and s.ctx.extra_attack:
            n_max = 2
        if kind == "piper_charm":
            n_max = min(n_max, self.s.cfg.piper_per_night)
        if not (spec.n_min <= len(targets) <= n_max):
            raise RuleError(f"Cần chọn từ {spec.n_min} đến {n_max} mục tiêu.")
        valid = {i for i, _ in self.options(p, spec)}
        if any(t not in valid for t in targets):
            raise RuleError("Mục tiêu không hợp lệ.")
        extra = dict(extra or {})
        if kind == "medium_ask":
            if extra.get("q") not in MEDIUM_QUESTIONS:
                raise RuleError("Câu hỏi không hợp lệ.")
        if kind == "little_girl_peek" and s.cfg.little_girl_mode != "classic" and targets[0] not in LG_MODES:
            raise RuleError("Chế độ quan sát không hợp lệ.")
        a = Action(actor, kind, targets, extra)
        s.actions[akey(actor, kind)] = a
        s.log("action", actor=actor, action=kind, targets=targets)
        return a

    def withdraw(self, actor: int, kind: str) -> None:
        self.s.actions.pop(akey(actor, kind), None)

    def acts(self, kind: str) -> list[Action]:
        return sorted((a for a in self.s.actions.values() if a.kind == kind), key=lambda a: a.actor)

    # ================= stage A end: wolves + little girl =================
    def _tiebreak_holder(self, voters: list[Player]) -> Optional[Player]:
        alpha = next((p for p in voters if p.role == Role.ALPHA_WOLF), None)
        if alpha:
            return alpha
        if self.s.alpha_in_game and voters:       # alpha died -> stable heir = lowest seat
            return sorted(voters, key=lambda p: p.seat)[0]
        return None

    def _team_vote(self, kind: str, voters: list[Player], slot: int, exclude: set[int], wolves: bool) -> Optional[int]:
        counts: Counter[int] = Counter()
        votes: dict[int, int] = {}
        for v in voters:
            a = self.s.actions.get(akey(v.user_id, kind))
            if a and len(a.targets) > slot:
                t = a.targets[slot]
                if t not in exclude and self.s.players[t].alive:
                    counts[t] += 1
                    votes[v.user_id] = t
        if not counts:
            return None
        top = max(counts.values())
        leaders = sorted(t for t, c in counts.items() if c == top)
        if len(leaders) == 1:
            return leaders[0]
        if not wolves:
            return None
        policy = self.s.cfg.wolf_tie_policy
        if policy == "random":
            return self.rng.choice(leaders)
        if policy == "alpha_then_none":
            holder = self._tiebreak_holder(voters)
            if holder and votes.get(holder.user_id) in leaders:
                return votes[holder.user_id]
        return None

    def wolf_voters(self) -> list[Player]:
        return [p for p in self.s.alive_players() if (p.team == Team.WOLF or p.role == Role.WHITE_WOLF)
                and p.cursed_night != self.s.night]

    def end_stage_a(self) -> NightContext:
        s, ctx = self.s, self.s.ctx
        voters = self.wolf_voters()
        v0 = self._team_vote("wolf_vote", voters, 0, set(), True)
        victims: list[int] = [v0] if v0 else []
        if ctx.extra_attack:
            v1 = self._team_vote("wolf_vote", voters, 1, {v0} if v0 else set(), True)
            if v1:
                victims.append(v1)
        ctx.victims = victims
        self._little_girl(ctx)
        s.stage = "B"
        return ctx

    def _little_girl(self, ctx: NightContext) -> None:
        cfg, s = self.s.cfg, self.s
        wolves = [p for p in s.alive_players() if p.team in WOLFISH]
        for a in self.acts("little_girl_peek"):
            lg = s.players[a.actor]
            if not lg.alive:
                continue
            mode = "classic" if cfg.little_girl_mode == "classic" else LG_MODES.get(a.targets[0], "covert")
            lines = [f"👧 Bạn hé mắt nhìn trộm... Có **{len(wolves)}** sói đang họp."]
            names = [w.name for w in wolves]
            if mode == "classic":
                if names and self.rng.random() < cfg.little_girl_classic_name_chance:
                    lines.append(f"Bạn thoáng thấy: **{self.rng.choice(names)}**.")
                chance = cfg.little_girl_classic_detect_chance
            elif mode == "deep":
                shown = self.rng.sample(names, min(2, len(names)))
                if shown:
                    lines.append("Bạn nhìn rõ: " + ", ".join(f"**{n}**" for n in shown) + ".")
                chance = cfg.little_girl_deep_detect_chance
            else:
                chance = cfg.little_girl_covert_detect_chance
            ctx.lg_messages.append((lg.user_id, "\n".join(lines)))
            if cfg.little_girl_detectable and self.rng.random() < chance:
                ctx.lg_detected = lg.user_id
                for w in wolves:
                    ctx.wolf_messages.append((w.user_id, f"👀 Bầy sói phát hiện kẻ rình mò: **{lg.name}** là Cô Bé!"))
                if cfg.little_girl_detect_effect == "redirect" and ctx.victims:
                    ctx.victims[0] = lg.user_id
                    ctx.wolf_messages.append((wolves[0].user_id, "🩸 Bầy sói chuyển mục tiêu sang Cô Bé."))

    # ================= info helpers =================
    def seen_as_wolf(self, t: Player) -> bool:
        cfg = self.s.cfg
        return (t.team in WOLFISH or (t.role == Role.HALF_WOLF and cfg.half_wolf_seen_as_wolf)
                or (t.team == Team.TRAITOR and cfg.traitor_seen_as_wolf))

    def _seer_text(self, t: Player) -> str:
        if self.s.cfg.seer_reveals_role:
            return f"🔮 **{t.name}** là **{t.role_name}**."
        return f"🔮 **{t.name}** " + ("**thuộc phe Ma Sói**." if self.seen_as_wolf(t) else "**không** thuộc phe Ma Sói.")

    def _bio_text(self, t: Player) -> str:
        if t.team in WOLFISH or t.infection_night is not None:
            res = "Có dấu hiệu thú tính"
        elif t.role == Role.HALF_WOLF or t.team == Team.VAMPIRE or t.vampire_mark_night is not None:
            res = "Kết quả không xác định"
        else:
            res = "Không có dấu hiệu thú tính"
        return f"🔬 **{t.name}**: {res}."

    def _medium_text(self, dead: Player, q: str) -> str:
        rec = dead.death
        if q == "team":
            ans = team_label(Team(rec.team))
        elif q == "cause":
            ans = CAUSE_TEXT.get(rec.cause, rec.cause)
        else:
            ans = "Có" if Team(rec.team) in WOLFISH else "Không"
        return f"🕯️ Hồn của **{dead.name}** trả lời — *{MEDIUM_QUESTIONS[q]}* → **{ans}**."

    # ================= night resolution =================
    def _info_phase(self) -> None:
        s = self.s
        moved = {a.actor for a in s.actions.values() if a.targets and a.kind not in ("witch_save",)}
        for a in self.acts("seer"):
            self.msg(a.actor, self._seer_text(s.players[a.targets[0]]))
        for a in self.acts("wolf_seer"):
            t = s.players[a.targets[0]]
            txt = (f"🔮 **{t.name}** là **{t.role_name}**." if s.cfg.wolf_seer_mode == "role"
                   else f"🔮 **{t.name}** thuộc phe **{team_label(t.team)}**.")
            self.msg(a.actor, txt)
        for a in self.acts("biologist"):
            s.players[a.actor].uses["bio"] = s.players[a.actor].uses.get("bio", 0) + 1
            self.msg(a.actor, self._bio_text(s.players[a.targets[0]]))
        for a in self.acts("medium_ask"):
            me = s.players[a.actor]
            me.uses["medium"] = me.uses.get("medium", 0) + 1
            self.msg(a.actor, self._medium_text(s.players[a.targets[0]], a.extra["q"]))
        for a in self.acts("stalker_follow"):
            t = s.players[a.targets[0]]
            self.msg(a.actor, f"👁️ **{t.name}** " + ("đã rời nhà trong đêm." if t.user_id in moved else "ở yên trong nhà cả đêm."))

    def _status_effects(self) -> tuple[set[int], set[int], set[int]]:
        s, n = self.s, self.s.night
        guarded: set[int] = set()
        blessed: set[int] = set()
        saved: set[int] = set()
        for a in self.acts("demon_curse"):
            t = s.players[a.targets[0]]
            s.players[a.actor].uses["curse"] = s.players[a.actor].uses.get("curse", 0) + 1
            t.cursed_night = n + 1
            t.ever_cursed = True
            self.msg(t.user_id, "🌑 Một lời nguyền đè lên bạn: **kỹ năng đêm sau của bạn sẽ bị khóa**.")
        for a in self.acts("piper_charm"):
            for tid in a.targets:
                t = s.players[tid]
                t.charmed = True
                self.msg(tid, "🎶 Bạn nghe thấy một giai điệu mê hoặc... Bạn đã bị **mê hoặc** (không rõ bởi ai).")
        acted_bg = set()
        for a in self.acts("bodyguard"):
            bg = s.players[a.actor]
            guarded.add(a.targets[0])
            bg.last_guarded = a.targets[0]
            if a.targets[0] == bg.user_id:
                bg.self_guard_used = True
            acted_bg.add(a.actor)
        for p in s.alive_players():
            if p.role == Role.BODYGUARD and p.user_id not in acted_bg:
                p.last_guarded = None
        for a in self.acts("priest_bless"):
            t = s.players[a.targets[0]]
            s.players[a.actor].uses["priest"] = 1
            blessed.add(t.user_id)
            if t.vampire_mark_night is not None or t.infection_night is not None:
                t.vampire_mark_night = None
                t.infection_night = None
                self.msg(t.user_id, "✨ Một phép thanh tẩy đã xóa sạch dấu ấn đen tối trên người bạn.")
        for a in self.acts("guardian_love"):
            if s.players[a.actor].uses.get("bond", 0) < 1:
                self.link_bond(a.actor, a.targets)
        for a in self.acts("witch_save"):
            s.players[a.actor].uses["save"] = 1
            saved.add(a.targets[0])
        return guarded, blessed, saved

    def link_bond(self, actor: int, targets: list[int]) -> None:
        s = self.s
        a, b = s.players[targets[0]], s.players[targets[1]]
        s.players[actor].uses["bond"] = 1
        a.bond_with.append(b.user_id)
        b.bond_with.append(a.user_id)
        for x, y in ((a, b), (b, a)):
            self.msg(x.user_id, "💞 Một phép liên kết đã gắn bạn với một người khác. Nếu một trong hai chết, người kia cũng chết.")

    def _build_effects(self) -> list[Effect]:
        s, n = self.s, self.s.night
        eff: list[Effect] = []
        for a in self.acts("alpha_bite"):
            s.players[a.actor].uses["alpha_bite"] = s.players[a.actor].uses.get("alpha_bite", 0) + 1
            eff.append(Effect(D.ALPHA_BITE.value, a.actor, a.targets[0], 10))
        for a in self.acts("knight_duel"):
            s.players[a.actor].uses["duel"] = 1
            eff.append(Effect(D.ROLE_SPECIAL.value, a.actor, a.targets[0], 15, {"duel": True}))
        for a in self.acts("white_wolf_kill"):
            s.players[a.actor].last_white_wolf_night = n
            eff.append(Effect(D.WHITE_WOLF_ATTACK.value, a.actor, a.targets[0], 20))
        for i, v in enumerate(s.ctx.victims):
            eff.append(Effect(D.WOLF_ATTACK.value, None, v, 30 + i, {"extra": i == 1}))
        voters = [p for p in s.alive_players() if p.team == Team.VAMPIRE and p.cursed_night != n]
        vt = self._team_vote("vampire_bite", voters, 0, set(), False)
        if vt:
            eff.append(Effect(D.VAMPIRE_BITE.value, None, vt, 40))
        for a in self.acts("witch_poison"):
            s.players[a.actor].uses["poison"] = 1
            eff.append(Effect(D.WITCH_POISON.value, a.actor, a.targets[0], 50))
        return sorted(eff, key=lambda e: e.sort_key)

    def _blocked(self, e: Effect, guarded: set[int], blessed: set[int], saved: set[int]) -> bool:
        cfg = self.s.cfg
        if e.target in blessed and e.type in cfg.priest_blocks:
            return True
        if e.target in guarded:
            if e.type == D.VAMPIRE_BITE.value and "bodyguard" in cfg.vampire_bite_blockers:
                return True
            if e.type in cfg.bodyguard_blocks and not (e.extra.get("extra") and not cfg.cub_extra_attack_blockable):
                return True
        if e.target in saved and e.type in (D.WOLF_ATTACK.value, D.ALPHA_BITE.value):
            return True
        return False

    def _run_effects(self, effects: list[Effect], guarded: set[int], blessed: set[int], saved: set[int]) -> None:
        s, n, cfg = self.s, self.s.night, self.s.cfg
        converted: set[int] = set()
        for e in effects:
            t = s.players[e.target]
            if not t.alive:
                continue
            if self._blocked(e, guarded, blessed, saved):
                if e.type == D.ALPHA_BITE.value and e.source:
                    self.msg(e.source, "🐺 Đòn cắn chuyển hóa của bạn bị cản lại.")
                if e.extra.get("duel") and e.source:
                    self.msg(e.source, "⚔️ Cuộc thách đấu bị cản lại.")
                continue
            if e.type == D.ALPHA_BITE.value:
                if t.team not in (Team.VILLAGE, Team.TRAITOR):
                    self.msg(e.source, f"🐺 Đòn cắn lên **{t.name}** không có tác dụng.")
                    continue
                converted.add(t.user_id)
                if t.role == Role.HALF_WOLF or cfg.alpha_bite_mode == "direct_wolf":
                    self.convert_to_wolf(t, "Bạn bị Sói Đầu Đàn cắn chuyển hóa.")
                else:
                    t.set_role(Role.HALF_WOLF)
                    self.msg(t.user_id, "🌗 Bạn bị cắn... và đã trở thành **Bán Sói**. Hiện bạn vẫn thuộc phe Dân Làng.")
                self.msg(e.source, f"🐺 Đòn cắn lên **{t.name}** đã thành công.")
            elif e.type == D.WOLF_ATTACK.value:
                if t.user_id in converted:
                    continue
                if t.role == Role.WEREWOLF_IN_TRANSITION and t.infection_night is None and t.team == Team.VILLAGE:
                    t.infection_night = n
                    self.msg(t.user_id, "🐾 Bạn bị sói cắn nhưng không chết. Bạn đã **nhiễm bệnh** và sẽ hóa sói sau vài đêm.")
                    continue
                self.damage(t.user_id, D.WOLF_ATTACK.value)
            elif e.type == D.ROLE_SPECIAL.value and e.extra.get("duel"):
                if t.team in WOLFISH:
                    self.msg(e.source, f"⚔️ **{t.name}** là Ma Sói! Bạn đã hạ gục hắn.")
                    if self.damage(t.user_id, D.ROLE_SPECIAL.value):
                        s.log("skill_kill", source=e.source, target=t.user_id, cause=e.type)
                else:
                    k = s.players[e.source]
                    k.vote_ban_day = n + max(1, cfg.knight_curse_days) - 1
                    self.msg(e.source, f"⚔️ **{t.name}** không phải Ma Sói. Bạn bị nguyền: **không được bỏ phiếu** vào ngày kế tiếp.")
            elif e.type == D.VAMPIRE_BITE.value:
                if t.team == Team.VAMPIRE:
                    continue
                if t.vampire_mark_night is None:
                    t.vampire_mark_night = n
                    self.msg(t.user_id, "🧛 Cổ bạn nhói đau — bạn mang **dấu cắn ma cà rồng**.")
            else:
                if self.damage(t.user_id, e.type) and e.source is not None:
                    s.log("skill_kill", source=e.source, target=t.user_id, cause=e.type)

    def process_conversions(self) -> None:
        s, n, cfg = self.s, self.s.night, self.s.cfg
        for p in s.alive_players():
            if p.vampire_mark_night is not None and n - p.vampire_mark_night >= cfg.vampire_turn_delay_nights:
                self.convert_to_vampire(p)
            elif p.infection_night is not None and n - p.infection_night >= cfg.infection_delay_nights:
                self.convert_to_wolf(p, "Căn bệnh đã hoàn tất.")

    def resolve_night(self) -> NightReport:
        s = self.s
        rep = self.new_report()
        for uid, text in list(s.ctx.lg_messages) + list(s.ctx.wolf_messages):
            self.msg(uid, text)
        self._info_phase()
        guarded, blessed, saved = self._status_effects()
        effects = self._build_effects()
        s.log("effects", effects=[(e.type, e.source, e.target) for e in effects])
        self._run_effects(effects, guarded, blessed, saved)
        self.process_conversions()
        s.stage = ""
        return self.finish(rep)

    # ================= witch helpers =================
    def witch_candidates(self) -> list[Player]:
        out = []
        for p in self.s.alive_players():
            if p.role != Role.WITCH:
                continue
            specs = [sp for sp in self.specs_for(p) if sp.stage == "B"]
            if any(self.unavailable_reason(p, sp) is None and self.options(p, sp) for sp in specs):
                out.append(p)
        return out

# ==========================================================================
# game_engine
# ==========================================================================
class GameEngine(NightResolver):
    def __init__(self, state: GameState, rng: Optional[random.Random] = None) -> None:
        super().__init__(state, rng or random.Random())
        self.vote_box: Optional[VoteBox] = None
        self._runoff_used = False

    # ---------- construction ----------
    @classmethod
    def create(cls, game_id: str, guild_id: int, channel_id: int, host_id: int, cfg: GameConfig,
               players: list[tuple[int, str]], seed: Optional[int] = None) -> "GameEngine":
        s = GameState(game_id, guild_id, channel_id, host_id, cfg)
        for seat, (uid, name) in enumerate(players):
            s.players[uid] = Player(uid, name, seat)
        eng = cls(s, random.Random(seed))
        s.rng = eng.rng
        return eng

    # ---------- dealing ----------
    def deal_roles(self, roles: Optional[list[Role]] = None) -> None:
        s, cfg = self.s, self.s.cfg
        n = len(s.players)
        if roles is None:
            roles = build_role_list(n)
        errors, _ = validate_role_list(roles, n, cfg)
        if errors:
            raise RuleError("; ".join(errors))
        pool = list(roles)
        has_thief = Role.THIEF in pool
        for _ in range(200):
            self.rng.shuffle(pool)
            if not has_thief:
                break
            spare = pool[n:]
            if any(r in (Role.TWINS, Role.THIEF) for r in spare):
                continue
            if cfg.thief_avoid_two_wolves and all(get_def(r).team in WOLFISH for r in spare):
                continue
            break
        order = sorted(s.players.values(), key=lambda p: p.seat)
        for p, role in zip(order, pool[:n]):
            self._assign(p, role)
        s.spare_roles = pool[n:] if has_thief else []
        s.thief_id = next((p.user_id for p in order if p.role == Role.THIEF), None)
        twins = [p for p in order if p.role == Role.TWINS]
        if len(twins) == 2:
            twins[0].twin_with, twins[1].twin_with = twins[1].user_id, twins[0].user_id
        s.alpha_in_game = any(p.role == Role.ALPHA_WOLF for p in order)
        for p in order:
            self._init_role_state(p)
        s.log("deal", roles={p.user_id: p.role.value for p in order}, spare=[r.value for r in s.spare_roles])

    def _assign(self, p: Player, role: Role) -> None:
        p.set_role(role)
        p.original_role, p.original_team = role, p.team
        p.team_history = [p.team.value]

    def _init_role_state(self, p: Player) -> None:
        cfg = self.s.cfg
        p.lives, p.elder_shield, p.demigod_shield = 1, False, False
        if p.role == Role.ELDER:
            p.elder_shield = True
        elif p.role == Role.DEMIGOD:
            p.lives = 2 if cfg.demigod_mode == "two_lives" else 1
            p.demigod_shield = cfg.demigod_mode == "wolf_immunity"
        elif p.role == Role.STALKER:
            others = [q.user_id for q in self.s.players.values() if q.user_id != p.user_id]
            p.stalker_target = self.rng.choice(others) if others else None

    def role_card_text(self, uid: int) -> str:
        """Private DM text: role description + the teammates this player is allowed to know."""
        s, cfg = self.s, self.s.cfg
        p = s.players[uid]
        d = get_def(p.role)
        lines = ["# 🎴 VAI TRÒ CỦA BẠN", f"## {d.emoji} {d.name}", f"**Phe:** {team_label(p.team)}", "",
                 d.summary, f"> {d.rules}", ""]
        mates = lambda f: ", ".join(f"**{q.name}**" for q in s.players.values() if f(q) and q.user_id != uid)
        if p.team == Team.WOLF and cfg.wolves_know_each_other:
            lines.append("🐺 Đồng đội sói: " + (mates(lambda q: q.team in WOLFISH) or "(bạn đơn độc)"))
        if p.role == Role.WHITE_WOLF and cfg.white_wolf_knows_wolves:
            lines.append("🐺 Các Ma Sói: " + (mates(lambda q: q.team == Team.WOLF) or "(không có)"))
        if p.role == Role.TRAITOR and cfg.traitor_knows_wolves:
            lines.append("🐺 Các Ma Sói: " + (mates(lambda q: q.team == Team.WOLF) or "(không có)"))
        if p.team == Team.VAMPIRE and cfg.vampires_know_each_other:
            lines.append("🧛 Đồng loại: " + (mates(lambda q: q.team == Team.VAMPIRE) or "(bạn đơn độc)"))
        if p.twin_with is not None:
            lines.append(f"👯 Người sinh đôi của bạn: **{s.players[p.twin_with].name}**")
        if p.role == Role.STALKER and p.stalker_target is not None:
            lines.append(f"🎯 Mục tiêu bí mật của bạn: **{s.players[p.stalker_target].name}**")
        if p.role == Role.THIEF:
            lines.append("🦝 Bạn sẽ được chọn một trong hai role dư trước đêm đầu.")
        lines.append("-# 🔒 Hãy giữ bí mật vai trò này. Đừng chia sẻ ảnh hoặc tin nhắn này cho ai!")
        return "\n".join(lines)

    # ---------- setup ----------
    def start(self) -> None:
        s = self.s
        s.status = "running"
        s.started_at = time.time()
        s.phase = Phase.SETUP
        s.stage = "S1"
        s.phase_id += 1

    def setup_actors(self, stage: str) -> list[int]:
        out = []
        for p in self.s.alive_players():
            for spec in self.specs_for(p):
                if self.stage_of(spec, p) == stage and self.unavailable_reason(p, spec) is None:
                    out.append(p.user_id)
        return sorted(set(out))

    def end_setup_stage1(self) -> NightReport:
        s = self.s
        rep = self.new_report()
        a = s.actions.get(akey(s.thief_id, "thief_choose")) if s.thief_id else None
        if a and s.thief_id is not None:
            thief = s.players[s.thief_id]
            new = s.spare_roles[a.targets[0]]
            thief.set_role(new)
            thief.team_history.append(thief.team.value)
            self._init_role_state(thief)
            if thief.role == Role.ALPHA_WOLF:
                s.alpha_in_game = True
            self.msg(thief.user_id, "🦝 Bạn đã đổi role.\n" + self.role_card_text(thief.user_id))
            s.log("thief", user=thief.user_id, new=new.value)
        elif s.thief_id:
            self.msg(s.thief_id, "🦝 Bạn không chọn kịp nên giữ nguyên vai Ăn Trộm (không có kỹ năng).")
        s.spare_roles = []
        s.actions = {k: v for k, v in s.actions.items() if not k.endswith(":thief_choose")}
        s.stage = "S2"
        return rep

    def end_setup_stage2(self) -> NightReport:
        s = self.s
        rep = self.new_report()
        for a in self.acts("cupid_link"):
            x, y = s.players[a.targets[0]], s.players[a.targets[1]]
            s.players[a.actor].uses["cupid"] = 1
            x.lovers_with, y.lovers_with = y.user_id, x.user_id
            s.lovers = [x.user_id, y.user_id]
            for me, other in ((x, y), (y, x)):
                self.msg(me.user_id, f"💘 Bạn đã phải lòng **{other.name}**! Nếu một người chết, người kia chết theo.")
        for a in self.acts("guardian_love"):
            if s.players[a.actor].uses.get("bond", 0) < 1:
                self.link_bond(a.actor, a.targets)
        s.stage = ""
        s.actions.clear()
        return rep

    # ---------- phases ----------
    def begin_night(self) -> None:
        s = self.s
        s.night += 1
        s.phase = Phase.NIGHT
        s.stage = "A"
        s.phase_id += 1
        s.actions = {}
        s.ctx = NightContext(extra_attack=s.extra_wolf_attacks > 0)
        s.extra_wolf_attacks = 0
        s.log("night", n=s.night)

    def begin_day(self) -> None:
        s = self.s
        s.day = s.night
        s.phase = Phase.DAY_DISCUSS
        s.phase_id += 1
        self.vote_box = None
        self._runoff_used = False

    # ---------- voting ----------
    def open_vote(self, candidates: Optional[list[int]] = None) -> VoteBox:
        self.s.phase = Phase.DAY_VOTE
        self.s.phase_id += 1
        self.vote_box = VoteBox.open(self.s, candidates)
        return self.vote_box

    def cast_vote(self, voter: int, target: int) -> None:
        if self.s.phase != Phase.DAY_VOTE or self.vote_box is None:
            raise RuleError("Chưa mở bỏ phiếu.")
        self.vote_box.cast(voter, target)

    def close_vote(self) -> tuple[NightReport, VoteResult]:
        """Lock the vote and apply the result. Runoff (if configured) is signalled via result.needs_runoff."""
        s = self.s
        if self.vote_box is None:
            raise RuleError("Chưa mở bỏ phiếu.")
        rep = self.new_report()
        res = self.vote_box.tally()
        if res.needs_runoff and not self._runoff_used:
            self._runoff_used = True
            return rep, res
        res.needs_runoff = False
        if res.executed is not None:
            self._execute(res.executed)
        s.log("vote", counts=res.counts, abstain=res.abstain, executed=res.executed)
        return self.finish(rep), res

    def _execute(self, uid: int) -> None:
        s, cfg = self.s, self.s.cfg
        p = s.players[uid]
        if p.role == Role.IDIOT and not p.idiot_revealed:
            p.idiot_revealed = True
            self.msg(None, f"🤪 **{p.name}** là **Thằng Ngốc**! Dân làng thương hại tha mạng, nhưng từ nay không được bỏ phiếu.")
            return
        was_elder = p.role == Role.ELDER
        self.kill(uid, D.EXECUTION.value)
        if was_elder and cfg.elder_vote_penalty == "lose_powers":
            for q in s.players.values():
                if q.team == Team.VILLAGE and q.role not in (Role.VILLAGER,):
                    q.powers_lost = True
            self.msg(None, "👴 Dân làng đã treo cổ **Già Làng**! Các role Dân Làng **mất toàn bộ kỹ năng**.")

    # ---------- hunter ----------
    def hunter_shoot(self, hunter: int, target: Optional[int]) -> NightReport:
        s = self.s
        if hunter not in s.pending_hunters:
            raise RuleError("Bạn không có lượt bắn.")
        rep = self.new_report()
        h = s.players[hunter]
        s.pending_hunters.remove(hunter)
        if target is not None:
            t = s.players.get(target)
            if t is None or not t.alive or target == hunter:
                s.pending_hunters.insert(0, hunter)
                raise RuleError("Mục tiêu không hợp lệ.")
            self.msg(None, f"🏹 **{h.name}** (Thợ Săn) bắn **{t.name}** trước khi ngã xuống!")
            if self.damage(target, D.HUNTER_SHOT.value):
                s.log("skill_kill", source=hunter, target=target, cause=D.HUNTER_SHOT.value)
        return self.finish(rep)

    def hunter_options(self, hunter: int) -> list[tuple[int, str]]:
        return [(q.user_id, q.name) for q in self.s.alive_players() if q.user_id != hunter]

    # ---------- leaving ----------
    def remove_player(self, uid: int, cause: str = "left") -> NightReport:
        """Player left the game/server mid-match: they die (cfg.leave_server_policy == 'die')."""
        rep = self.new_report()
        p = self.s.players.get(uid)
        if p and p.alive:
            self.kill(uid, cause)
        return self.finish(rep)

    # ---------- misc ----------
    def check_victory(self) -> Optional[object]:
        res = evaluate_victory(self.s)
        if res:
            self.s.victory = res
        return res

    def end(self, interrupted: bool = False) -> None:
        s = self.s
        s.phase = Phase.ENDED
        s.status = "interrupted" if interrupted else "ended"
        s.ended_at = time.time()

# ==========================================================================
# database
# ==========================================================================
SCHEMA = """
CREATE TABLE IF NOT EXISTS masoi_games(
  game_id TEXT PRIMARY KEY, guild_id INTEGER, channel_id INTEGER, host_id INTEGER,
  started_at REAL, ended_at REAL, status TEXT, winner TEXT, finalized INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS masoi_players(
  game_id TEXT, user_id INTEGER, role0 TEXT, team0 TEXT, role_end TEXT, team_end TEXT,
  won INTEGER, survived INTEGER, death_cause TEXT, bitten INTEGER DEFAULT 0,
  PRIMARY KEY(game_id, user_id));
CREATE TABLE IF NOT EXISTS masoi_stats(
  user_id INTEGER PRIMARY KEY, games INTEGER DEFAULT 0, wins INTEGER DEFAULT 0, survived INTEGER DEFAULT 0,
  bitten INTEGER DEFAULT 0, skill_kills INTEGER DEFAULT 0, streak INTEGER DEFAULT 0, best_streak INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS masoi_role_stats(user_id INTEGER, role TEXT, games INTEGER DEFAULT 0, wins INTEGER DEFAULT 0, PRIMARY KEY(user_id, role));
CREATE TABLE IF NOT EXISTS masoi_team_stats(user_id INTEGER, team TEXT, wins INTEGER DEFAULT 0, PRIMARY KEY(user_id, team));
CREATE TABLE IF NOT EXISTS masoi_events(id INTEGER PRIMARY KEY AUTOINCREMENT, game_id TEXT, kind TEXT, data TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS masoi_snapshots(game_id TEXT PRIMARY KEY, data TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS masoi_banned(user_id INTEGER PRIMARY KEY, reason TEXT);
"""

SKILL_CAUSES = {"WOLF_ATTACK", "WHITE_WOLF_ATTACK", "WITCH_POISON", "VAMPIRE_BITE", "HUNTER_SHOT", "ROLE_SPECIAL"}


class MasoiDB:
    def __init__(self, path: str = "masoi.db") -> None:
        self.path = path
        self._lock = asyncio.Lock()
        self._conn: Optional[aiosqlite.Connection] = None

    async def init(self) -> None:
        self._conn = await aiosqlite.connect(self.path, timeout=15)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    # ---- snapshots ----
    async def save_snapshot(self, s: GameState) -> None:
        data = json.dumps(s.to_dict())
        async with self._lock:
            await self._conn.execute(
                "INSERT INTO masoi_snapshots(game_id,data,ts) VALUES(?,?,?) "
                "ON CONFLICT(game_id) DO UPDATE SET data=excluded.data, ts=excluded.ts",
                (s.game_id, data, time.time()))
            await self._conn.commit()

    async def delete_snapshot(self, game_id: str) -> None:
        async with self._lock:
            await self._conn.execute("DELETE FROM masoi_snapshots WHERE game_id=?", (game_id,))
            await self._conn.commit()

    async def load_snapshots(self) -> list[dict[str, Any]]:
        async with self._lock:
            cur = await self._conn.execute("SELECT data FROM masoi_snapshots")
            rows = await cur.fetchall()
        return [json.loads(r["data"]) for r in rows]

    # ---- finalize (idempotent) ----
    async def finalize_game(self, s: GameState) -> bool:
        """Write results + update stats exactly once. Returns False when already finalized."""
        v = s.victory
        winners = set(v.winners) if v else set()
        c = self._conn
        async with self._lock:
            await c.execute("INSERT OR IGNORE INTO masoi_games(game_id,guild_id,channel_id,host_id,started_at) VALUES(?,?,?,?,?)",
                             (s.game_id, s.guild_id, s.channel_id, s.host_id, s.started_at))
            cur = await c.execute("UPDATE masoi_games SET finalized=1, ended_at=?, status=?, winner=? WHERE game_id=? AND finalized=0",
                                   (s.ended_at, s.status, ",".join(v.teams) if v else "", s.game_id))
            if cur.rowcount == 0:
                await c.rollback()
                return False
            for p in s.players.values():
                won = int(p.user_id in winners)
                survived = int(p.alive)
                cause = p.death.cause if p.death else ""
                bitten = int(cause == "WOLF_ATTACK") + int(p.infection_night is not None)
                await c.execute("INSERT OR REPLACE INTO masoi_players VALUES(?,?,?,?,?,?,?,?,?,?)",
                                (s.game_id, p.user_id, p.original_role.value, p.original_team.value, p.role.value, p.team.value,
                                 won, survived, cause, bitten))
                await c.execute("INSERT OR IGNORE INTO masoi_stats(user_id) VALUES(?)", (p.user_id,))
                row_cur = await c.execute("SELECT streak,best_streak FROM masoi_stats WHERE user_id=?", (p.user_id,))
                row = await row_cur.fetchone()
                streak = row["streak"] + 1 if won else 0
                await c.execute("UPDATE masoi_stats SET games=games+1, wins=wins+?, survived=survived+?, bitten=bitten+?, "
                                 "streak=?, best_streak=? WHERE user_id=?",
                                 (won, survived, bitten, streak, max(streak, row["best_streak"]), p.user_id))
                await c.execute("INSERT INTO masoi_role_stats(user_id,role,games,wins) VALUES(?,?,1,?) "
                                 "ON CONFLICT(user_id,role) DO UPDATE SET games=games+1, wins=wins+?",
                                 (p.user_id, p.original_role.value, won, won))
                if won:
                    await c.execute("INSERT INTO masoi_team_stats(user_id,team,wins) VALUES(?,?,1) "
                                     "ON CONFLICT(user_id,team) DO UPDATE SET wins=wins+1", (p.user_id, p.team.value))
            for d in s.history:
                if d.get("kind") == "skill_kill":
                    await c.execute("INSERT OR IGNORE INTO masoi_stats(user_id) VALUES(?)", (d["source"],))
                    await c.execute("UPDATE masoi_stats SET skill_kills=skill_kills+1 WHERE user_id=?", (d["source"],))
            for d in s.history:
                await c.execute("INSERT INTO masoi_events(game_id,kind,data,ts) VALUES(?,?,?,?)",
                                 (s.game_id, d.get("kind", ""), json.dumps(d, default=str), d.get("t", 0)))
            await c.execute("DELETE FROM masoi_snapshots WHERE game_id=?", (s.game_id,))
            await c.commit()
        return True

    async def mark_interrupted(self, game_id: str) -> None:
        async with self._lock:
            await self._conn.execute("INSERT OR IGNORE INTO masoi_games(game_id,status) VALUES(?, 'interrupted')", (game_id,))
            await self._conn.execute("UPDATE masoi_games SET status='interrupted', ended_at=? WHERE game_id=? AND finalized=0",
                                      (time.time(), game_id))
            await self._conn.execute("DELETE FROM masoi_snapshots WHERE game_id=?", (game_id,))
            await self._conn.commit()

    # ---- stats / bans / presets ----
    async def get_stats(self, user_id: int) -> dict[str, Any]:
        async with self._lock:
            cur = await self._conn.execute("SELECT * FROM masoi_stats WHERE user_id=?", (user_id,))
            r = await cur.fetchone()
            cur = await self._conn.execute("SELECT role,games,wins FROM masoi_role_stats WHERE user_id=? ORDER BY games DESC", (user_id,))
            roles = await cur.fetchall()
            cur = await self._conn.execute("SELECT team,wins FROM masoi_team_stats WHERE user_id=?", (user_id,))
            teams = await cur.fetchall()
        base = dict(r) if r else {"games": 0, "wins": 0, "survived": 0, "bitten": 0, "streak": 0, "best_streak": 0}
        base["roles"] = [dict(x) for x in roles]
        base["team_wins"] = {x["team"]: x["wins"] for x in teams}
        return base

    async def is_banned(self, user_id: int) -> bool:
        async with self._lock:
            cur = await self._conn.execute("SELECT 1 FROM masoi_banned WHERE user_id=?", (user_id,))
            row = await cur.fetchone()
        return row is not None

    async def ban(self, user_id: int, reason: str = "") -> None:
        async with self._lock:
            await self._conn.execute("INSERT OR REPLACE INTO masoi_banned VALUES(?,?)", (user_id, reason))
            await self._conn.commit()

# ==========================================================================
# assets
# ==========================================================================
# Image root. Default: /home/container/masoi/roles (override with MASOI_ASSET_ROOT).
# Bot gửi role card tự động qua DM bằng discord.File + attachment:// trong MediaGallery.
ASSET_ROOT = Path(os.environ.get("MASOI_ASSET_ROOT", "/home/container/masoi"))
_REPO_DIR = Path(__file__).resolve().parents[1] / "assets" / "masoi" / "roles"


def _pick_asset_dir() -> Path:
    for d in (ASSET_ROOT / "roles", ASSET_ROOT, _REPO_DIR):
        if d.is_dir() and any(d.iterdir()):
            return d
    return ASSET_ROOT / "roles"


ASSET_DIR = _pick_asset_dir()

# Tên file chuẩn theo Role.value, kèm alias tương thích với script tải ảnh cũ.
_ROLE_IMAGE_ALIASES: dict[str, tuple[str, ...]] = {
    "werewolf": ("ma_soi_thuong",),
    "wolf_cub": ("soi_con",),
    "white_wolf": ("soi_trang",),
    "alpha_wolf": ("soi_dau_dan",),
    "half_wolf": ("ban_soi",),
    "wolf_seer": ("soi_tien_tri",),
    "demon_wolf": ("soi_quy",),
    "villager": ("dan_lang_thuong",),
    "seer": ("tien_tri",),
    "bodyguard": ("bao_ve",),
    "witch": ("phu_thuy",),
    "hunter": ("tho_san",),
    "guardian_of_love": ("than_tinh_yeu",),
    "elder": ("gia_lang",),
    "little_girl": ("co_be",),
    "relic_knight": ("hiep_si_thanh_tich",),
    "medium": ("thay_dong",),
    "demigod": ("a_than",),
    "priest": ("giao_si",),
    "twins": ("sinh_doi",),
    "biologist": ("nha_sinh_vat_hoc",),
    "pied_piper": ("ke_thoi_sao",),
    "thief": ("an_trom",),
    "idiot": ("chan_doi_thang_ngoc",),
    "traitor": ("ke_phan_boi",),
    "vampire": ("ma_ca_rong",),
    "cupid": ("cupid",),
    "stalker": ("ke_san_duoi",),
    "werewolf_in_transition": ("nguoi_hoa_soi",),
}


def role_image_path(role: Role) -> Optional[Path]:
    """Tìm ảnh theo role ID; hỗ trợ PNG, WebP, JPG/JPEG và tên alias."""
    stems = (role.value, *_ROLE_IMAGE_ALIASES.get(role.value, ()))
    for stem in stems:
        for ext in ("png", "webp", "jpg", "jpeg"):
            candidate = ASSET_DIR / f"{stem}.{ext}"
            if candidate.is_file() and candidate.stat().st_size > 0:
                return candidate
    return None


def role_file(role: Role) -> Optional[discord.File]:
    """discord.File for DM attachment, or None when the asset is missing (card is then text-only)."""
    p = role_image_path(role)
    return discord.File(p, filename=p.name) if p else None


def missing_assets() -> list[str]:
    return [r.value for r in Role if role_image_path(r) is None]


def load_sources() -> dict:
    f = ASSET_DIR / "sources.json"
    return json.loads(f.read_text("utf-8")) if f.exists() else {}

# ==========================================================================
# narration
# ==========================================================================
def pick(options: list[str]) -> str:
    return random.choice(options)


def night_start(n: int, seconds: int) -> str:
    return pick([
        f"# 🌙 ĐÊM THỨ {n} BUÔNG XUỐNG\n"
        "**Quản trò:** *Hỡi cả làng, mặt trời đã khuất sau dãy núi xa rồi. Hãy đóng chặt cửa, tắt hết đèn đuốc và nhắm mắt đi ngủ đi nào...*\n\n"
        "Gió lạnh luồn qua khe cửa, đâu đó ngoài rừng vang lên một tiếng tru kéo dài đến rợn người. Dân làng ôm nhau trong bóng tối, chẳng ai dám thở mạnh.\n"
        f"-# 🔔 Ai có kỹ năng hãy mở **tin nhắn riêng (DM)** — bạn có **{seconds} giây** để quyết định.",
        f"# 🌑 MÀN ĐÊM THỨ {n} PHỦ XUỐNG NGÔI LÀNG\n"
        "**Quản trò:** *Tất cả hãy về nhà, đi ngủ thôi nào! Đêm nay trăng bị mây che, và có những kẻ không hề ngủ...*\n\n"
        "Tiếng cú kêu vọng lại từ nghĩa địa, ngọn đèn dầu cuối cùng trong làng vừa tắt phụt. Trong bóng tối, có thứ gì đó đang di chuyển rất khẽ.\n"
        f"-# 🔔 Những ai được đánh thức hãy kiểm tra **DM** ngay — còn **{seconds} giây**.",
        f"# 🕯️ ĐÊM {n} — CẢ LÀNG ĐI NGỦ\n"
        "**Quản trò:** *Nhắm mắt lại nào, hỡi những người dân hiền lành. Đừng hé mắt, đừng lắng nghe, và hãy cầu nguyện sáng mai mình vẫn còn thức dậy...*\n\n"
        "Cánh đồng im phăng phắc. Chỉ có tiếng sương rơi trên mái rạ và nhịp tim thình thịch của những kẻ đang giả vờ say ngủ.\n"
        f"-# 🔔 Kiểm tra **DM** nếu bạn có kỹ năng — hết giờ sau **{seconds} giây**.",
    ])


def dawn_header(has_deaths: bool) -> str:
    if has_deaths:
        return pick([
            "# ☀️ TRỜI SÁNG RỒI!\n*Tiếng gà gáy đánh thức cả làng sau một đêm dài đầy bất an. Dân làng dè dặt mở cửa bước ra, và rồi họ nhìn thấy...*",
            "# 🌅 BÌNH MINH ĐẪM MÁU\n*Những tia nắng đầu tiên chiếu xuống con đường làng. Nhưng chẳng ai thấy ấm áp — vì có tiếng la hét vang lên từ đầu ngõ...*",
            "# 🐓 GÀ ĐÃ GÁY — LÀNG THỨC DẬY\n*Sương mù còn lảng vảng trên mái nhà. Cả làng tụ tập ngoài sân, mặt ai cũng tái mét vì điều vừa xảy ra trong đêm...*",
        ])
    return pick([
        "# ☀️ TRỜI SÁNG RỒI!\n*Một đêm yên bình đến lạ lùng. Dân làng mở cửa, nhìn nhau ngạc nhiên — ai nấy đều còn nguyên vẹn. Hôm nay, may mắn đã đứng về phía cả làng!* 🎉",
        "# 🌤️ MỘT ĐÊM BÌNH YÊN\n*Tiếng gà gáy vang lên như mọi ngày. Không máu, không nước mắt — nhưng kẻ thù vẫn đang ẩn mình giữa chúng ta...*",
    ])


_CAUSE_STORY = {
    "WOLF_ATTACK": "bị bầy Ma Sói xé xác trong đêm tối",
    "WHITE_WOLF_ATTACK": "bị Sói Trắng đơn độc tàn sát",
    "WITCH_POISON": "bị đầu độc bởi một lọ thuốc đen kịt",
    "VAMPIRE_BITE": "bị hút cạn máu bởi một bóng đen có răng nanh",
    "EXECUTION": "bị dân làng đưa lên giàn treo cổ",
    "HUNTER_SHOT": "trúng một mũi tên từ tay Thợ Săn",
    "ROLE_SPECIAL": "gục ngã trong một cuộc thách đấu sinh tử",
    "LOVER_GRIEF": "chết vì tan nát cõi lòng khi người yêu ra đi",
    "BOND": "chết theo người mà số phận đã buộc chặt",
    "left": "rời khỏi làng và biến mất mãi mãi",
}


def death_story(name: str, role_name: str, cause: str, reveal_role: bool, reveal_cause: bool) -> str:
    if reveal_cause and cause in _CAUSE_STORY:
        base = f"🩸 **{name}** đã {_CAUSE_STORY[cause]}."
    else:
        base = pick([
            f"🩸 Người ta tìm thấy **{name}** nằm lạnh ngắt trước hiên nhà. Không ai biết chuyện gì đã xảy ra trong đêm...",
            f"🕯️ Ngọn nến bên cửa sổ nhà **{name}** đã tắt từ lâu — chủ nhân chẳng bao giờ thức dậy nữa.",
            f"🥀 **{name}** đã ra đi trong im lặng, để lại cả làng chìm trong nỗi sợ hãi.",
        ])
    if reveal_role:
        base += f"\n> 🎭 Thân phận thật: **{role_name}**"
    return base


def day_discuss(day: int, alive: int, seconds: int) -> str:
    return pick([
        f"# 💬 NGÀY {day} — PHIÊN HỌP LÀNG\n"
        f"**Quản trò:** *Cả làng tập trung bên gốc đa đầu làng. Còn **{alive}** người đang sống, và trong số họ có kẻ đang nói dối trắng trợn. Hãy tranh luận, chất vấn và nhìn thật kỹ vào mắt nhau!*\n"
        f"-# ⏳ Thảo luận trong **{seconds} giây**, sau đó là bỏ phiếu kín.",
        f"# 🗣️ NGÀY {day} — AI LÀ KẺ PHẢN BỘI?\n"
        f"**Quản trò:** *Lửa giận bùng lên trong ánh mắt dân làng. **{alive}** con người, một sự thật, và rất ít thời gian. Hãy lên tiếng trước khi quá muộn!*\n"
        f"-# ⏳ Bạn có **{seconds} giây** để thuyết phục cả làng.",
    ])


def vote_open(seconds: int, runoff: bool) -> str:
    if runoff:
        return (f"# ⚖️ VÒNG PHỤ — PHÁN XỬ LẦN CUỐI\n*Dân làng chia rẽ, bỏ phiếu hòa! Giờ chỉ còn những người bị nghi ngờ nhiều nhất đứng trước giàn treo cổ.*\n"
                f"-# ⏳ Còn **{seconds} giây** — phiếu bầu hoàn toàn bí mật.")
    return pick([
        f"# 🗳️ GIỜ PHÁN XÉT ĐÃ ĐIỂM\n*Đã đến lúc quyết định. Ai sẽ phải lên giàn treo cổ hôm nay? Hãy chọn thật cẩn thận — một phiếu sai có thể là bản án cho cả làng.*\n"
        f"-# ⏳ Còn **{seconds} giây** — phiếu bầu hoàn toàn bí mật.",
        f"# 🔔 CHUÔNG LÀNG VANG LÊN\n*Tiếng chuông gọi mọi người vào giờ biểu quyết. Mỗi người một lá phiếu, mỗi lá phiếu một số phận.*\n"
        f"-# ⏳ Còn **{seconds} giây** — phiếu bầu hoàn toàn bí mật.",
    ])


def execution_story(name: str, role_name: str, reveal_role: bool) -> str:
    s = pick([
        f"# ⚖️ BẢN ÁN ĐƯỢC TUYÊN\n*Đám đông lặng đi khi sợi dây thừng được siết chặt. Dân làng đã quyết định: **{name}** phải chịu trừng phạt!*",
        f"# 🪢 GIÀN TREO CỔ ĐÃ SẴN SÀNG\n*Không ai dám nhìn thẳng vào mắt **{name}** khi họ bị kéo lên đài hành quyết giữa tiếng xì xào của cả làng...*",
    ])
    if reveal_role:
        s += f"\n> 🎭 Khi mặt nạ rơi xuống, người ta biết **{name}** là **{role_name}**."
    return s


NO_EXECUTION = [
    "# 🕊️ KHÔNG AI BỊ TREO CỔ\n*Dân làng không thể đồng thuận. Đám đông tản ra trong tiếng thở dài, ngờ vực vẫn lơ lửng trên mọi mái nhà...*",
    "# 🌫️ MỘT PHIÊN XỬ BỊ BỎ DỞ\n*Phiếu bầu rối như tơ vò, chẳng ai đủ sức thuyết phục cả làng. Hôm nay máu chưa đổ — nhưng đêm lại sắp đến...*",
]

TEAM_VICTORY = {
    "village": "# 🎉 DÂN LÀNG CHIẾN THẮNG!\n*Ánh nắng ấm áp tràn khắp ngôi làng. Tiếng tru đáng sợ không còn vang lên nữa — những người sống sót ôm nhau khóc, bình yên đã trở lại!*",
    "wolf": "# 🐺 MA SÓI CHIẾN THẮNG!\n*Tiếng tru vang dội khắp thung lũng khi những kẻ cuối cùng gục ngã. Ngôi làng giờ đây thuộc về bầy sói — và bóng tối sẽ không bao giờ tan...*",
    "white_wolf": "# 🤍 SÓI TRẮNG — KẺ SỐNG SÓT ĐỘC NHẤT!\n*Trên đống tro tàn của cả làng lẫn bầy sói, chỉ còn một bóng trắng đơn độc đứng trong ánh trăng.*",
    "piper": "# 🎶 KẺ THỔI SÁO CHIẾN THẮNG!\n*Tiếng sáo du dương vang lên, và cả ngôi làng — không còn ai tỉnh táo — lặng lẽ bước theo gã vào màn đêm.*",
    "vampire": "# 🧛 MA CÀ RỒNG THỐNG TRỊ!\n*Khi mặt trời lặn, những chiếc răng nanh lấp lánh. Cả làng giờ đã là bầy dơi bất tử...*",
    "lovers": "# 💘 TÌNH YÊU CHIẾN THẮNG!\n*Giữa chiến trường đẫm máu, hai trái tim vẫn đập cùng nhịp — bất chấp thù hận và định mệnh.*",
}


def victory_story(teams: list[str], reason: str, draw: bool) -> str:
    if draw:
        return f"# 🤝 HÒA!\n*{reason}* Chẳng ai thắng, chẳng ai thua — chỉ còn lại ngôi làng hoang tàn."
    for t in teams:
        if t in TEAM_VICTORY:
            return TEAM_VICTORY[t] + f"\n-# {reason}"
    return f"# 🏆 VÁN ĐẤU KẾT THÚC\n*{reason}*"


def game_start(n: int, roles_line: str) -> str:
    return (f"# 🎭 VÁN ĐẤU BẮT ĐẦU!\n"
            f"**Quản trò:** *Ngôi làng nhỏ nằm sâu trong thung lũng sương mù. Mới sáng nay, người ta phát hiện dấu chân thú dữ trên bờ ruộng... "
            f"**{n}** con người sẽ phải sống sót qua những đêm trăng tròn đáng sợ nhất.*\n\n"
            f"🎴 **Bộ vai trò (tự cân bằng theo số người):** {roles_line}\n"
            f"-# 📩 Hãy mở **tin nhắn riêng (DM)** để xem vai trò bí mật của bạn. Đêm đầu tiên sắp bắt đầu...")


HUNTER_CALL = ("# 🏹 PHÁT BẮN CUỐI CÙNG\n*Thợ Săn **{name}** ngã quỵ nhưng bàn tay vẫn siết chặt cây cung. Ông chỉ còn một mũi tên cuối cùng — và ông đang nhìn quanh đám đông...*")

KIND_FLAVOR = {
    "wolf_vote": ("🐺 BẦY SÓI THỨC GIẤC", "Trăng tròn treo trên đỉnh đồi, đôi mắt các ngươi sáng rực trong bóng tối. Hãy chọn con mồi cho đêm nay."),
    "white_wolf_kill": ("🤍 SÓI TRẮNG ĐƠN ĐỘC", "Ngươi chẳng tin ai, kể cả đồng loại. Đêm nay có muốn thanh trừng một con sói nào không?"),
    "alpha_bite": ("👑 TIẾNG TRU CỦA SÓI ĐẦU ĐÀN", "Một vết cắn chuyển hóa — chỉ dùng được một lần. Hãy chọn thật khôn ngoan."),
    "demon_curse": ("😈 LỜI NGUYỀN CỦA SÓI QUỸ", "Thì thầm một lời nguyền, kẻ bị chọn sẽ mất kỹ năng đêm sau."),
    "wolf_seer": ("🔮 SÓI TIÊN TRI", "Quả cầu đen soi rọi thân phận của một người. Ngươi muốn nhìn thấu ai?"),
    "seer": ("🔮 TIÊN TRI THỨC DẬY", "Quả cầu pha lê tỏa sáng giữa màn đêm. Hãy soi một người để biết họ có phải Ma Sói hay không."),
    "bodyguard": ("🛡️ BẢO VỆ CANH GÁC", "Đêm nay ngươi sẽ đứng chắn trước cửa nhà ai? Nhớ rằng không được bảo vệ một người hai đêm liên tiếp."),
    "witch_save": ("🧪 PHÙ THỦY — BÌNH CỨU", "Nồi thuốc sôi sùng sục. Ngươi có muốn cứu nạn nhân đêm nay không?"),
    "witch_poison": ("☠️ PHÙ THỦY — BÌNH ĐỘC", "Một giọt thôi cũng đủ lấy mạng người. Ngươi muốn đầu độc ai?"),
    "guardian_love": ("💞 THẦN TÌNH YÊU", "Hãy se một sợi chỉ đỏ định mệnh giữa hai con người: một người ngã xuống, người kia chết theo."),
    "little_girl_peek": ("👧 CÔ BÉ HÉ MẮT", "Qua khe cửa, em có thể nhìn trộm bầy sói họp mặt... nhưng nếu bị phát hiện thì sao?"),
    "knight_duel": ("⚔️ HIỆP SĨ THÁCH ĐẤU", "Thanh gươm thánh tích trong tay ngươi. Trúng sói thì sói chết, trượt thì ngươi chịu lời nguyền."),
    "medium_ask": ("🕯️ THẦY ĐỒNG GỌI HỒN", "Thắp nén hương, thầm gọi một linh hồn đã khuất. Ngươi muốn hỏi điều gì?"),
    "priest_bless": ("⛪ GIÁO SĨ BAN PHÉP", "Ánh sáng thánh khiết bao phủ một người — chống lại bóng tối và xóa dấu cắn. Chỉ một lần duy nhất."),
    "biologist": ("🔬 NHÀ SINH VẬT HỌC", "Bạn lén quan sát, ghi chép từng dấu hiệu bất thường. Hãy chọn người cần nghiên cứu."),
    "piper_charm": ("🎶 KẺ THỔI SÁO", "Tiếng sáo ngân lên du dương. Hãy chọn những người sẽ bị mê hoặc đêm nay."),
    "thief_choose": ("🦝 KẺ ĂN TRỘM", "Hai tấm thẻ vai trò bị bỏ quên trên bàn. Ngươi sẽ lấy tấm nào để thay đổi số phận?"),
    "vampire_bite": ("🧛 MA CÀ RỒNG KHÁT MÁU", "Cổ họng khô khốc, răng nanh nhức nhối. Ai sẽ là nạn nhân tiếp theo?"),
    "cupid_link": ("💘 CUPID GIƯƠNG CUNG", "Hai mũi tên tình yêu, hai trái tim gắn chặt. Hãy chọn đôi uyên ương."),
    "stalker_follow": ("👁️ KẺ SĂN ĐUỔI", "Bạn lẩn trong bóng tối dõi theo một người. Đêm nay họ có rời nhà không?"),
    "hunter_shot": ("🏹 THỢ SĂN — MŨI TÊN CUỐI", "Bạn đã gục ngã, nhưng vẫn còn một phát bắn cuối cùng. Hãy chọn kẻ phải đi cùng bạn."),
}


def prompt_text(kind: str, label: str, info: str = "", seconds: int = 0) -> str:
    title, flavor = KIND_FLAVOR.get(kind, (label.upper(), "Hãy đưa ra lựa chọn của bạn."))
    out = f"# {title}\n*{flavor}*\n"
    if info:
        out += f"\n{info}\n"
    if seconds:
        out += f"-# ⏳ Hết giờ sau khoảng {seconds} giây. Bạn có thể đổi lựa chọn trước khi hết giờ."
    return out

# ==========================================================================
# views
# ==========================================================================
def chunk_text(text: str, limit: int = 1900) -> list[str]:
    parts, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > limit and cur:
            parts.append(cur)
            cur = ""
        cur += line + "\n"
    if cur.strip():
        parts.append(cur)
    return parts or [""]


def disable_all(view: ui.BaseView) -> None:
    items = view.walk_children() if hasattr(view, "walk_children") else view.children
    for c in items:
        if hasattr(c, "disabled"):
            try:
                c.disabled = True
            except Exception:  # noqa: BLE001
                pass


GENERAL_RULES = (
    "# 📜 LUẬT CHƠI MA SÓI\n"
    "🎴 Mỗi người nhận một vai bí mật qua **DM**. Ván chia thành **đêm** và **ngày** lặp lại.\n"
    "🌙 **Đêm:** các vai có kỹ năng nhận menu qua DM; kết quả không phụ thuộc thứ tự bấm nút.\n"
    "☀️ **Ngày:** làng biết ai chết, thảo luận, rồi bỏ phiếu **kín**. Người nhiều phiếu nhất bị treo cổ; hòa phiếu thì không ai bị loại.\n"
    "🏆 **Dân Làng** thắng khi loại hết phe đối địch. **Ma Sói** thắng khi số sói bằng hoặc hơn số người còn lại. "
    "Các phe riêng (Sói Trắng, Kẻ Thổi Sáo, Ma Cà Rồng, Tình nhân khác phe, Kẻ Săn Đuổi) có điều kiện thắng riêng.\n"
    "💀 Người chết không được nói về vai trò, không bỏ phiếu, không dùng kỹ năng.\n"
    "🤐 Không chụp màn hình hay chia sẻ DM vai trò ra ngoài.\n"
    "🎲 Số Sói và các vai trò được bot **tự cân bằng theo số người chơi** (tối thiểu 3 người)."
)


def roles_text() -> str:
    lines = ["# 🎴 DANH SÁCH VAI TRÒ"]
    for d in ROLE_DEFS.values():
        lines.append(f"{d.emoji} **{d.name}** ({team_label(d.team)}) — {d.summary}")
    return "\n".join(lines)


def stats_text(name: str, st: dict) -> str:
    g = st.get("games", 0)
    w = st.get("wins", 0)
    rate = f"{100 * w / g:.0f}%" if g else "—"
    lines = [f"# 📊 Thống kê của {name}",
             f"🎮 Tổng ván: **{g}** • 🏆 Thắng: **{w}** • 💔 Thua: **{g - w}** • Tỷ lệ thắng: **{rate}**",
             f"🛡️ Sống sót: **{st.get('survived', 0)}** • 🐺 Bị sói cắn: **{st.get('bitten', 0)}** • ⚔️ Hạ gục bằng kỹ năng: **{st.get('skill_kills', 0)}**",
             f"🔥 Chuỗi thắng: **{st.get('streak', 0)}** (kỷ lục {st.get('best_streak', 0)})"]
    if st.get("team_wins"):
        lines.append("Thắng theo phe: " + ", ".join(f"{team_label(Team(t))} {n}" for t, n in st["team_wins"].items()))
    if st.get("roles"):
        lines.append("Vai đã nhận: " + ", ".join(f"{ROLE_DEFS[Role(r['role'])].name} ×{r['games']}" for r in st["roles"][:10]))
    return "\n".join(lines)

# ==========================================================================
# dm_views
# ==========================================================================
class V2Message(ui.LayoutView):
    """Generic one-off Components V2 message: a single text block, optionally in an accented container.

    Use this everywhere a plain `content=` string used to be sent, since V2 messages cannot mix
    `content`/`embed` with components — the text must live inside a TextDisplay component instead.
    """

    def __init__(self, text: str, accent: Optional[int] = None, timeout: Optional[float] = None) -> None:
        super().__init__(timeout=timeout)
        td = ui.TextDisplay(text[:4000])
        self.add_item(ui.Container(td, accent_colour=accent) if accent is not None else ui.Container(td))


class ActionPromptView(ui.LayoutView):
    """DM menu (Components V2). Stale views are rejected by token and disabled by the room."""

    def __init__(self, room: "GameRoom", uid: int, kind: str, options: list[tuple[int, str]], token: int,
                 header: str, n_min: int = 1, n_max: int = 1, ask_question: bool = False, hunter: bool = False) -> None:
        super().__init__(timeout=None)
        self.room, self.uid, self.kind, self.token, self.hunter = room, uid, kind, token, hunter
        self.header = header[:1800]
        self.status_line = ""
        self.selected: list[int] = []
        self.question: Optional[str] = None
        opts = options[:25]
        self.select = ui.Select(placeholder="Chọn mục tiêu…", min_values=min(n_min, len(opts)), max_values=min(n_max, len(opts)),
                                options=[discord.SelectOption(label=name[:100], value=str(i)) for i, name in opts])
        self.select.callback = self._on_select
        self.qsel: Optional[ui.Select] = None
        if ask_question:
            self.qsel = ui.Select(placeholder="Chọn câu hỏi…", min_values=1, max_values=1,
                                  options=[discord.SelectOption(label=q[:100], value=k) for k, q in MEDIUM_QUESTIONS.items()])
            self.qsel.callback = self._on_question
        self.confirm = ui.Button(label="Xác nhận", style=discord.ButtonStyle.success, emoji="✅")
        self.skip = ui.Button(label="Bỏ qua", style=discord.ButtonStyle.secondary, emoji="⏭️")
        self.confirm.callback = self._on_confirm
        self.skip.callback = self._on_skip

        self.text = ui.TextDisplay(self.render())
        rows = [ui.ActionRow(self.select)]
        if self.qsel is not None:
            rows.append(ui.ActionRow(self.qsel))
        rows.append(ui.ActionRow(self.confirm, self.skip))
        self.add_item(ui.Container(self.text, ui.Separator(), *rows, accent_colour=0x7B1E1E))

    def render(self) -> str:
        return self.header + (f"\n\n{self.status_line}" if self.status_line else "")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.uid:
            await interaction.response.send_message("Đây không phải menu của bạn.", ephemeral=True)
            return False
        if not self.room.token_valid(self.token):
            await interaction.response.send_message("⏰ Lượt này đã kết thúc.", ephemeral=True)
            return False
        return True

    async def _on_select(self, interaction: discord.Interaction) -> None:
        self.selected = [int(v) for v in self.select.values]
        await interaction.response.defer()

    async def _on_question(self, interaction: discord.Interaction) -> None:
        self.question = self.qsel.values[0]
        await interaction.response.defer()

    async def _finish(self, interaction: discord.Interaction, ok: bool, msg: str, close: bool) -> None:
        self.status_line = msg
        self.text.content = self.render()[:4000]
        if ok and close:
            for c in (self.select, self.confirm, self.skip, self.qsel):
                if c is not None:
                    c.disabled = True
        await interaction.response.edit_message(view=self)

    async def _on_confirm(self, interaction: discord.Interaction) -> None:
        if not self.selected:
            await interaction.response.send_message("Hãy chọn mục tiêu trước.", ephemeral=True)
            return
        if self.hunter:
            ok, msg = await self.room.handle_hunter(self.uid, self.selected[0], self.token)
        else:
            if self.qsel is not None and not self.question:
                await interaction.response.send_message("Hãy chọn câu hỏi trước.", ephemeral=True)
                return
            extra = {"q": self.question} if self.qsel is not None else {}
            ok, msg = await self.room.handle_action(self.uid, self.kind, self.selected, extra, self.token)
        await self._finish(interaction, ok, msg, close=self.hunter)

    async def _on_skip(self, interaction: discord.Interaction) -> None:
        if self.hunter:
            ok, msg = await self.room.handle_hunter(self.uid, None, self.token)
        else:
            ok, msg = await self.room.handle_skip(self.uid, self.kind, self.token)
        await self._finish(interaction, ok, msg, close=True)

# ==========================================================================
# public_views
# ==========================================================================
class LobbyView(ui.LayoutView):
    """The ONLY Components V2 message in the bot."""

    def __init__(self, room: "GameRoom") -> None:
        super().__init__(timeout=None)
        S = discord.ButtonStyle

        def btn(label: str, style: discord.ButtonStyle, cb, emoji: str) -> ui.Button:
            b = ui.Button(label=label, style=style, emoji=emoji)
            b.callback = cb
            return b

        row1 = ui.ActionRow(btn("Tham gia", S.success, room.ui_join, "🙋"), btn("Rời phòng", S.secondary, room.ui_leave, "🚪"),
                            btn("Bắt đầu", S.primary, room.ui_start, "▶️"), btn("Đóng phòng", S.danger, room.ui_close, "🛑"))
        row2 = ui.ActionRow(btn("Luật chơi", S.secondary, room.ui_rules, "📜"), btn("Thống kê", S.secondary, room.ui_stats, "📊"))
        self.add_item(ui.Container(ui.TextDisplay(room.lobby_text()), ui.Separator(), row1, row2, accent_colour=0x7B1E1E))


class BoardView(ui.LayoutView):
    def __init__(self, room: "GameRoom", text: str) -> None:
        super().__init__(timeout=None)
        buttons = []
        for label, emoji, cb, style in (("Vai của tôi", "🎴", room.ui_myrole, discord.ButtonStyle.primary),
                                        ("Thống kê", "📊", room.ui_stats, discord.ButtonStyle.secondary),
                                        ("Luật", "📜", room.ui_rules, discord.ButtonStyle.secondary)):
            b = ui.Button(label=label, emoji=emoji, style=style)
            b.callback = cb
            buttons.append(b)
        self.add_item(ui.Container(ui.TextDisplay(text[:4000]), ui.ActionRow(*buttons)))


class VotePanel(ui.LayoutView):
    def __init__(self, room: "GameRoom", candidates: list[tuple[int, str]], token: int, allow_abstain: bool, header: str) -> None:
        super().__init__(timeout=None)
        self.room, self.token, self.header = room, token, header
        opts = [discord.SelectOption(label=n[:100], value=str(i)) for i, n in candidates[:24]]
        if allow_abstain:
            opts.append(discord.SelectOption(label="Bỏ phiếu trắng", value="0", emoji="🏳️"))
        self.select = ui.Select(placeholder="Chọn người bị treo cổ (phiếu kín)…", min_values=1, max_values=1, options=opts)
        self.select.callback = self._on_select
        self.text = ui.TextDisplay(self.render())
        self.add_item(ui.Container(self.text, ui.ActionRow(self.select)))

    def render(self) -> str:
        return self.header[:1990]

    async def _on_select(self, interaction: discord.Interaction) -> None:
        await self.room.handle_vote(interaction, int(self.select.values[0]), self.token)


class DMFailView(ui.LayoutView):
    def __init__(self, room: "GameRoom", failed: list[int]) -> None:
        super().__init__(timeout=300)
        self.room, self.failed = room, failed
        retry = ui.Button(label="Thử lại", style=discord.ButtonStyle.success, emoji="🔄")
        kick = ui.Button(label="Loại họ khỏi phòng", style=discord.ButtonStyle.danger, emoji="🚫")
        retry.callback, kick.callback = self._retry, self._kick
        self.add_item(ui.Container(ui.TextDisplay(self.body_text()), ui.ActionRow(retry, kick), accent_colour=0xB00020))

    def body_text(self) -> str:
        names = ", ".join(f"**{self.room.players.get(u, u)}**" for u in self.failed)
        return (f"# ❌ KHÔNG GỬI ĐƯỢC DM\nBot không nhắn riêng được cho: {names}\n"
                "Hãy bật *Cho phép tin nhắn trực tiếp từ thành viên máy chủ* rồi bấm **Thử lại**, hoặc loại họ khỏi phòng.")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not self.room.can_manage(interaction.user.id, getattr(interaction.user, "guild_permissions", None)):
            await interaction.response.send_message("Chỉ chủ phòng mới thao tác được.", ephemeral=True)
            return False
        return True

    async def _retry(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(view=V2Message("🔄 Đang thử lại…"))
        await self.room.start_flow(interaction.user.id, interaction)

    async def _kick(self, interaction: discord.Interaction) -> None:
        for u in self.failed:
            await self.room.remove_player(u, announce=False)
        await interaction.response.edit_message(view=V2Message("✅ Đã loại những người không nhận được DM."))
        await self.room.refresh_lobby()

# ==========================================================================
# game_manager
# ==========================================================================
log = logging.getLogger("masoi")
NO_PING = discord.AllowedMentions.none()


class GameRoom:
    def __init__(self, mgr: "GameManager", room_id: str, guild_id: int, channel: Any, host_id: int, cfg: GameConfig) -> None:
        self.mgr, self.id, self.guild_id, self.channel, self.host_id, self.cfg = mgr, room_id, guild_id, channel, host_id, cfg
        self.players: dict[int, str] = {}
        self.authorized: set[int] = set()
        self.status = "lobby"            # lobby | checking | running | ended | closed
        self.engine: Optional[GameEngine] = None
        self.lock = asyncio.Lock()
        self._start_lock = asyncio.Lock()
        self.task: Optional[asyncio.Task] = None
        self.lobby_task: Optional[asyncio.Task] = None
        self.lobby_msg: Any = None
        self.board_msg: Any = None
        self.vote_msg: Any = None
        self.vote_panel: Optional[VotePanel] = None
        self.lobby_deadline = time.time() + cfg.lobby_timeout
        self.prompts: list[tuple[Any, Any]] = []
        self.active_tokens: set[int] = set()
        self._token_seq = 0
        self._outstanding: set[tuple[int, str]] = set()
        self._early: Optional[asyncio.Event] = None
        self.hunter_futures: dict[int, asyncio.Future] = {}
        self._resume_wait = False
        self._witch_present = False

    # ================= basics =================
    def can_manage(self, uid: int, perms: Any = None) -> bool:
        if uid == self.host_id or uid in self.authorized:
            return True
        return bool(self.cfg.admin_can_close and perms is not None and getattr(perms, "manage_guild", False))

    def _new_token(self) -> int:
        self._token_seq += 1
        self.active_tokens.add(self._token_seq)
        return self._token_seq

    def token_valid(self, token: int) -> bool:
        return token in self.active_tokens and self.status == "running"

    async def dm(self, uid: int, **kw: Any) -> Any:
        try:
            user = self.mgr.bot.get_user(uid) or await self.mgr.bot.fetch_user(uid)
            return await user.send(**kw)
        except (discord.HTTPException, discord.Forbidden, discord.NotFound, AttributeError):
            return None

    async def say(self, text: str, **kw: Any) -> Any:
        """Channel message as Components V2 (TextDisplay). Long text is split under the 4000-char block limit."""
        last = None
        try:
            parts = chunk_text(text, 3900)
            for i, part in enumerate(parts):
                extra = kw if i == len(parts) - 1 else {}
                last = await self.channel.send(view=V2Message(part.rstrip("\n")), allowed_mentions=NO_PING, **extra)
        except discord.HTTPException:
            log.warning("cannot send to channel %s", getattr(self.channel, "id", "?"))
        return last

    @staticmethod
    async def _delete(msg: Any) -> None:
        if msg is None:
            return
        try:
            await msg.delete()
        except Exception:  # noqa: BLE001
            pass

    async def _reply(self, interaction: Any, text: str) -> None:
        if interaction is None:
            await self.say(text)
            return
        for part in chunk_text(text, 3900):
            kw = {"view": V2Message(part.rstrip("\n")), "ephemeral": True}
            if interaction.response.is_done():
                await interaction.followup.send(**kw)
            else:
                await interaction.response.send_message(**kw)

    # ================= lobby (the only Components V2 message) =================
    def lobby_text(self) -> str:
        c = self.cfg
        lines = ["# 🐺 MA SÓI — LÀNG ĐANG CHỜ BẠN",
                 "*Đêm sắp xuống, trăng đã lên cao. Ai sẽ là kẻ sống sót cuối cùng giữa bầy sói và những lời nói dối?*", "",
                 f"👑 **Chủ phòng:** <@{self.host_id}>",
                 f"👥 **Người chơi ({len(self.players)}/{c.max_players}):**"]
        lines += [f"{i}. <@{u}>" for i, u in enumerate(self.players, 1)] or ["(chưa có ai)"]
        lines += ["", f"-# 🎲 Bot tự cân bằng số Sói và vai trò theo số người • Tối thiểu {c.min_players} người",
                  f"-# ⏰ Phòng tự đóng <t:{int(self.lobby_deadline)}:R> • Cần bật DM từ thành viên máy chủ để nhận vai"]
        if self.status == "checking":
            lines.append("-# ⏳ Đang kiểm tra DM của mọi người…")
        return "\n".join(lines)

    async def post_lobby(self) -> None:
        self.lobby_msg = await self.channel.send(view=LobbyView(self), allowed_mentions=NO_PING)
        self.lobby_task = asyncio.create_task(self._lobby_timer())

    async def refresh_lobby(self) -> None:
        if self.lobby_msg is None or self.status not in ("lobby", "checking"):
            return
        try:
            await self.lobby_msg.edit(view=LobbyView(self), allowed_mentions=NO_PING)
        except discord.HTTPException:
            pass

    async def _drop_lobby(self) -> None:
        """When the lobby phase is over the lobby message is deleted."""
        await self._delete(self.lobby_msg)
        self.lobby_msg = None

    async def _lobby_timer(self) -> None:
        """Close the room if the host does not start the game before the waiting time runs out."""
        try:
            while True:
                await asyncio.sleep(max(0.0, self.lobby_deadline - time.time()))
                if self.status == "lobby":
                    await self.close("⏰ **Hết thời gian chờ!** Làng không đủ người tụ họp nên phòng đã tự đóng. "
                                     "Gõ lại lệnh `masoi` để mở phòng mới nhé.")
                    return
                if self.status != "checking":
                    return
                self.lobby_deadline = time.time() + 15          # DM check in progress: look again shortly
        except asyncio.CancelledError:
            pass

    async def add_player(self, uid: int, name: str) -> None:
        if self.status != "lobby":
            raise RoomError("Phòng không còn nhận người chơi.")
        if uid in self.players:
            raise RoomError("Bạn đã ở trong phòng này rồi.")
        other = self.mgr.user_room.get(uid)
        if other is not None and other is not self:
            raise RoomError("Bạn đang ở trong một phòng/ván Ma Sói khác.")
        if len(self.players) >= self.cfg.max_players:
            raise RoomError("Phòng đã đầy.")
        if await self.mgr.db.is_banned(uid):
            raise RoomError("Bạn không được phép tham gia Ma Sói.")
        self.players[uid] = name
        self.mgr.user_room[uid] = self

    async def remove_player(self, uid: int, announce: bool = True) -> None:
        if uid not in self.players:
            return
        self.players.pop(uid)
        if self.mgr.user_room.get(uid) is self:
            del self.mgr.user_room[uid]
        self.authorized.discard(uid)
        if uid == self.host_id and self.status == "lobby":
            if self.cfg.host_leaves_policy == "transfer" and self.players:
                self.host_id = next(iter(self.players))
                if announce:
                    await self.say(f"👑 **Chủ phòng mới:** <@{self.host_id}> sẽ dẫn dắt làng!")
            else:
                await self.close("👋 Chủ phòng đã rời nên phòng được đóng.")
                return
        await self.refresh_lobby()

    async def close(self, reason: str = "🚪 Phòng đã được đóng.") -> None:
        if self.status in ("closed", "ended"):
            return
        was_running = self.status == "running"
        self.status = "closed"
        try:
            await self.cleanup(cancel_task=True)
            if was_running and self.engine:
                self.engine.end(interrupted=True)
                await self.mgr.db.mark_interrupted(self.engine.s.game_id)
            await self._drop_lobby()
            await self.say(f"# 🚪 PHÒNG ĐÃ ĐÓNG\n{reason}")
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("error while closing room %s", self.id)
        finally:
            # Always free the channel/user slots, even if something above failed or was
            # cancelled mid-way — otherwise the channel stays stuck as "already has a room".
            self.mgr.release(self)

    async def cleanup(self, cancel_task: bool = False) -> None:
        """Cancel every timer/task/future of this room and disable stale buttons."""
        if self.lobby_task and not self.lobby_task.done() and self.lobby_task is not asyncio.current_task():
            self.lobby_task.cancel()
        for f in self.hunter_futures.values():
            if not f.done():
                f.cancel()
        self.hunter_futures.clear()
        self.active_tokens.clear()
        for view, msg in self.prompts:
            disable_all(view)
            try:
                await msg.edit(view=view)
            except Exception:  # noqa: BLE001
                pass
        self.prompts.clear()
        if self.vote_panel and self.vote_msg:
            await self._delete(self.vote_msg)
            self.vote_msg = None
        if cancel_task and self.task and not self.task.done() and self.task is not asyncio.current_task():
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass

    # ================= UI handlers =================
    async def ui_join(self, interaction: Any) -> None:
        try:
            await self.add_player(interaction.user.id, interaction.user.display_name)
        except RoomError as e:
            await self._reply(interaction, f"❌ {e}")
            return
        await self.refresh_lobby()
        await self._reply(interaction, "✅ Bạn đã vào làng! Hãy bật DM để nhận vai trò bí mật nhé.")

    async def ui_leave(self, interaction: Any) -> None:
        if interaction.user.id not in self.players:
            await self._reply(interaction, "Bạn không ở trong phòng.")
            return
        await self.remove_player(interaction.user.id)
        await self._reply(interaction, "👋 Bạn đã rời khỏi làng.")

    async def ui_rules(self, interaction: Any) -> None:
        await self._reply(interaction, GENERAL_RULES)

    async def ui_stats(self, interaction: Any) -> None:
        st = await self.mgr.db.get_stats(interaction.user.id)
        await self._reply(interaction, stats_text(interaction.user.display_name, st))

    async def ui_start(self, interaction: Any) -> None:
        if not self.can_manage(interaction.user.id, getattr(interaction.user, "guild_permissions", None)):
            await self._reply(interaction, "Chỉ chủ phòng hoặc người được ủy quyền mới bắt đầu được.")
            return
        await self.start_flow(interaction.user.id, interaction)

    async def ui_close(self, interaction: Any) -> None:
        if not self.can_manage(interaction.user.id, getattr(interaction.user, "guild_permissions", None)):
            await self._reply(interaction, "Chỉ chủ phòng hoặc quản trị viên mới đóng được phòng.")
            return
        await self._reply(interaction, "🚪 Đang đóng phòng…")
        await self.close("Chủ phòng đã giải tán làng.")

    async def ui_myrole(self, interaction: Any) -> None:
        if self.engine is None or interaction.user.id not in self.engine.s.players:
            await self._reply(interaction, "Bạn không tham gia ván này.")
            return
        p = self.engine.s.get(interaction.user.id)
        text = self.engine.role_card_text(p.user_id) + ("" if p.alive else "\n\n💀 Bạn đã chết.")
        f = role_file(p.role)
        kw: dict[str, Any] = {"view": V2Message(text[:1990]), "ephemeral": True}
        if f:
            kw["files"] = [f]
        if interaction.response.is_done():
            await interaction.followup.send(**kw)
        else:
            await interaction.response.send_message(**kw)

    # ================= start flow =================
    async def check_dms(self) -> list[int]:
        failed = []
        for uid in self.players:
            m = await self.dm(uid, view=V2Message("🐺 **Ma Sói:** kiểm tra DM thành công! Vai trò bí mật của bạn sẽ được gửi tại đây."))
            if m is None:
                failed.append(uid)
        return failed

    async def start_flow(self, by: int, interaction: Any = None) -> None:
        async with self._start_lock:
            if self.status != "lobby":
                await self._reply(interaction, "Phòng không ở trạng thái chờ.")
                return
            n = len(self.players)
            if n < self.cfg.min_players:
                await self._reply(interaction, f"❌ Cần ít nhất **{self.cfg.min_players}** người (hiện có {n}).")
                return
            if n > self.cfg.max_players:
                await self._reply(interaction, "❌ Quá số người tối đa.")
                return
            roles = build_role_list(n)
            errors, warnings = validate_role_list(roles, n, self.cfg)
            if errors:
                await self._reply(interaction, "❌ **Không thể bắt đầu:**\n" + "\n".join(f"• {e}" for e in errors))
                return
            self.status = "checking"
            await self.refresh_lobby()
            await self._reply(interaction, "⏳ Đang kiểm tra DM của người chơi…")
            failed = await self.check_dms()
            if failed:
                self.status = "lobby"
                await self.refresh_lobby()
                view = DMFailView(self, failed)
                await self.channel.send(view=view, allowed_mentions=NO_PING)
                return
            if self.lobby_task and not self.lobby_task.done():
                self.lobby_task.cancel()
            await self._begin_game(roles, warnings)

    async def _begin_game(self, roles: list[Role], warnings: list[str]) -> None:
        eng = GameEngine.create(GameState.new_id(), self.guild_id, getattr(self.channel, "id", 0), self.host_id, self.cfg,
                                list(self.players.items()))
        eng.deal_roles(roles)
        eng.start()
        self.engine = eng
        self.status = "running"
        self._witch_present = any(p.role == Role.WITCH or p.original_role == Role.WITCH for p in eng.s.players.values())
        await self._drop_lobby()                                  # lobby is over -> delete it
        failed = []
        for p in eng.s.players.values():
            f = role_file(p.role)
            m = await self.dm(p.user_id, view=V2Message(eng.role_card_text(p.user_id)[:1990]), **({"files": [f]} if f else {}))
            if m is None:
                failed.append(p.name)
        text = game_start(len(self.players), roles_summary(roles))
        if failed:
            text += f"\n❗ Không gửi được thẻ vai cho: {', '.join(failed)} (dùng nút **Vai của tôi**)."
        await self.say(text)
        await self.mgr.db.save_snapshot(eng.s)
        self.task = asyncio.create_task(self.run_game())

    # ================= game loop =================
    async def run_game(self, resume: bool = False) -> None:
        eng = self.engine
        s = eng.s
        try:
            if resume:
                self._resume_wait = True
                await self.say("# ♻️ LÀNG ĐƯỢC KHÔI PHỤC\n*Bot vừa khởi động lại. Ván đấu tiếp tục từ nơi dang dở; các lượt đang chờ được mở lại.*")
            while s.status == "running" and s.victory is None:
                if s.pending_hunters:
                    await self._handle_hunters()
                    continue
                if s.phase == Phase.SETUP:
                    await self._setup()
                elif s.phase == Phase.NIGHT:
                    await self._night()
                elif s.phase in (Phase.DAY_DISCUSS, Phase.DAY_VOTE):
                    await self._day()
                else:
                    break
                await self.mgr.db.save_snapshot(s)
            if s.victory is not None:
                await self._finish()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("game %s crashed", s.game_id)
            await self.say("# ⚠️ LỖI NỘI BỘ\nVán đấu gặp lỗi và bị hủy. Mọi người có thể mở phòng mới bằng lệnh `masoi`.")
            eng.end(interrupted=True)
            await self.mgr.db.mark_interrupted(s.game_id)
            self.status = "closed"
        finally:
            await self.cleanup()
            self.mgr.release(self)

    async def _sleep(self, seconds: float, early: Optional[asyncio.Event] = None) -> None:
        s = self.engine.s
        if self._resume_wait:
            seconds = max(5.0, s.phase_deadline - time.time())
            self._resume_wait = False
        s.phase_deadline = time.time() + seconds
        if early is None:
            await asyncio.sleep(seconds)
            return
        try:
            await asyncio.wait_for(early.wait(), seconds)
        except asyncio.TimeoutError:
            pass

    def _alive_list(self) -> str:
        eng = self.engine
        lines = []
        for p in eng.s.players.values():
            if p.alive:
                lines.append(f"🟢 <@{p.user_id}>" + (" 🤪" if p.idiot_revealed else ""))
            else:
                role = f" — *{get_def(p.role).name}*" if eng.s.cfg.reveal_role_on_death else ""
                lines.append(f"💀 ~~<@{p.user_id}>~~{role}")
        return "\n".join(lines)

    async def _board(self, title: str, seconds: float = 0) -> None:
        """Status board (plain message with classic buttons), re-posted each phase so it stays at the bottom."""
        s = self.engine.s
        text = (f"## 📋 {title}\n⏳ Giai đoạn kết thúc <t:{int(time.time() + seconds)}:R> • "
                f"Còn sống: **{len(s.alive_players())}/{len(s.players)}**\n{self._alive_list()}")
        await self._delete(self.board_msg)
        self.board_msg = await self.channel.send(view=BoardView(self, text[:1990]), allowed_mentions=NO_PING)

    # ---- prompts ----
    async def _send_prompts(self, witch: bool = False, seconds: int = 0) -> None:
        eng, s = self.engine, self.engine.s
        token = self._new_token()
        self._outstanding = set()
        self._early = asyncio.Event()
        players = eng.witch_candidates() if witch else s.alive_players()
        for p in players:
            notified = False
            for spec, opts, reason in eng.prompts_for(p.user_id):
                if reason:
                    if reason.startswith("🌑") and not notified:
                        notified = True
                        await self.dm(p.user_id, view=V2Message(f"# 🌑 BỊ NGUYỀN RỦA\n{reason}"))
                    continue
                if not opts:
                    continue
                n_min, n_max = spec.n_min, spec.n_max
                info = ""
                if spec.kind == "wolf_vote":
                    if s.ctx.extra_attack:
                        n_max = 2
                        info = "🐺 Đêm nay bầy sói được cắn **2 người** (đòn báo thù của Sói Con)."
                    if s.cfg.wolves_know_each_other:
                        mates = [q.name for q in s.alive_players() if q.team in (Team.WOLF, Team.WHITE_WOLF) and q.user_id != p.user_id]
                        if mates:
                            info += ("\n" if info else "") + "🐺 Đồng đội: " + ", ".join(f"**{m}**" for m in mates)
                elif spec.kind == "piper_charm":
                    n_max = min(n_max, s.cfg.piper_per_night)
                elif spec.kind.startswith("witch"):
                    names = ", ".join(f"**{s.players[v].name}**" for v in s.ctx.victims) or "không ai"
                    info = f"🩸 Nạn nhân của bầy sói đêm nay: {names}"
                header = prompt_text(spec.kind, spec.label, info, seconds)
                view = ActionPromptView(self, p.user_id, spec.kind, opts, token, header, n_min, n_max,
                                        ask_question=spec.kind == "medium_ask")
                msg = await self.dm(p.user_id, view=view)
                if msg is not None:
                    self.prompts.append((view, msg))
                    self._outstanding.add((p.user_id, spec.kind))
        if not self._outstanding:
            self._early.set()

    async def _close_prompts(self) -> None:
        self.active_tokens.clear()
        for view, msg in self.prompts:
            disable_all(view)
            try:
                if hasattr(view, "text") and hasattr(view, "render"):
                    view.text.content = (view.render() + "\n\n-# ⏰ Hết giờ.")[:4000]
                await msg.edit(view=view)
            except Exception:  # noqa: BLE001
                pass
        self.prompts.clear()

    async def handle_action(self, uid: int, kind: str, targets: list[int], extra: dict, token: int) -> tuple[bool, str]:
        async with self.lock:
            if not self.token_valid(token):
                return False, "⏰ Lượt này đã kết thúc."
            eng = self.engine
            try:
                eng.submit(uid, kind, targets, extra)
            except RuleError as e:
                return False, f"❌ {e}"
            self._outstanding.discard((uid, kind))
            if not self._outstanding and self._early is not None:
                self._early.set()
            who = eng.s.get(uid)
            if kind == "wolf_vote" and eng.s.cfg.wolves_know_each_other:
                names = ", ".join(eng.s.get(t).name for t in targets)
                for q in eng.s.alive_players():
                    if q.team in (Team.WOLF, Team.WHITE_WOLF) and q.user_id != uid:
                        await self.dm(q.user_id, view=V2Message(f"🐺 **{who.name}** đã chọn: **{names}**"))
        return True, "✅ Đã ghi nhận lựa chọn. Bạn có thể đổi lại đến hết giờ."

    async def handle_skip(self, uid: int, kind: str, token: int) -> tuple[bool, str]:
        async with self.lock:
            if not self.token_valid(token):
                return False, "⏰ Lượt này đã kết thúc."
            self.engine.withdraw(uid, kind)
            self._outstanding.discard((uid, kind))
            if not self._outstanding and self._early is not None:
                self._early.set()
        return True, "⏭️ Bạn đã bỏ qua lượt này."

    # ---- delivery ----
    def _death_lines(self, rep: NightReport) -> str:
        cfg = self.engine.s.cfg
        return "\n\n".join(death_story(self.engine.s.get(d.user_id).name, get_def(Role(d.role)).name, d.cause,
                                       cfg.reveal_role_on_death, cfg.reveal_death_cause) for d in rep.deaths)

    async def _deliver(self, rep: NightReport, dawn: bool = False) -> None:
        per_user: dict[int, list[str]] = {}
        public: list[str] = []
        for m in rep.messages:
            (public if m.to is None else per_user.setdefault(m.to, [])).append(m.text)
        if dawn:
            await self.say(dawn_header(bool(rep.deaths)) + ("\n\n" + self._death_lines(rep) if rep.deaths else ""))
        elif rep.deaths:
            await self.say("# 💀 CÓ NGƯỜI VỪA NGÃ XUỐNG\n" + self._death_lines(rep))
        for t in public:
            await self.say(t)
        night = self.engine.s.night
        for uid, texts in per_user.items():
            body = f"## 📨 Tin riêng — đêm {night}\n" + "\n\n".join(texts)
            for part in chunk_text(body, 3900):
                await self.dm(uid, view=V2Message(part))

    async def _handle_hunters(self) -> None:
        eng, s = self.engine, self.engine.s
        while s.pending_hunters and self.status == "running":
            hid = s.pending_hunters[0]
            opts = eng.hunter_options(hid)
            token = self._new_token()
            fut = asyncio.get_running_loop().create_future()
            self.hunter_futures[hid] = fut
            target: Optional[int] = None
            msg = None
            view = None
            if opts:
                header = prompt_text("hunter_shot", "Bắn một người", "", int(self.cfg.hunter_seconds))
                view = ActionPromptView(self, hid, "hunter_shot", opts, token, header, hunter=True)
                msg = await self.dm(hid, view=view)
            await self.say(HUNTER_CALL.format(name=s.get(hid).name))
            if msg is not None:
                self.prompts.append((view, msg))
                try:
                    target = await asyncio.wait_for(asyncio.shield(fut), self.cfg.hunter_seconds)
                except asyncio.TimeoutError:
                    target = None
            self.hunter_futures.pop(hid, None)
            await self._close_prompts()
            async with self.lock:
                try:
                    rep = eng.hunter_shoot(hid, target)
                except RuleError:
                    rep = eng.hunter_shoot(hid, None)
            await self._deliver(rep)
        await self.mgr.db.save_snapshot(s)

    async def handle_hunter(self, uid: int, target: Optional[int], token: int) -> tuple[bool, str]:
        fut = self.hunter_futures.get(uid)
        if not self.token_valid(token) or fut is None or fut.done():
            return False, "⏰ Lượt bắn đã kết thúc."
        if target is not None and target not in {i for i, _ in self.engine.hunter_options(uid)}:
            return False, "❌ Mục tiêu không hợp lệ."
        fut.set_result(target)
        return True, "🏹 Đã chọn mục tiêu." if target else "⏭️ Bạn bỏ qua phát bắn."

    # ---- setup / night / day ----
    async def _setup(self) -> None:
        eng, s = self.engine, self.engine.s
        for stage, end in (("S1", eng.end_setup_stage1), ("S2", eng.end_setup_stage2)):
            if s.stage != stage:
                continue
            actors = eng.setup_actors(stage)
            if actors:
                await self.say("# 🌘 ĐÊM CHUẨN BỊ\n*Trước khi trăng đầu tiên mọc, định mệnh của một vài người đang âm thầm được viết lại... Hãy kiểm tra **DM**.*")
                await self._setup_prompts(stage, actors)
                await self._sleep(self.cfg.setup_seconds, self._early if self.cfg.early_end_night else None)
                await self._close_prompts()
            async with self.lock:
                rep = end()
            await self._deliver(rep)
        async with self.lock:
            eng.begin_night()

    async def _setup_prompts(self, stage: str, actors: list[int]) -> None:
        eng = self.engine
        token = self._new_token()
        self._outstanding = set()
        self._early = asyncio.Event()
        for uid in actors:
            for spec, opts, reason in eng.prompts_for(uid):
                if reason or not opts:
                    continue
                header = prompt_text(spec.kind, spec.label, "", int(self.cfg.setup_seconds))
                if spec.kind == "thief_choose":
                    pass
                view = ActionPromptView(self, uid, spec.kind, opts, token, header, spec.n_min, spec.n_max)
                msg = await self.dm(uid, view=view)
                if msg is not None:
                    self.prompts.append((view, msg))
                    self._outstanding.add((uid, spec.kind))
        if not self._outstanding:
            self._early.set()

    async def _night(self) -> None:
        eng, s = self.engine, self.engine.s
        if s.stage == "A":
            await self.say(night_start(s.night, int(self.cfg.night_seconds)))
            await self._board(f"Đêm {s.night}", self.cfg.night_seconds)
            await self._send_prompts(seconds=int(self.cfg.night_seconds))
            await self._sleep(self.cfg.night_seconds, self._early if self.cfg.early_end_night else None)
            await self._close_prompts()
            async with self.lock:
                eng.end_stage_a()
            await self.mgr.db.save_snapshot(s)
        if s.stage == "B":
            if self._witch_present:
                await self._send_prompts(witch=True, seconds=int(self.cfg.witch_seconds))
                await self._sleep(self.cfg.witch_seconds, self._early if self.cfg.early_end_night else None)
                await self._close_prompts()
            async with self.lock:
                rep = eng.resolve_night()
            await self._deliver(rep, dawn=True)
            if s.pending_hunters:
                await self._handle_hunters()
            if s.victory is not None:
                return
            async with self.lock:
                eng.begin_day()

    async def _day(self) -> None:
        eng, s = self.engine, self.engine.s
        if s.phase == Phase.DAY_DISCUSS:
            await self.say(day_discuss(s.day, len(s.alive_players()), int(self.cfg.discuss_seconds)))
            await self._board(f"Ngày {s.day}", self.cfg.discuss_seconds)
            await self._sleep(self.cfg.discuss_seconds)
            async with self.lock:
                eng.open_vote()
        elif eng.vote_box is None:
            async with self.lock:
                eng.open_vote()
        await self._vote_round()
        if s.pending_hunters:
            await self._handle_hunters()
        if s.victory is not None:
            return
        async with self.lock:
            eng.begin_night()

    def _vote_header(self, box: Any, runoff: bool) -> str:
        return (vote_open(int(self.cfg.vote_seconds), runoff) +
                f"\n📥 Đã bỏ phiếu: **{len(box.votes)}/{len(box.voters)}**")

    async def _vote_round(self, runoff: bool = False) -> None:
        eng, s = self.engine, self.engine.s
        box = eng.vote_box
        token = self._new_token()
        self._early = asyncio.Event()
        cands = [(i, s.get(i).name) for i in box.candidates]
        self.vote_panel = VotePanel(self, cands, token, self.cfg.allow_abstain, self._vote_header(box, runoff))
        self.vote_msg = await self.channel.send(view=self.vote_panel, allowed_mentions=NO_PING)
        if not box.voters:
            self._early.set()
        await self._sleep(self.cfg.vote_seconds, self._early)
        self.active_tokens.discard(token)
        await self._delete(self.vote_msg)
        self.vote_msg = None
        async with self.lock:
            rep, res = eng.close_vote()
        if res.needs_runoff:
            await self.say("# ⚖️ HÒA PHIẾU!\n*Làng chia làm hai phe không ai chịu ai.* Giữa " +
                           ", ".join(f"**{s.get(i).name}**" for i in res.tied) + " sẽ có một vòng phụ!")
            async with self.lock:
                eng.open_vote(res.tied)
            await self._vote_round(runoff=True)
            return
        lines = [f"🔸 **{s.get(t).name}** — {c} phiếu" for t, c in sorted(res.counts.items(), key=lambda x: -x[1])]
        if res.abstain:
            lines.append(f"🏳️ Phiếu trắng — {res.abstain}")
        await self.say("## 📊 Kết quả kiểm phiếu\n" + ("\n".join(lines) if lines else "*Không ai bỏ phiếu.*"))
        if res.executed is not None:
            p = s.get(res.executed)
            if p.alive:                                   # Idiot survives: engine added a public message
                pass
            else:
                await self.say(execution_story(p.name, get_def(p.role).name, s.cfg.reveal_role_on_death))
        else:
            await self.say(pick(NO_EXECUTION))
        rep.deaths = [d for d in rep.deaths if d.cause != "EXECUTION"]       # already told by the execution story
        await self._deliver(rep)

    async def handle_vote(self, interaction: Any, target: int, token: int) -> None:
        if not self.token_valid(token):
            await self._reply(interaction, "⏰ Phiên bỏ phiếu đã kết thúc.")
            return
        async with self.lock:
            eng = self.engine
            try:
                eng.cast_vote(interaction.user.id, target)
            except RuleError as e:
                await self._reply(interaction, f"❌ {e}")
                return
            box = eng.vote_box
            if len(box.votes) >= len(box.voters) and self._early is not None:
                self._early.set()
        who = "bỏ phiếu **trắng**" if target == ABSTAIN else f"bỏ phiếu cho **{self.engine.s.get(target).name}**"
        await self._reply(interaction, f"✅ Bạn đã {who}. Bạn có thể đổi ý đến hết giờ — phiếu của bạn được giữ kín.")
        if self.vote_panel and self.vote_msg:
            self.vote_panel.header = self._vote_header(box, False)
            self.vote_panel.text.content = self.vote_panel.render()[:4000]
            try:
                await self.vote_msg.edit(view=self.vote_panel)
            except Exception:  # noqa: BLE001
                pass

    # ---- leaving ----
    async def on_member_left(self, uid: int) -> None:
        if self.status == "lobby":
            await self.remove_player(uid)
            return
        if self.status == "running" and uid in self.engine.s.players and self.cfg.leave_server_policy == "die":
            async with self.lock:
                if not self.engine.s.get(uid).alive:
                    return
                rep = self.engine.remove_player(uid)
            await self.say(f"# 🚪 MỘT NGƯỜI BỎ LÀNG ĐI\n**{self.engine.s.get(uid).name}** đã rời khỏi máy chủ và biến mất khỏi ván đấu.")
            await self._deliver(rep)

    # ---- finish ----
    async def _finish(self) -> None:
        eng = self.engine
        s = eng.s
        v = s.victory
        eng.end()
        self.status = "ended"
        story = victory_story(v.teams, v.reason, v.draw)
        if not v.draw and v.winners:
            story += "\n🏆 **Người chiến thắng:** " + ", ".join(f"<@{u}>" for u in v.winners)
        rows = []
        for p in s.players.values():
            tag = "🟢" if p.alive else "💀"
            changed = "" if p.original_role == p.role else f" *(ban đầu: {get_def(p.original_role).name})*"
            rows.append(f"{tag} <@{p.user_id}> — {get_def(p.role).emoji} **{get_def(p.role).name}**{changed}")
        await self.say(story)
        await self.say("## 🎭 Bảng vai trò được hé lộ\n" + "\n".join(rows))
        await self._delete(self.board_msg)
        self.board_msg = None
        await self.mgr.db.finalize_game(s)


class GameManager:
    def __init__(self, bot: Any, db: MasoiDB) -> None:
        self.bot, self.db = bot, db
        self.rooms: dict[str, GameRoom] = {}
        self.channel_room: dict[int, GameRoom] = {}
        self.user_room: dict[int, GameRoom] = {}

    async def create_room(self, guild_id: int, channel: Any, host_id: int, host_name: str, cfg: Optional[GameConfig] = None) -> GameRoom:
        if await self.db.is_banned(host_id):
            raise RoomError("Bạn không được phép chơi Ma Sói.")
        if host_id in self.user_room:
            raise RoomError("Bạn đang ở trong một phòng/ván Ma Sói khác.")
        cid = getattr(channel, "id", 0)
        if cid in self.channel_room:
            raise RoomError("Kênh này đã có một phòng Ma Sói đang hoạt động.")
        room = GameRoom(self, GameState.new_id(), guild_id, channel, host_id, cfg or GameConfig())
        self.rooms[room.id] = room
        self.channel_room[cid] = room
        await room.add_player(host_id, host_name)
        await room.post_lobby()
        return room

    def release(self, room: GameRoom) -> None:
        self.rooms.pop(room.id, None)
        if room.engine is not None:
            self.rooms.pop(room.engine.s.game_id, None)
        cid = getattr(room.channel, "id", 0)
        if self.channel_room.get(cid) is room:
            del self.channel_room[cid]
        for uid in [u for u, r in self.user_room.items() if r is room]:
            del self.user_room[uid]

    async def on_member_remove(self, guild_id: int, uid: int) -> None:
        room = self.user_room.get(uid)
        if room is not None and room.guild_id == guild_id:
            await room.on_member_left(uid)

    async def recover(self) -> int:
        """Restore running games from snapshots; unrecoverable ones are marked interrupted."""
        n = 0
        for data in await self.db.load_snapshots():
            try:
                s = GameState.from_dict(data)
                channel = self.bot.get_channel(s.channel_id)
                if s.status != "running" or channel is None or s.victory is not None:
                    await self.db.mark_interrupted(s.game_id)
                    continue
                eng = GameEngine(s)
                room = GameRoom(self, s.game_id, s.guild_id, channel, s.host_id, s.cfg)
                room.engine, room.status = eng, "running"
                room.players = {p.user_id: p.name for p in s.players.values()}
                room._witch_present = any(p.original_role == Role.WITCH for p in s.players.values())
                self.rooms[s.game_id] = room
                self.channel_room[s.channel_id] = room
                for uid in room.players:
                    self.user_room[uid] = room
                if s.phase == Phase.DAY_VOTE:
                    eng.vote_box = None           # votes are not persisted: reopen the vote
                room.task = asyncio.create_task(room.run_game(resume=True))
                n += 1
            except Exception:  # noqa: BLE001
                log.exception("cannot recover a game")
                await self.db.mark_interrupted(data.get("game_id", ""))
        return n

    async def shutdown(self) -> None:
        for room in list(self.rooms.values()):
            if room.status == "running" and room.engine:
                await self.db.save_snapshot(room.engine.s)       # keep for recovery
                if room.task and not room.task.done():
                    room.task.cancel()
            elif room.lobby_task:
                room.lobby_task.cancel()

