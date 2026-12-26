from ..constants import RESOURCES
from ..config import OFFLINE_CAP_SECONDS
def production_rates(buildings, technologies=None, kingdom=None):
    technologies = technologies or {}
    kingdom = kingdom or {}
    rates = {k:0.0 for k in RESOURCES}
    mapping = {"farm":"food","lumber_mill":"wood","quarry":"stone","iron_mine":"iron","market":"gold","library":"research"}
    bonuses = {"food":1+technologies.get("agriculture",0)*.1,"stone":1+technologies.get("mining",0)*.1,"iron":1+technologies.get("mining",0)*.1}
    for b in buildings:
        kind, level = b["kind"], b["level"]
        if kind in mapping:
            resource = mapping[kind]
            rates[resource] += (8 + level*14) * (bonuses.get(resource,1))
    rates["gold"] += 3
    try: terrain = kingdom["terrain"]
    except (KeyError, TypeError, IndexError): terrain = None
    try: direction = kingdom["direction"]
    except (KeyError, TypeError, IndexError): direction = None
    if terrain == "forest": rates["wood"] *= 1.10
    elif terrain == "mountain": rates["stone"] *= 1.10; rates["iron"] *= 1.10
    elif terrain == "plains": rates["food"] *= 1.10
    elif terrain == "coast": rates["gold"] *= 1.05
    if direction == "economy":
        for key in ("gold", "wood", "stone", "food", "iron"): rates[key] *= 1.05
    elif direction == "technology": rates["research"] *= 1.15
    return rates
def storage_capacity(buildings):
    level = sum(b["level"] for b in buildings if b["kind"]=="warehouse")
    return 5000 + level*5000
def maintenance(units):
    return sum(int(row["quantity"]) for row in units)*1
def accrue(elapsed, rates, cap=OFFLINE_CAP_SECONDS):
    seconds = max(0,min(int(elapsed),cap))
    return {k:int(v*seconds/3600) for k,v in rates.items()}
