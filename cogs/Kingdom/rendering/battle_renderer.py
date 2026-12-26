from .card_renderer import render_card
def _fmt_reward(reward):
    if not reward:return "không có"
    if isinstance(reward,dict):return ", ".join(f"{k} +{v}" for k,v in reward.items())
    return str(reward)
def render_battle_report(attacker,defender,result,attacker_start,defender_start,attacker_end,defender_end,reward,duration=0):
    result_label={"victory":"CHIẾN THẮNG","defeat":"THẤT BẠI","draw":"HÒA"}.get(str(result).lower(),str(result).upper())
    lines=[f"{attacker}  vs  {defender}",f"Kết quả: {result_label}",f"Quân ban đầu: {attacker_start} vs {defender_start}",f"Quân còn lại: {attacker_end} vs {defender_end}",f"Phần thưởng: {_fmt_reward(reward)}",f"Thời lượng: {duration}s"]
    return render_card("BÁO CÁO CHIẾN TRƯỜNG",lines,(900,420))
