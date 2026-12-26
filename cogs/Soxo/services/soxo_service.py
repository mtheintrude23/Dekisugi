import random
import string
from config import PRIZE_STRUCTURE, PRIZES

def generate_results():
    results = {}
    for prize in PRIZE_STRUCTURE:
        key = prize["key"]
        count = prize["count"]
        digits = prize["digits"]
        results[key] = [''.join(random.choices(string.digits, k=digits)) for _ in range(count)]
    return results

def check_ticket(ticket_number: str, results: dict):
    wins = []
    for prize in PRIZE_STRUCTURE:
        key = prize["key"]
        digits = prize["digits"]
        suffix = ticket_number[-digits:]
        for num in results.get(key, []):
            if suffix == num:
                wins.append({
                    "prize_key": key,
                    "winning_number": num,
                    "reward": PRIZES.get(key, 0)
                })
    # Chống trùng lặp giải
    unique_wins = {f"{w['prize_key']}_{w['winning_number']}": w for w in wins}.values()
    return list(unique_wins)