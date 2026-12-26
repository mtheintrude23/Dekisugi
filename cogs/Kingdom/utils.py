from datetime import datetime, timezone
def now_ts() -> int:
    return int(datetime.now(timezone.utc).timestamp())
def fmt_num(value) -> str:
    return f"{int(value):,}".replace(",", ".")
def progress_bar(value: float, total: float, width: int = 12) -> str:
    if total <= 0: return "░" * width
    filled = max(0, min(width, round(width * value / total)))
    return "█" * filled + "░" * (width - filled)
def resource_text(resources: dict) -> str:
    labels = {"gold":"🪙 Vàng","wood":"🪵 Gỗ","stone":"🪨 Đá","food":"🌾 Lương thực","iron":"⛓️ Sắt","gems":"💎 Ngọc","research":"🔬 Nghiên cứu"}
    return "\n".join(f"{labels.get(k,k)}: **{fmt_num(v)}**" for k,v in resources.items())


def fmt_duration(seconds) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}g {m}p"
    if m:
        return f"{m}p {s}s" if s else f"{m}p"
    return f"{s}s"


def fmt_cost(cost: dict, have: dict = None) -> str:
    """'🪙 160 · 🪵 120'; nếu có `have` thì thêm ✅/❌ theo khả năng chi trả."""
    from .constants import RESOURCE_ICONS
    parts = []
    for k, v in cost.items():
        mark = ""
        if have is not None:
            mark = "✅" if have.get(k, 0) >= v else "❌"
        parts.append(f"{mark}{RESOURCE_ICONS.get(k, '')} {fmt_num(v)}")
    return " · ".join(parts) if parts else "Miễn phí"


def can_afford(cost: dict, have: dict) -> bool:
    return all(have.get(k, 0) >= v for k, v in cost.items())
