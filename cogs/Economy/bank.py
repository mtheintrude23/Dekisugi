"""Ngân hàng ZenCash
- Sổ tiết kiệm: lãi suất RANDOM mỗi kỳ 5 tiếng, cộng thẳng vào sổ.
- Vay ngân hàng: phải trả đủ trong 1 tuần, quá hạn thì ngân hàng siết nợ.
Dùng chung Wallet với economy.py / blackjack.py. Load như blackjack.py (có hàm setup ở cuối file).
"""
import asyncio
import hashlib
import hmac
import json
import os
import random
import secrets
import sqlite3
import time
import traceback
from contextlib import closing

import discord
from discord import app_commands
from discord.ext import commands, tasks

from wallet import Wallet

MONEY = "<:cun_money:1581528656772206603>"
NO_PING = discord.AllowedMentions.none()

# ================= CẤU HÌNH =================
BANK_FILE = "/home/container/bank_data.json"  # chỉ lưu sổ tiết kiệm/lãi suất
BANK_DB = "/home/container/bank.db"          # tài khoản ngân hàng/khoản vay/giao dịch
BANK_ANNOUNCE_CHANNEL_ID = 1559191843915173938   # kênh thông báo lãi suất mỗi kỳ (0 = không thông báo)
DAY = 24 * 60 * 60
WEEK = 7 * DAY
SAVINGS_PERIOD = 5 * 60 * 60            # kỳ trả lãi sổ tiết kiệm: mỗi 5 tiếng
RATE_HISTORY_KEEP = 20

# --- Sổ tiết kiệm ---
SAVINGS_MIN_DEPOSIT = 1_000
# (trọng số %, lãi tối thiểu %, lãi tối đa %) - mỗi kỳ 5 tiếng bốc 1 mức rồi random trong khoảng đó
SAVINGS_RATE_TIERS = [
    (70.0, 0.5, 8.0),
    (25.0, 8.0, 30.0),
    (4.8, 30.0, 300.0),
    (0.2, 300.0, 10_000.0),
]
SAVINGS_JACKPOT_RATE = 100_000_000_000   # lãi suất jackpot (%): 100,000,000,000%
SAVINGS_JACKPOT_CHANCE = 0.000001        # xác suất jackpot mỗi kỳ (0.0001%)
SAVINGS_BALANCE_CAP = 2 ** 62            # trần số dư sổ, tránh tràn số nguyên 64-bit của database

# --- Vay ngân hàng ---
LOAN_MIN = 1_000
LOAN_MAX = 50_000_000
LOAN_FEE_PERCENT = 29                    # phí vay cộng vào số nợ (0 = không phí)
LOAN_TERM = WEEK                        # hạn trả: 1 tuần
LOAN_BAN_SECONDS = 30 * 24 * 60 * 60     # bị siết nợ -> "nợ xấu", cấm vay trong 30 ngày

# --- Chuyển khoản (OTP qua DM) ---
ACCOUNT_NUMBER_LEN = 11                  # độ dài số tài khoản (khớp db_create_account)
TRANSFER_MIN = 1                         # số tiền chuyển tối thiểu
TRANSFER_MAX = 0                         # hạn mức mỗi giao dịch (0 = không giới hạn)
TRANSFER_OTP_TTL = 5 * 60                # OTP có hiệu lực 5 phút
TRANSFER_OTP_MAX_FAILS = 3               # nhập sai tối đa 3 lần
TRANSFER_CREATE_COOLDOWN = 10            # giây tối thiểu giữa 2 lần tạo OTP của cùng 1 người


# ================= LOGIC THUẦN =================
def roll_rate() -> float:
    """Random lãi suất (%) cho một kỳ trả lãi."""
    if random.random() < SAVINGS_JACKPOT_CHANCE:
        return float(SAVINGS_JACKPOT_RATE)
    _, lo, hi = random.choices(SAVINGS_RATE_TIERS, weights=[t[0] for t in SAVINGS_RATE_TIERS])[0]
    return round(random.uniform(lo, hi), 1)


def calc_interest(balance: int, rate: float) -> int:
    """Lãi = số dư * rate% (làm tròn xuống, tính bằng số nguyên cho chính xác)."""
    return balance * round(rate * 10) // 1000


def fmt_rate(rate: float) -> str:
    return f"{rate:,.1f}%"


def default_state() -> dict:
    return {"day": 0, "next_payout": None, "rates": [], "savings": {}, "loans": {}, "blacklist": {}, "announce_message_id": None}


def load_state() -> dict:
    state = default_state()
    try:
        with open(BANK_FILE, "r", encoding="utf-8") as f:
            state.update(json.load(f))
    except FileNotFoundError:
        pass
    except Exception:
        traceback.print_exc()
    # tương thích dữ liệu cũ (lưu theo "week") -> "day"
    if "week" in state:
        state["day"] = max(state["day"], state.pop("week"))
    for r in state["rates"]:
        if "week" in r and "day" not in r:
            r["day"] = r.pop("week")
    return state


def save_state(state: dict) -> bool:
    try:
        tmp = BANK_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, BANK_FILE)
        return True
    except Exception:
        traceback.print_exc()
        return False


def apply_daily(state: dict, rate: float | None = None) -> dict:
    """Trả lãi một kỳ và ghi lại chính xác từng người nhận được bao nhiêu."""
    if rate is None:
        rate = roll_rate()
    state["day"] += 1
    paid = accounts = 0
    payouts = []

    for uid, acc in list(state["savings"].items()):
        base = acc["balance"]
        interest = calc_interest(base, rate) if base > 0 else 0
        new_balance = min(SAVINGS_BALANCE_CAP, base + interest)
        actual_interest = new_balance - base

        if actual_interest > 0:
            paid += actual_interest
            accounts += 1
            payouts.append({"uid": str(uid), "interest": actual_interest})

        acc["balance"] = new_balance
        acc["balance"] = min(SAVINGS_BALANCE_CAP, acc["balance"] + acc["pending"])
        acc["pending"] = 0

        if acc["balance"] <= 0:
            del state["savings"][uid]

    state["rates"].append({"day": state["day"], "rate": rate, "ts": int(time.time())})
    del state["rates"][:-RATE_HISTORY_KEEP]
    return {
        "day": state["day"],
        "rate": rate,
        "paid": paid,
        "accounts": accounts,
        "payouts": payouts,
    }


def parse_amount(text: str, all_value: int | None = None) -> int | None:
    t = text.strip().lower().replace(",", "").replace("_", "").replace(" ", "")
    if t in ("all", "tatca", "het", "max"):
        return all_value
    mult = 1
    if t.endswith("k"): mult, t = 1_000, t[:-1]
    elif t.endswith("m"): mult, t = 1_000_000, t[:-1]
    elif t.endswith("b"): mult, t = 1_000_000_000, t[:-1]
    return int(t) * mult if t.isdigit() else None


def payout_view(s: dict) -> discord.ui.LayoutView:
    """Thông báo Components V2, liệt kê tiền lãi của từng người trong cùng một tin nhắn."""
    jackpot = s["rate"] >= SAVINGS_JACKPOT_RATE
    title = "# 🎰 JACKPOT SỔ TIẾT KIỆM!!!" if jackpot else "# 🏦 TRẢ LÃI SỔ TIẾT KIỆM"

    payouts = s.get("payouts", [])
    if payouts:
        lines = [f"• <@{item['uid']}>: **+{item['interest']:,}** ZenCash" for item in payouts]
        detail = "\n".join(lines)
        # Discord TextDisplay có giới hạn độ dài; giữ tin nhắn hợp lệ khi có rất nhiều người.
        if len(detail) > 3500:
            shown = []
            length = 0
            for line in lines:
                if length + len(line) + 1 > 3300:
                    break
                shown.append(line)
                length += len(line) + 1
            remaining = len(lines) - len(shown)
            detail = "\n".join(shown) + f"\n… và **{remaining} người khác**."
    else:
        detail = "Chưa có người nào nhận lãi trong kỳ này."

    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(content=title),
        discord.ui.TextDisplay(content=f"📅 Ngày **{s['day']}**\n## Lãi suất: {fmt_rate(s['rate'])}"),
        discord.ui.Separator(),
        discord.ui.TextDisplay(content=f"{MONEY} Tổng lãi đã cộng: **{s['paid']:,}** ZenCash cho **{s['accounts']}** người."),
        discord.ui.TextDisplay(content="## 👥 Chi tiết tiền lãi từng người\n" + detail),
        discord.ui.Separator(visible=False),
        discord.ui.TextDisplay(content=f"-# Dùng `stk xem` để xem sổ, `stk rut` để rút tiền • Kỳ sau: <t:{s['next']}:R>"),
        accent_colour=discord.Colour.gold() if jackpot else discord.Colour.green(),
    ))
    return view



# ================= SQLITE: TÀI KHOẢN NGÂN HÀNG =================
def _db_connect() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(BANK_DB) or ".", exist_ok=True)
    conn = sqlite3.connect(BANK_DB, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def init_bank_db() -> None:
    with _db_connect() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS bank_accounts (
            user_id TEXT PRIMARY KEY,
            account_number TEXT NOT NULL UNIQUE,
            balance INTEGER NOT NULL DEFAULT 0 CHECK(balance >= 0),
            created_at INTEGER NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS bank_loans (
            user_id TEXT PRIMARY KEY,
            principal INTEGER NOT NULL,
            owed INTEGER NOT NULL,
            taken INTEGER NOT NULL,
            due INTEGER NOT NULL,
            channel_id INTEGER
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS bank_blacklist (
            user_id TEXT PRIMARY KEY,
            until_ts INTEGER NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS bank_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            action TEXT NOT NULL,
            amount INTEGER NOT NULL,
            balance_after INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            note TEXT
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_bank_tx_user ON bank_transactions(user_id, id DESC)")
        # Mỗi mã giao dịch chuyển khoản chỉ được ghi một lần (PRIMARY KEY) -> chống xử lý trùng.
        conn.execute("""CREATE TABLE IF NOT EXISTS bank_transfers (
            ref TEXT PRIMARY KEY,
            sender_id TEXT NOT NULL,
            receiver_id TEXT NOT NULL,
            amount INTEGER NOT NULL,
            created_at INTEGER NOT NULL
        )""")


def db_get_account(user_id: int | str) -> dict | None:
    with _db_connect() as conn:
        row = conn.execute("SELECT * FROM bank_accounts WHERE user_id = ?", (str(user_id),)).fetchone()
        return dict(row) if row else None


def db_create_account(user_id: int | str) -> dict | None:
    uid = str(user_id)
    with _db_connect() as conn:
        row = conn.execute("SELECT * FROM bank_accounts WHERE user_id = ?", (uid,)).fetchone()
        if row:
            return dict(row)
        for _ in range(30):
            number = str(random.randint(10_000_000_000, 99_999_999_999))
            try:
                now = int(time.time())
                conn.execute(
                    "INSERT INTO bank_accounts(user_id, account_number, balance, created_at) VALUES(?,?,0,?)",
                    (uid, number, now),
                )
                conn.execute(
                    "INSERT INTO bank_transactions(user_id, action, amount, balance_after, created_at, note) VALUES(?,?,?,?,?,?)",
                    (uid, "OPEN", 0, 0, now, "Mở tài khoản ngân hàng"),
                )
                row = conn.execute("SELECT * FROM bank_accounts WHERE user_id = ?", (uid,)).fetchone()
                return dict(row)
            except sqlite3.IntegrityError:
                row = conn.execute("SELECT * FROM bank_accounts WHERE user_id = ?", (uid,)).fetchone()
                if row:
                    return dict(row)
        raise RuntimeError("Không thể tạo số tài khoản duy nhất, vui lòng thử lại.")


def db_change_balance(user_id: int | str, delta: int, action: str, note: str = "") -> int | None:
    """Cộng/trừ số dư nguyên tử. Trả số dư mới; None nếu không có tài khoản/không đủ tiền."""
    uid = str(user_id)
    with _db_connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT balance FROM bank_accounts WHERE user_id = ?", (uid,)).fetchone()
        if not row or int(row["balance"]) + delta < 0:
            conn.rollback()
            return None
        new_balance = int(row["balance"]) + delta
        now = int(time.time())
        conn.execute("UPDATE bank_accounts SET balance = ? WHERE user_id = ?", (new_balance, uid))
        conn.execute(
            "INSERT INTO bank_transactions(user_id, action, amount, balance_after, created_at, note) VALUES(?,?,?,?,?,?)",
            (uid, action, abs(delta), new_balance, now, note),
        )
        conn.commit()
        return new_balance


def db_get_loan(user_id: int | str) -> dict | None:
    with _db_connect() as conn:
        row = conn.execute("SELECT * FROM bank_loans WHERE user_id = ?", (str(user_id),)).fetchone()
        return dict(row) if row else None


def db_get_blacklist_until(user_id: int | str) -> int:
    with _db_connect() as conn:
        row = conn.execute("SELECT until_ts FROM bank_blacklist WHERE user_id = ?", (str(user_id),)).fetchone()
        return int(row["until_ts"]) if row else 0


def db_transactions(user_id: int | str, limit: int = 8) -> list[dict]:
    with _db_connect() as conn:
        rows = conn.execute(
            "SELECT * FROM bank_transactions WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (str(user_id), limit),
        ).fetchall()
        return [dict(r) for r in rows]


def db_get_account_by_number(account_number: str) -> dict | None:
    with _db_connect() as conn:
        row = conn.execute("SELECT * FROM bank_accounts WHERE account_number = ?", (str(account_number),)).fetchone()
        return dict(row) if row else None


def mask_account(number: str) -> str:
    number = str(number)
    return f"{number[:3]}•••••{number[-3:]}" if len(number) >= 7 else number


def new_transfer_ref() -> str:
    return "TF" + time.strftime("%y%m%d%H%M%S") + secrets.token_hex(3).upper()


def hash_otp(salt: str, otp: str) -> str:
    return hashlib.sha256(f"{salt}:{otp}".encode()).hexdigest()


def db_transfer(ref: str, sender_id: int | str, receiver_number: str, amount: int) -> dict:
    """Chuyển khoản nguyên tử trong MỘT transaction (BEGIN IMMEDIATE).
    Kiểm tra lại số dư ngay trong transaction, trừ + cộng + ghi 2 dòng lịch sử, hoặc rollback toàn bộ."""
    sid = str(sender_id)
    now = int(time.time())
    with closing(_db_connect()) as conn:
        conn.execute("BEGIN IMMEDIATE")

        def fail(reason: str, **extra) -> dict:
            conn.rollback()
            return {"ok": False, "reason": reason, **extra}

        try:
            sender = conn.execute("SELECT * FROM bank_accounts WHERE user_id = ?", (sid,)).fetchone()
            receiver = conn.execute("SELECT * FROM bank_accounts WHERE account_number = ?", (str(receiver_number),)).fetchone()
            if not sender:
                return fail("no_sender")
            if not receiver:
                return fail("no_receiver")
            if receiver["user_id"] == sender["user_id"]:
                return fail("self")
            if int(sender["balance"]) < amount:
                return fail("insufficient", balance=int(sender["balance"]))
            if int(receiver["balance"]) + amount > SAVINGS_BALANCE_CAP:
                return fail("receiver_cap")
            try:
                conn.execute(
                    "INSERT INTO bank_transfers(ref, sender_id, receiver_id, amount, created_at) VALUES(?,?,?,?,?)",
                    (ref, sid, receiver["user_id"], amount, now),
                )
            except sqlite3.IntegrityError:
                return fail("duplicate")
            cur = conn.execute(
                "UPDATE bank_accounts SET balance = balance - ? WHERE user_id = ? AND balance >= ?", (amount, sid, amount)
            )
            if cur.rowcount != 1:
                return fail("insufficient", balance=int(sender["balance"]))
            cur = conn.execute(
                "UPDATE bank_accounts SET balance = balance + ? WHERE user_id = ?", (amount, receiver["user_id"])
            )
            if cur.rowcount != 1:
                raise RuntimeError("Không cộng được tiền cho người nhận")
            sender_new = int(sender["balance"]) - amount
            receiver_new = int(receiver["balance"]) + amount
            conn.execute(
                "INSERT INTO bank_transactions(user_id, action, amount, balance_after, created_at, note) VALUES(?,?,?,?,?,?)",
                (sid, "TRANSFER_OUT", amount, sender_new, now,
                 f"Mã GD {ref} · tới TK {mask_account(receiver['account_number'])}"),
            )
            conn.execute(
                "INSERT INTO bank_transactions(user_id, action, amount, balance_after, created_at, note) VALUES(?,?,?,?,?,?)",
                (receiver["user_id"], "TRANSFER_IN", amount, receiver_new, now,
                 f"Mã GD {ref} · từ TK {mask_account(sender['account_number'])}"),
            )
            conn.commit()
            return {"ok": True, "sender_balance": sender_new, "receiver_balance": receiver_new,
                    "receiver_id": int(receiver["user_id"]), "sender_number": sender["account_number"]}
        except Exception:
            conn.rollback()
            raise


def migrate_legacy_bank_data(state: dict) -> None:
    """Chuyển khoản vay/danh sách nợ xấu cũ từ JSON sang SQLite, không ghi đè dữ liệu DB."""
    loans = state.get("loans", {})
    blacklist = state.get("blacklist", {})
    if not loans and not blacklist:
        return
    with _db_connect() as conn:
        for uid, loan in loans.items():
            conn.execute(
                "INSERT OR IGNORE INTO bank_loans(user_id, principal, owed, taken, due, channel_id) VALUES(?,?,?,?,?,?)",
                (str(uid), int(loan.get("principal", loan.get("owed", 0))), int(loan.get("owed", 0)),
                 int(loan.get("taken", int(time.time()))), int(loan.get("due", int(time.time()))), loan.get("channel_id")),
            )
        for uid, until in blacklist.items():
            conn.execute("INSERT OR IGNORE INTO bank_blacklist(user_id, until_ts) VALUES(?,?)", (str(uid), int(until)))
    state["loans"] = {}
    state["blacklist"] = {}
    save_state(state)


def bank_result_view(title: str, lines: list[str], color: discord.Colour | None = None) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView(timeout=180)
    children = [discord.ui.TextDisplay(content=f"# 🏦 {title}")]
    if lines:
        children.append(discord.ui.Separator())
        children.append(discord.ui.TextDisplay(content="\n".join(lines)))
    children.append(discord.ui.TextDisplay(content="-# Ngân hàng ZenCash • Dữ liệu tài khoản lưu trong `bank.db`."))
    view.add_item(discord.ui.Container(*children, accent_colour=color or discord.Colour.blurple()))
    return view


class BankHomeView(discord.ui.LayoutView):
    """Bảng tài khoản Components V2; chỉ chủ tài khoản được bấm nút."""
    def __init__(self, cog: "BankCog", owner_id: int, notice: str | None = None):
        super().__init__(timeout=300)
        self.cog = cog
        self.owner_id = owner_id
        self.notice = notice
        account = db_get_account(owner_id)
        loan = db_get_loan(owner_id)
        lines = []
        if notice:
            lines.extend([f"✅ {notice}", ""])
        if account:
            lines.extend([
                f"**Chủ tài khoản:** <@{owner_id}>",
                f"**Số tài khoản:** `{account['account_number']}`",
                f"**Số dư ngân hàng:** {MONEY} **{account['balance']:,} ZenCash**",
                f"**Ngày mở:** <t:{account['created_at']}:F>",
                "**Trạng thái:** 🟢 Đang hoạt động",
            ])
            if loan:
                lines.extend([
                    "",
                    "## 📄 Khoản vay hiện tại",
                    f"**Tiền vay gốc:** {int(loan['principal']):,} ZenCash",
                    f"**Còn phải trả:** {int(loan['owed']):,} ZenCash",
                    f"**Hạn trả:** <t:{int(loan['due'])}:F> (<t:{int(loan['due'])}:R>)",
                ])
            else:
                until = db_get_blacklist_until(owner_id)
                if until > int(time.time()):
                    lines.extend(["", f"**Trạng thái vay:** 🚫 Nợ xấu, được vay lại <t:{until}:R>"])
                else:
                    lines.extend(["", "**Khoản vay:** Không có khoản vay đang hoạt động"])
            lines.extend([
                "",
                "## 🧾 Chức năng",
                "`bank nap <số tiền>` — Nạp từ ví vào tài khoản",
                "`bank rut <số tiền>` — Rút về ví ZenCash",
                "`bank vay <số tiền>` — Đăng ký khoản vay",
                "`bank tra [số tiền]` — Trả nợ ngân hàng",
                "`bank chuyen <số tài khoản> <số tiền>` — Chuyển khoản (xác minh OTP qua DM)",
                "`bank lichsu` — Xem lịch sử giao dịch",
            ])
            color = discord.Colour.green()
        else:
            lines.extend([
                "Chào mừng đến với **Ngân hàng ZenCash**!",
                "Bạn chưa có tài khoản ngân hàng.",
                "Bấm nút **Tạo tài khoản ngân hàng** bên dưới để mở tài khoản miễn phí.",
                "",
                "**Sau khi mở tài khoản, bạn có thể:**",
                "• Nhận số tài khoản riêng gồm 11 chữ số.",
                "• Nạp/rút ZenCash giữa ví và ngân hàng.",
                "• Sử dụng các chức năng vay và trả nợ.",
                "• Xem số dư và lịch sử giao dịch.",
                "",
                "Dữ liệu tài khoản được lưu riêng trong `bank.db`; dữ liệu sổ tiết kiệm/lãi vẫn nằm trong `bank_data.json`.",
            ])
            color = discord.Colour.blurple()

        children = [discord.ui.TextDisplay(content="# 🏦 NGÂN HÀNG ZENCASH"), discord.ui.Separator(),
                    discord.ui.TextDisplay(content="\n".join(lines)), discord.ui.Separator()]
        create_btn = discord.ui.Button(
            label="Tạo tài khoản ngân hàng" if not account else "Tài khoản đã được tạo",
            style=discord.ButtonStyle.success if not account else discord.ButtonStyle.secondary,
            emoji="🏦", disabled=bool(account),
        )
        refresh_btn = discord.ui.Button(label="Làm mới", style=discord.ButtonStyle.primary, emoji="🔄")
        async def create_callback(interaction: discord.Interaction):
            if interaction.user.id != self.owner_id:
                return await interaction.response.send_message("Đây không phải bảng tài khoản của bạn. Hãy dùng lệnh `bank`.", ephemeral=True)
            try:
                created = db_create_account(self.owner_id)
                msg = f"Đã mở tài khoản `{created['account_number']}` thành công!" if created else "Không thể tạo tài khoản."
                await interaction.response.edit_message(view=BankHomeView(self.cog, self.owner_id, msg))
            except Exception:
                traceback.print_exc()
                await interaction.response.send_message("Không tạo được tài khoản do lỗi cơ sở dữ liệu. Hãy thử lại sau.", ephemeral=True)
        async def refresh_callback(interaction: discord.Interaction):
            if interaction.user.id != self.owner_id:
                return await interaction.response.send_message("Đây không phải bảng tài khoản của bạn. Hãy dùng lệnh `bank`.", ephemeral=True)
            await interaction.response.edit_message(view=BankHomeView(self.cog, self.owner_id, "Thông tin tài khoản đã được cập nhật."))
        create_btn.callback = create_callback
        refresh_btn.callback = refresh_callback
        children.append(discord.ui.ActionRow(create_btn, refresh_btn))
        children.append(discord.ui.TextDisplay(content="-# ZenCash Banking • Bảo mật thông tin: chỉ chủ tài khoản được sử dụng nút trên bảng này."))
        self.add_item(discord.ui.Container(*children, accent_colour=color))


async def send_bank_view(ctx: commands.Context, view: discord.ui.LayoutView) -> None:
    """Slash command trả riêng tư; prefix command gửi bảng bình thường."""
    if getattr(ctx, "interaction", None) is not None:
        await ctx.send(view=view, ephemeral=True)
    else:
        await ctx.send(view=view)


def otp_dm_view(otp: str, ref: str, receiver_number: str, amount: int, expires_at: int) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(content="# 🔐 MÃ OTP CHUYỂN KHOẢN"),
        discord.ui.Separator(),
        discord.ui.TextDisplay(content=(
            f"## `{otp}`\n"
            f"**Mã giao dịch:** `{ref}`\n"
            f"**Tài khoản nhận:** `{receiver_number}`\n"
            f"**Số tiền:** {MONEY} **{amount:,} ZenCash**\n"
            f"**Hết hạn:** <t:{expires_at}:R> (hiệu lực {TRANSFER_OTP_TTL // 60} phút, tối đa {TRANSFER_OTP_MAX_FAILS} lần nhập sai)"
        )),
        discord.ui.Separator(),
        discord.ui.TextDisplay(content="⚠️ **Không chia sẻ mã OTP cho bất kỳ ai**, kể cả người tự xưng là admin hay nhân viên ngân hàng. "
                                       "Nếu bạn không thực hiện giao dịch này, hãy bỏ qua tin nhắn."),
        accent_colour=discord.Colour.orange(),
    ))
    return view


class TransferOtpModal(discord.ui.Modal):
    code = discord.ui.TextInput(label="Mã OTP (6 chữ số)", placeholder="123456", min_length=6, max_length=6)

    def __init__(self, tview: "TransferView"):
        super().__init__(title="Xác minh OTP chuyển khoản", timeout=300)
        self.tview = tview

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.tview.verify(interaction, str(self.code.value).strip())

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        traceback.print_exception(type(error), error, error.__traceback__)
        try:
            if interaction.response.is_done():
                await interaction.followup.send("Có lỗi khi xử lý OTP. Hãy kiểm tra lại giao dịch bằng `bank lichsu`.", ephemeral=True)
            else:
                await interaction.response.send_message("Có lỗi khi xử lý OTP. Hãy kiểm tra lại giao dịch bằng `bank lichsu`.", ephemeral=True)
        except discord.HTTPException:
            pass


class TransferView(discord.ui.LayoutView):
    """Giao diện xác minh OTP. Mỗi view = 1 giao dịch chờ; chỉ người tạo mới dùng được."""
    FAIL_TEXT = {
        "insufficient": "Số dư ngân hàng không đủ tại thời điểm xử lý.",
        "no_receiver": "Tài khoản nhận không còn tồn tại.",
        "no_sender": "Không tìm thấy tài khoản của bạn.",
        "self": "Không thể chuyển cho chính mình.",
        "receiver_cap": "Tài khoản nhận đã đạt giới hạn số dư.",
        "duplicate": "Giao dịch này đã được xử lý trước đó.",
        "error": "Lỗi cơ sở dữ liệu. Không có khoản tiền nào bị trừ.",
    }

    def __init__(self, cog: "BankCog", owner_id: int, ref: str, receiver_number: str, amount: int,
                 salt: str, otp_hash: str, expires_at: int, private: bool):
        super().__init__(timeout=None)
        self.cog = cog
        self.owner_id = owner_id
        self.ref = ref
        self.receiver_number = receiver_number
        self.amount = amount
        self.salt = salt
        self.otp_hash = otp_hash
        self.expires_at = expires_at
        self.private = private            # ephemeral (slash) -> hiện đủ thông tin; prefix (công khai) -> che bớt
        self.status = "pending"           # pending | processing | done | cancelled | expired | failed
        self.reason = ""
        self.attempts = 0
        self.sender_balance: int | None = None
        self.lock = asyncio.Lock()
        self.message: discord.Message | None = None
        self._expire_task: asyncio.Task | None = None
        self._render()

    # ---------- giao diện ----------
    def _render(self) -> None:
        self.clear_items()
        shown = self.receiver_number if self.private else mask_account(self.receiver_number)
        status_text = {
            "pending": "🟡 **Đang chờ xác minh**",
            "processing": "⏳ **Đang xử lý giao dịch...**",
            "done": "✅ **Chuyển khoản thành công**",
            "cancelled": "❌ **Đã hủy giao dịch**",
            "expired": "⌛ **OTP đã hết hạn — giao dịch bị hủy**",
            "failed": "⚠️ **Giao dịch thất bại**",
        }[self.status]
        lines = [
            f"**Trạng thái:** {status_text}",
            f"**Mã giao dịch:** `{self.ref}`",
            f"**Tài khoản nhận:** `{shown}`",
            f"**Số tiền:** {MONEY} **{self.amount:,} ZenCash**",
        ]
        if self.status == "pending":
            lines.append(f"**OTP hết hạn:** <t:{self.expires_at}:R>")
            lines.append(f"**Lần nhập sai:** {self.attempts}/{TRANSFER_OTP_MAX_FAILS}")
            lines.append("\nMã OTP đã được gửi vào **tin nhắn riêng (DM)** của bạn.")
        if self.reason:
            lines.append(f"**Lý do:** {self.reason}")
        if self.status == "done":
            if self.private and self.sender_balance is not None:
                lines.append(f"**Số dư ngân hàng còn lại:** {self.sender_balance:,} ZenCash")
            elif not self.private:
                lines.append("Biên lai chi tiết đã được gửi vào DM của bạn.")
        if self.status == "done":
            color = discord.Colour.green()
        elif self.status == "pending" or self.status == "processing":
            color = discord.Colour.gold()
        else:
            color = discord.Colour.red()

        otp_btn = discord.ui.Button(label="Nhập OTP để xác nhận", style=discord.ButtonStyle.success, emoji="🔐",
                                    disabled=self.status != "pending")
        cancel_btn = discord.ui.Button(label="Hủy giao dịch", style=discord.ButtonStyle.danger, emoji="✖️",
                                       disabled=self.status != "pending")
        otp_btn.callback = self._on_otp_button
        cancel_btn.callback = self._on_cancel_button

        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay(content="# 🏦 XÁC MINH CHUYỂN KHOẢN"),
            discord.ui.Separator(),
            discord.ui.TextDisplay(content="\n".join(lines)),
            discord.ui.Separator(),
            discord.ui.ActionRow(otp_btn, cancel_btn),
            discord.ui.TextDisplay(content="-# Ngân hàng ZenCash • Chỉ người tạo giao dịch được dùng các nút này. Không chia sẻ OTP."),
            accent_colour=color,
        ))

    # ---------- trạng thái ----------
    def _set_final(self, status: str, reason: str = "") -> None:
        """Gọi khi đang giữ self.lock."""
        self.status = status
        self.reason = reason
        self.otp_hash = ""                       # OTP không dùng lại được
        if self._expire_task and self._expire_task is not asyncio.current_task():
            self._expire_task.cancel()
        if self.cog.transfers.get(self.owner_id) is self:
            del self.cog.transfers[self.owner_id]
        self._render()
        self.stop()

    def start_expiry(self) -> None:
        self._expire_task = asyncio.create_task(self._expire_after())

    async def _expire_after(self) -> None:
        try:
            await asyncio.sleep(max(0, self.expires_at - time.time()))
        except asyncio.CancelledError:
            return
        async with self.lock:
            if self.status != "pending":
                return
            self._set_final("expired")
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Đây không phải giao dịch của bạn.", ephemeral=True)
            return False
        return True

    # ---------- nút ----------
    async def _on_otp_button(self, interaction: discord.Interaction) -> None:
        if self.status != "pending":
            return await interaction.response.send_message("Giao dịch này không còn chờ xác minh.", ephemeral=True)
        if time.time() >= self.expires_at:
            async with self.lock:
                if self.status == "pending":
                    self._set_final("expired")
            return await interaction.response.edit_message(view=self)
        await interaction.response.send_modal(TransferOtpModal(self))

    async def _on_cancel_button(self, interaction: discord.Interaction) -> None:
        async with self.lock:
            if self.status != "pending":
                return await interaction.response.send_message("Giao dịch đã được xử lý hoặc đã đóng.", ephemeral=True)
            self._set_final("cancelled", "Bạn đã hủy giao dịch. Không có khoản tiền nào bị trừ.")
            await interaction.response.edit_message(view=self)

    # ---------- xác minh OTP + chuyển tiền ----------
    async def verify(self, interaction: discord.Interaction, code: str) -> None:
        result = None
        async with self.lock:
            if self.status != "pending":
                return await interaction.response.send_message("Giao dịch này đã được xử lý hoặc đã đóng.", ephemeral=True)
            if time.time() >= self.expires_at:
                self._set_final("expired")
                return await interaction.response.edit_message(view=self)

            valid = code.isdigit() and len(code) == 6 and hmac.compare_digest(hash_otp(self.salt, code), self.otp_hash)
            if not valid:
                self.attempts += 1
                left = TRANSFER_OTP_MAX_FAILS - self.attempts
                if left <= 0:
                    self._set_final("cancelled", f"Nhập sai OTP quá {TRANSFER_OTP_MAX_FAILS} lần. Không có khoản tiền nào bị trừ.")
                    return await interaction.response.edit_message(view=self)
                self._render()
                await interaction.response.send_message(f"❌ OTP không đúng. Bạn còn **{left}** lần thử.", ephemeral=True)
                try:
                    if self.message:
                        await self.message.edit(view=self)
                except discord.HTTPException:
                    pass
                return

            # OTP đúng: khóa trạng thái NGAY (trong lock) để mọi lần bấm/nhập tiếp theo bị từ chối.
            self.status = "processing"
            self.otp_hash = ""
            self._render()
            await interaction.response.edit_message(view=self)
            try:
                result = await asyncio.to_thread(db_transfer, self.ref, self.owner_id, self.receiver_number, self.amount)
            except Exception:
                traceback.print_exc()
                result = {"ok": False, "reason": "error"}
            if result["ok"]:
                self.sender_balance = result["sender_balance"]
                self._set_final("done")
            else:
                self._set_final("failed", self.FAIL_TEXT.get(result["reason"], "Không thể hoàn tất giao dịch."))
            try:
                await interaction.edit_original_response(view=self)
            except discord.HTTPException:
                pass

        if result and result["ok"]:
            await self._notify(result)   # lỗi DM không ảnh hưởng giao dịch đã hoàn tất

    async def _notify(self, result: dict) -> None:
        bot = self.cog.bot
        # Biên lai cho người gửi (khi lệnh gọi công khai, số dư chỉ gửi qua DM)
        if not self.private:
            try:
                user = bot.get_user(self.owner_id) or await bot.fetch_user(self.owner_id)
                await user.send(view=bank_result_view("BIÊN LAI CHUYỂN KHOẢN", [
                    "✅ **Chuyển khoản thành công**",
                    f"**Mã giao dịch:** `{self.ref}`",
                    f"**Tài khoản nhận:** `{self.receiver_number}`",
                    f"**Số tiền đã chuyển:** {self.amount:,} ZenCash",
                    f"**Số dư ngân hàng còn lại:** {result['sender_balance']:,} ZenCash",
                ], discord.Colour.green()))
            except Exception:
                pass
        # Thông báo cho người nhận (thất bại cũng không làm lặp/đảo giao dịch)
        try:
            rid = result["receiver_id"]
            user = bot.get_user(rid) or await bot.fetch_user(rid)
            await user.send(view=bank_result_view("BẠN VỪA NHẬN TIỀN", [
                f"**Số tiền nhận:** +{self.amount:,} ZenCash",
                f"**Mã giao dịch:** `{self.ref}`",
                f"**Từ tài khoản:** `{mask_account(result['sender_number'])}`",
                f"**Số dư ngân hàng mới:** {result['receiver_balance']:,} ZenCash",
            ], discord.Colour.green()))
        except Exception:
            pass


# ================= COG =================
class BankCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.lock = asyncio.Lock()
        self.transfers: dict[int, TransferView] = {}     # giao dịch chuyển khoản đang chờ OTP (mỗi người tối đa 1)
        self._transfer_creating: set[int] = set()        # người đang trong bước tạo OTP (chống spam lệnh)
        self._transfer_cd: dict[int, float] = {}
        self.state = load_state()
        init_bank_db()
        migrate_legacy_bank_data(self.state)
        now = int(time.time())
        # chưa có lịch, hoặc lịch cũ còn xa hơn một kỳ -> kéo về 5 tiếng tới
        if self.state["next_payout"] is None or self.state["next_payout"] > now + SAVINGS_PERIOD:
            self.state["next_payout"] = now + SAVINGS_PERIOD
            self._save()

    async def cog_load(self) -> None:
        self.bank_loop.start()

    async def cog_unload(self) -> None:
        self.bank_loop.cancel()
        for tv in list(self.transfers.values()):     # giao dịch chờ OTP chưa trừ tiền -> hủy an toàn
            if tv._expire_task:
                tv._expire_task.cancel()
        self.transfers.clear()

    def _save(self) -> None:
        save_state(self.state)

    # ---------- Vòng lặp nền: trả lãi + siết nợ ----------
    @tasks.loop(seconds=60)
    async def bank_loop(self) -> None:
        try:
            await self._check_payout()
            await self._check_loans()
        except Exception:
            traceback.print_exc()

    @bank_loop.before_loop
    async def _before_loop(self) -> None:
        await self.bot.wait_until_ready()

    async def _check_payout(self) -> None:
        now = int(time.time())
        summaries = []
        async with self.lock:
            while now >= self.state["next_payout"] and len(summaries) < 8:
                summaries.append(apply_daily(self.state))
                self.state["next_payout"] += SAVINGS_PERIOD
            if now >= self.state["next_payout"]:  # bot tắt quá lâu: bỏ qua các kỳ còn thiếu
                self.state["next_payout"] = now + SAVINGS_PERIOD
            if summaries:
                self._save()
            next_payout = self.state["next_payout"]

        # Nếu bot bỏ lỡ nhiều kỳ, cập nhật cùng một tin nhắn; không gửi hàng loạt tin.
        if summaries:
            s = summaries[-1]
            s["next"] = next_payout
            await self._announce_payout(s)

    async def _announce_payout(self, s: dict) -> None:
        """Gửi tin lãi suất lần đầu, các kỳ sau edit đúng tin nhắn đã lưu."""
        if not BANK_ANNOUNCE_CHANNEL_ID:
            print("[BANK] Chưa cấu hình kênh thông báo lãi suất.")
            return

        try:
            channel = (
                self.bot.get_channel(BANK_ANNOUNCE_CHANNEL_ID)
                or await self.bot.fetch_channel(BANK_ANNOUNCE_CHANNEL_ID)
            )
            message_id = self.state.get("announce_message_id")

            if message_id:
                try:
                    message = await channel.fetch_message(int(message_id))
                    await message.edit(view=payout_view(s))
                    print(f"[BANK] Đã edit thông báo lãi suất: {message_id}")
                    return
                except discord.NotFound:
                    print("[BANK] Tin nhắn lãi suất cũ đã bị xóa; tạo tin mới.")
                except discord.Forbidden:
                    print("[BANK] Bot không có quyền đọc lịch sử/gửi tin trong kênh lãi suất.")
                    return

            message = await channel.send(view=payout_view(s))
            self.state["announce_message_id"] = message.id
            self._save()
            print(f"[BANK] Đã tạo tin nhắn lãi suất: {message.id}")

        except Exception:
            print("[BANK] Lỗi gửi/cập nhật thông báo lãi suất:")
            traceback.print_exc()

    async def _check_loans(self) -> None:
        now = int(time.time())
        results = []
        with _db_connect() as conn:
            conn.execute("DELETE FROM bank_blacklist WHERE until_ts <= ?", (now,))
            rows = conn.execute("SELECT * FROM bank_loans WHERE due <= ?", (now,)).fetchall()
            overdue = [dict(r) for r in rows]
        async with self.lock:
            for loan in overdue:
                results.append(await self._foreclose(int(loan["user_id"]), loan))
            if results:
                self._save()
        for r in results:
            lines = [
                f"<@{r['uid']}> không trả nợ đúng hạn nên ngân hàng đã **siết nợ**.",
                f"**Dư nợ:** {r['owed']:,} ZenCash",
                f"**Thu từ ví:** {r['from_wallet']:,} ZenCash",
                f"**Thu từ sổ tiết kiệm:** {r['from_savings']:,} ZenCash",
            ]
            if r["forgiven"] > 0:
                lines.append(f"**Nợ không thể thu:** {r['forgiven']:,} ZenCash đã được xóa.")
            lines.append(f"🚫 Bị ghi nợ xấu trong {LOAN_BAN_SECONDS // 86400} ngày.")
            await self._announce(r["channel_id"], view=bank_result_view("THÔNG BÁO SIẾT NỢ", lines, discord.Colour.red()))
            if not r["channel_id"]:
                try:
                    user = self.bot.get_user(r["uid"]) or await self.bot.fetch_user(r["uid"])
                    await user.send(view=bank_result_view("THÔNG BÁO SIẾT NỢ", lines, discord.Colour.red()))
                except Exception:
                    pass

    async def _foreclose(self, uid: int, loan: dict) -> dict:
        """Siết nợ: thu từ ví trước, sau đó từ sổ tiết kiệm. Gọi khi đang giữ self.lock."""
        owed = int(loan["owed"])
        from_wallet = 0
        for _ in range(2):
            want = min(await Wallet.balance(uid), owed)
            if want <= 0:
                break
            if await Wallet.take(uid, want, "Ngân hàng siết nợ (thu từ ví)"):
                from_wallet = want
                break
        remaining = owed - from_wallet
        from_savings = 0
        acc = self.state["savings"].get(str(uid))
        if remaining > 0 and acc:
            for key in ("pending", "balance"):
                got = min(acc[key], remaining)
                acc[key] -= got
                remaining -= got
                from_savings += got
            if acc["balance"] <= 0 and acc["pending"] <= 0:
                del self.state["savings"][str(uid)]
        until = int(time.time()) + LOAN_BAN_SECONDS
        with _db_connect() as conn:
            conn.execute("DELETE FROM bank_loans WHERE user_id = ?", (str(uid),))
            conn.execute("INSERT INTO bank_blacklist(user_id, until_ts) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET until_ts=excluded.until_ts", (str(uid), until))
        return {"uid": uid, "owed": owed, "from_wallet": from_wallet, "from_savings": from_savings,
                "forgiven": remaining, "channel_id": loan.get("channel_id")}

    async def _announce(self, channel_id: int | None, text: str | None = None, dm_user: int | None = None,
                        view: discord.ui.LayoutView | None = None) -> None:
        if channel_id:
            try:
                channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
                if view is not None:
                    await channel.send(view=view)
                else:
                    await channel.send(text)
                return
            except Exception:
                pass
        if dm_user:
            try:
                user = self.bot.get_user(dm_user) or await self.bot.fetch_user(dm_user)
                await user.send(text)
            except Exception:
                pass

    # ---------- Sổ tiết kiệm ----------
    async def _show_savings(self, ctx: commands.Context) -> None:
        acc = self.state["savings"].get(str(ctx.author.id), {"balance": 0, "pending": 0})
        rates = self.state["rates"][-5:]
        history = " | ".join(f"N{r['day']}: {fmt_rate(r['rate'])}" for r in reversed(rates)) or "chưa có ngày nào"
        await ctx.send(
            f"🏦 **Sổ tiết kiệm của {ctx.author.mention}**\n"
            f"{MONEY} Đang hưởng lãi: **{acc['balance']:,}**\n"
            f"🆕 Mới gửi (tính lãi từ kỳ sau): **{acc['pending']:,}**\n"
            f"💰 Tổng: **{acc['balance'] + acc['pending']:,}**\n\n"
            f"📈 Lãi suất gần đây: {history}\n"
            f"⏰ Kỳ trả lãi tiếp theo: <t:{self.state['next_payout']}:R> (lãi suất random khi đến kỳ)",
            allowed_mentions=NO_PING,
        )

    @commands.hybrid_group(
        name="stk", aliases=["sotietkiem", "savings"], description="Sổ tiết kiệm lãi hàng ngày",
        invoke_without_command=True,
    )
    async def stk(self, ctx: commands.Context) -> None:
        await self._show_savings(ctx)

    @stk.command(name="xem", description="Xem sổ tiết kiệm và lãi suất các ngày")
    async def stk_xem(self, ctx: commands.Context) -> None:
        await self._show_savings(ctx)

    @stk.command(name="gui", aliases=["nap", "deposit"], description="Gửi ZenCash vào sổ tiết kiệm")
    @app_commands.describe(amount="Số tiền gửi (VD: 100000, 50k, 2m, all)")
    async def stk_gui(self, ctx: commands.Context, amount: str) -> None:
        me = ctx.author
        async with self.lock:
            value = parse_amount(amount, all_value=await Wallet.balance(me.id))
            if value is None or value <= 0:
                return await ctx.send(f"**{me.mention}**, Số tiền gửi không hợp lệ!", allowed_mentions=NO_PING)
            if value < SAVINGS_MIN_DEPOSIT:
                return await ctx.send(f"**{me.mention}**, Gửi tối thiểu **{SAVINGS_MIN_DEPOSIT:,}** {MONEY}!", allowed_mentions=NO_PING)
            if not await Wallet.take(me.id, value, "Gửi sổ tiết kiệm"):
                return await ctx.send(f"**{me.mention}**, Bạn không đủ {MONEY} để gửi!", allowed_mentions=NO_PING)
            acc = self.state["savings"].setdefault(str(me.id), {"balance": 0, "pending": 0})
            acc["pending"] += value
            self._save()
        await ctx.send(
            f"🏦 **{me.mention}** đã gửi **{value:,}** {MONEY} vào sổ tiết kiệm.\n"
            f"⏰ Số tiền này bắt đầu tính lãi từ kỳ sau (kỳ tới: <t:{self.state['next_payout']}:R>).",
            allowed_mentions=NO_PING,
        )

    @stk.command(name="rut", aliases=["withdraw"], description="Rút tiền từ sổ tiết kiệm về ví")
    @app_commands.describe(amount="Số tiền rút (VD: 100000, 50k, 2m, all)")
    async def stk_rut(self, ctx: commands.Context, amount: str) -> None:
        me = ctx.author
        async with self.lock:
            acc = self.state["savings"].get(str(me.id))
            total = (acc["balance"] + acc["pending"]) if acc else 0
            if total <= 0:
                return await ctx.send(f"**{me.mention}**, Sổ tiết kiệm của bạn đang trống!", allowed_mentions=NO_PING)
            value = parse_amount(amount, all_value=total)
            if value is None or value <= 0:
                return await ctx.send(f"**{me.mention}**, Số tiền rút không hợp lệ!", allowed_mentions=NO_PING)
            if value > total:
                return await ctx.send(f"**{me.mention}**, Sổ chỉ có **{total:,}** {MONEY}!", allowed_mentions=NO_PING)
            from_pending = min(acc["pending"], value)   # rút phần chưa có lãi trước
            acc["pending"] -= from_pending
            acc["balance"] -= value - from_pending
            if acc["balance"] <= 0 and acc["pending"] <= 0:
                del self.state["savings"][str(me.id)]
            self._save()
            await Wallet.give(me.id, value, "Rút sổ tiết kiệm")
        await ctx.send(f"🏦 **{me.mention}** đã rút **{value:,}** {MONEY} từ sổ tiết kiệm về ví.", allowed_mentions=NO_PING)

    # ---------- Tài khoản + vay ngân hàng (SQLite bank.db) ----------
    @commands.hybrid_group(
        name="bank", aliases=["nganhang", "nh"], description="Tài khoản ngân hàng ZenCash",
        invoke_without_command=True,
    )
    async def bank(self, ctx: commands.Context) -> None:
        await send_bank_view(ctx, BankHomeView(self, ctx.author.id))

    @bank.command(name="tao", description="Mở tài khoản ngân hàng miễn phí")
    async def bank_tao(self, ctx: commands.Context) -> None:
        try:
            account = db_create_account(ctx.author.id)
            view = BankHomeView(self, ctx.author.id, f"Tài khoản ngân hàng đã sẵn sàng: `{account['account_number']}`.")
            await send_bank_view(ctx, view)
        except Exception:
            traceback.print_exc()
            await send_bank_view(ctx, bank_result_view("KHÔNG TẠO ĐƯỢC TÀI KHOẢN", ["Cơ sở dữ liệu gặp lỗi. Hãy thử lại sau."], discord.Colour.red()))

    @bank.command(name="info", aliases=["xem"], description="Xem thông tin tài khoản ngân hàng")
    async def bank_info(self, ctx: commands.Context) -> None:
        await send_bank_view(ctx, BankHomeView(self, ctx.author.id))

    @bank.command(name="nap", description="Nạp ZenCash từ ví vào tài khoản ngân hàng")
    @app_commands.describe(amount="Số tiền nạp (VD: 100000, 50k, 2m, all)")
    async def bank_nap(self, ctx: commands.Context, amount: str) -> None:
        me = ctx.author
        account = db_get_account(me.id)
        if not account:
            return await send_bank_view(ctx, bank_result_view("CHƯA CÓ TÀI KHOẢN", ["Dùng `bank` rồi bấm **Tạo tài khoản ngân hàng**, hoặc chạy `bank tao`."]))
        value = parse_amount(amount, all_value=await Wallet.balance(me.id))
        if value is None or value <= 0:
            return await send_bank_view(ctx, bank_result_view("SỐ TIỀN KHÔNG HỢP LỆ", ["Nhập số tiền lớn hơn 0, ví dụ `bank nap 50k`."], discord.Colour.red()))
        if not await Wallet.take(me.id, value, "Nạp vào tài khoản ngân hàng"):
            return await send_bank_view(ctx, bank_result_view("KHÔNG ĐỦ TIỀN TRONG VÍ", [f"Bạn cần **{value:,} ZenCash** trong ví để nạp."], discord.Colour.red()))
        try:
            new_balance = db_change_balance(me.id, value, "DEPOSIT", "Nạp từ ví ZenCash")
            if new_balance is None:
                await Wallet.give(me.id, value, "Hoàn tiền do nạp ngân hàng thất bại")
                return await send_bank_view(ctx, bank_result_view("NẠP THẤT BẠI", ["Không cập nhật được tài khoản; tiền đã được hoàn về ví."], discord.Colour.red()))
        except Exception:
            await Wallet.give(me.id, value, "Hoàn tiền do nạp ngân hàng thất bại")
            raise
        await send_bank_view(ctx, bank_result_view("NẠP TIỀN THÀNH CÔNG", [
            f"**Số tiền nạp:** +{value:,} ZenCash", f"**Số tài khoản:** `{account['account_number']}`",
            f"**Số dư mới:** {new_balance:,} ZenCash",
        ], discord.Colour.green()))

    @bank.command(name="rut", description="Rút ZenCash từ ngân hàng về ví")
    @app_commands.describe(amount="Số tiền rút (VD: 100000, 50k, 2m, all)")
    async def bank_rut(self, ctx: commands.Context, amount: str) -> None:
        me = ctx.author
        account = db_get_account(me.id)
        if not account:
            return await send_bank_view(ctx, bank_result_view("CHƯA CÓ TÀI KHOẢN", ["Dùng `bank` để mở tài khoản trước."], discord.Colour.red()))
        value = parse_amount(amount, all_value=int(account["balance"]))
        if value is None or value <= 0:
            return await send_bank_view(ctx, bank_result_view("SỐ TIỀN KHÔNG HỢP LỆ", ["Nhập số tiền lớn hơn 0, ví dụ `bank rut 50k`."], discord.Colour.red()))
        new_balance = db_change_balance(me.id, -value, "WITHDRAW", "Rút về ví ZenCash")
        if new_balance is None:
            return await send_bank_view(ctx, bank_result_view("SỐ DƯ KHÔNG ĐỦ", [f"Số dư hiện tại: **{account['balance']:,} ZenCash**."], discord.Colour.red()))
        try:
            await Wallet.give(me.id, value, "Rút từ tài khoản ngân hàng")
        except Exception:
            db_change_balance(me.id, value, "WITHDRAW_ROLLBACK", "Hoàn tác rút tiền thất bại")
            raise
        await send_bank_view(ctx, bank_result_view("RÚT TIỀN THÀNH CÔNG", [
            f"**Số tiền rút:** {value:,} ZenCash", f"**Số dư ngân hàng còn:** {new_balance:,} ZenCash",
            "Tiền đã được chuyển về ví ZenCash.",
        ], discord.Colour.green()))

    @bank.command(name="vay", aliases=["loan"], description="Vay ngân hàng, hạn trả một tuần")
    @app_commands.describe(amount="Số tiền vay (VD: 1m, 500k)")
    async def bank_vay(self, ctx: commands.Context, amount: str) -> None:
        me = ctx.author
        if not db_get_account(me.id):
            return await send_bank_view(ctx, bank_result_view("CHƯA CÓ TÀI KHOẢN", ["Mở tài khoản bằng lệnh `bank` trước khi vay."], discord.Colour.red()))
        value = parse_amount(amount)
        if value is None or value <= 0:
            return await send_bank_view(ctx, bank_result_view("SỐ TIỀN KHÔNG HỢP LỆ", ["Ví dụ: `bank vay 500k`."], discord.Colour.red()))
        if not LOAN_MIN <= value <= LOAN_MAX:
            return await send_bank_view(ctx, bank_result_view("VƯỢT GIỚI HẠN VAY", [f"Mỗi lần vay từ **{LOAN_MIN:,}** đến **{LOAN_MAX:,} ZenCash**."], discord.Colour.red()))
        async with self.lock:
            now = int(time.time())
            until = db_get_blacklist_until(me.id)
            if until > now:
                return await send_bank_view(ctx, bank_result_view("ĐANG BỊ NỢ XẤU", [f"Bạn được đăng ký vay lại <t:{until}:R>."], discord.Colour.red()))
            if db_get_loan(me.id):
                return await send_bank_view(ctx, bank_result_view("ĐANG CÓ KHOẢN VAY", ["Hãy trả khoản vay hiện tại trước. Dùng `bank no` để xem."], discord.Colour.red()))
            fee = value * LOAN_FEE_PERCENT // 100
            loan = {"principal": value, "owed": value + fee, "taken": now, "due": now + LOAN_TERM, "channel_id": ctx.channel.id}
            with _db_connect() as conn:
                conn.execute("INSERT INTO bank_loans(user_id, principal, owed, taken, due, channel_id) VALUES(?,?,?,?,?,?)",
                             (str(me.id), loan["principal"], loan["owed"], loan["taken"], loan["due"], loan["channel_id"]))
            try:
                await Wallet.give(me.id, value, "Vay ngân hàng")
            except Exception:
                with _db_connect() as conn:
                    conn.execute("DELETE FROM bank_loans WHERE user_id = ?", (str(me.id),))
                raise
        await send_bank_view(ctx, bank_result_view("GIẢI NGÂN THÀNH CÔNG", [
            f"**Tiền nhận vào ví:** +{value:,} ZenCash", f"**Phí vay ({LOAN_FEE_PERCENT}%):** {fee:,} ZenCash",
            f"**Tổng phải trả:** {loan['owed']:,} ZenCash", f"**Hạn trả:** <t:{loan['due']}:F> (<t:{loan['due']}:R>)",
            "⚠️ Quá hạn sẽ bị siết nợ và khóa quyền vay trong 30 ngày.",
        ], discord.Colour.gold()))

    @bank.command(name="tra", aliases=["repay"], description="Trả nợ ngân hàng; bỏ trống để trả hết")
    @app_commands.describe(amount="Số tiền trả (bỏ trống hoặc 'all' = trả hết)")
    async def bank_tra(self, ctx: commands.Context, amount: str | None = None) -> None:
        me = ctx.author
        async with self.lock:
            loan = db_get_loan(me.id)
            if not loan:
                return await send_bank_view(ctx, bank_result_view("KHÔNG CÓ KHOẢN NỢ", ["Bạn hiện không có khoản vay nào."]))
            pay = int(loan["owed"]) if amount is None else parse_amount(amount, all_value=int(loan["owed"]))
            if pay is None or pay <= 0:
                return await send_bank_view(ctx, bank_result_view("SỐ TIỀN KHÔNG HỢP LỆ", ["Nhập số tiền trả hợp lệ."], discord.Colour.red()))
            pay = min(pay, int(loan["owed"]))
            if not await Wallet.take(me.id, pay, "Trả nợ ngân hàng"):
                return await send_bank_view(ctx, bank_result_view("VÍ KHÔNG ĐỦ TIỀN", [f"Bạn cần **{pay:,} ZenCash** trong ví. Có thể trả từng phần."], discord.Colour.red()))
            remaining = int(loan["owed"]) - pay
            with _db_connect() as conn:
                if remaining <= 0:
                    conn.execute("DELETE FROM bank_loans WHERE user_id = ?", (str(me.id),))
                else:
                    conn.execute("UPDATE bank_loans SET owed = ? WHERE user_id = ?", (remaining, str(me.id)))
        if remaining <= 0:
            lines = [f"Đã thanh toán **{pay:,} ZenCash** và tất toán khoản vay.", "Bạn hiện không còn nợ ngân hàng."]
            color = discord.Colour.green()
        else:
            lines = [f"**Đã trả:** {pay:,} ZenCash", f"**Còn nợ:** {remaining:,} ZenCash", f"**Hạn trả:** <t:{int(loan['due'])}:F> (<t:{int(loan['due'])}:R>)"]
            color = discord.Colour.gold()
        await send_bank_view(ctx, bank_result_view("TRẢ NỢ THÀNH CÔNG", lines, color))

    @bank.command(name="no", aliases=["debt"], description="Xem khoản vay và hạn trả")
    async def bank_no(self, ctx: commands.Context) -> None:
        me = ctx.author
        loan = db_get_loan(me.id)
        if loan:
            lines = [f"**Tiền vay gốc:** {int(loan['principal']):,} ZenCash", f"**Còn phải trả:** {int(loan['owed']):,} ZenCash",
                     f"**Hạn trả:** <t:{int(loan['due'])}:F> (<t:{int(loan['due'])}:R>)"]
            return await send_bank_view(ctx, bank_result_view("KHOẢN VAY HIỆN TẠI", lines, discord.Colour.gold()))
        until = db_get_blacklist_until(me.id)
        if until > int(time.time()):
            return await send_bank_view(ctx, bank_result_view("TRẠNG THÁI NỢ XẤU", [f"Bạn được đăng ký vay lại <t:{until}:R>."], discord.Colour.red()))
        await send_bank_view(ctx, bank_result_view("KHOẢN VAY", ["Bạn không có khoản nợ nào đang hoạt động."], discord.Colour.green()))

    @bank.command(name="chuyen", aliases=["transfer", "ck"], description="Chuyển khoản tới số tài khoản khác (xác minh OTP qua DM)")
    @app_commands.describe(account_number="Số tài khoản người nhận (11 chữ số)", amount="Số tiền chuyển (VD: 50000, 50k, 1m)")
    async def bank_chuyen(self, ctx: commands.Context, account_number: str, amount: str) -> None:
        me = ctx.author
        private = getattr(ctx, "interaction", None) is not None
        if private:
            await ctx.defer(ephemeral=True)

        async def err(title: str, lines: list[str]) -> None:
            await send_bank_view(ctx, bank_result_view(title, lines, discord.Colour.red()))

        sender = db_get_account(me.id)
        if not sender:
            return await err("CHƯA CÓ TÀI KHOẢN", ["Dùng `bank` để mở tài khoản trước khi chuyển khoản."])

        number = account_number.strip().replace(" ", "")
        if not number.isdigit() or len(number) != ACCOUNT_NUMBER_LEN:
            return await err("SỐ TÀI KHOẢN KHÔNG HỢP LỆ", [f"Số tài khoản gồm **{ACCOUNT_NUMBER_LEN} chữ số**. Ví dụ: `bank chuyen 12345678901 50k`."])

        value = parse_amount(amount, all_value=int(sender["balance"]))
        if value is None or value <= 0:
            return await err("SỐ TIỀN KHÔNG HỢP LỆ", ["Nhập số tiền lớn hơn 0, ví dụ `50000`, `50k`, `1m`."])
        if value < TRANSFER_MIN:
            return await err("SỐ TIỀN QUÁ NHỎ", [f"Chuyển tối thiểu **{TRANSFER_MIN:,} ZenCash**."])
        if TRANSFER_MAX and value > TRANSFER_MAX:
            return await err("VƯỢT HẠN MỨC CHUYỂN KHOẢN", [f"Mỗi giao dịch tối đa **{TRANSFER_MAX:,} ZenCash**."])

        if number == sender["account_number"]:
            return await err("KHÔNG THỂ TỰ CHUYỂN", ["Bạn không thể chuyển khoản cho chính mình."])
        receiver = db_get_account_by_number(number)
        if not receiver or receiver["user_id"] == sender["user_id"]:
            return await err("KHÔNG TÌM THẤY TÀI KHOẢN", ["Số tài khoản nhận không tồn tại. Hãy kiểm tra lại."])

        if int(sender["balance"]) < value:
            return await err("SỐ DƯ KHÔNG ĐỦ", [
                f"Số dư ngân hàng: **{int(sender['balance']):,} ZenCash** (không tính ví ZenCash).",
                "Dùng `bank nap` để nạp thêm từ ví.",
            ])

        # --- chống spam: kiểm tra + đánh dấu liền nhau, không có await xen giữa ---
        uid = me.id
        if uid in self.transfers or uid in self._transfer_creating:
            pending = self.transfers.get(uid)
            hint = f" (mã `{pending.ref}`)" if pending else ""
            return await err("ĐANG CÓ GIAO DỊCH CHỜ", [f"Bạn đang có giao dịch chờ xác minh OTP{hint}. Hãy xác nhận hoặc hủy trước khi tạo giao dịch mới."])
        wait = self._transfer_cd.get(uid, 0) + TRANSFER_CREATE_COOLDOWN - time.time()
        if wait > 0:
            return await err("THAO TÁC QUÁ NHANH", [f"Vui lòng đợi **{int(wait) + 1} giây** rồi thử lại."])
        self._transfer_creating.add(uid)
        self._transfer_cd[uid] = time.time()
        try:
            otp = f"{secrets.randbelow(1_000_000):06d}"
            salt = secrets.token_hex(8)
            ref = new_transfer_ref()
            expires_at = int(time.time()) + TRANSFER_OTP_TTL
            try:
                await me.send(view=otp_dm_view(otp, ref, number, value, expires_at))
            except (discord.Forbidden, discord.HTTPException):
                return await err("KHÔNG GỬI ĐƯỢC OTP", [
                    "Bot không thể nhắn tin riêng (DM) cho bạn.",
                    "Hãy bật **Cho phép tin nhắn trực tiếp từ thành viên máy chủ** trong Cài đặt quyền riêng tư rồi thử lại.",
                    "Giao dịch chưa được tạo và không có khoản tiền nào bị trừ.",
                ])
            view = TransferView(self, uid, ref, number, value, salt, hash_otp(salt, otp), expires_at, private)
            del otp
            self.transfers[uid] = view
            try:
                message = await (ctx.send(view=view, ephemeral=True) if private else ctx.send(view=view))
            except Exception:
                self.transfers.pop(uid, None)
                raise
            view.message = message
            view.start_expiry()
        finally:
            self._transfer_creating.discard(uid)

    @bank.command(name="lichsu", aliases=["history"], description="Xem 8 giao dịch ngân hàng gần nhất")
    async def bank_lichsu(self, ctx: commands.Context) -> None:
        me = ctx.author
        account = db_get_account(me.id)
        if not account:
            return await send_bank_view(ctx, bank_result_view("CHƯA CÓ TÀI KHOẢN", ["Dùng `bank` để mở tài khoản trước."], discord.Colour.red()))
        rows = db_transactions(me.id, 8)
        if not rows:
            lines = ["Chưa có giao dịch nào."]
        else:
            labels = {"OPEN": "Mở tài khoản", "DEPOSIT": "Nạp tiền", "WITHDRAW": "Rút tiền", "WITHDRAW_ROLLBACK": "Hoàn tác rút tiền",
                      "TRANSFER_OUT": "Chuyển khoản đi", "TRANSFER_IN": "Nhận chuyển khoản"}
            lines = []
            for tx in rows:
                stamp = f"<t:{tx['created_at']}:R>"
                label = labels.get(tx["action"], tx["action"])
                if tx["action"] == "TRANSFER_OUT":
                    amount_text = f"-{int(tx['amount']):,} ZenCash"
                elif tx["action"] == "TRANSFER_IN":
                    amount_text = f"+{int(tx['amount']):,} ZenCash"
                elif tx["action"] == "OPEN":
                    amount_text = f"{int(tx['amount']):,} ZenCash"
                else:
                    amount_text = f"{int(tx['amount']):+,} ZenCash"
                line = f"**{label}** · {amount_text} · Số dư: {int(tx['balance_after']):,} · {stamp}"
                if tx["action"] in ("TRANSFER_OUT", "TRANSFER_IN") and tx.get("note"):
                    line += f"\n-# {tx['note']}"
                lines.append(line)
        await send_bank_view(ctx, bank_result_view("LỊCH SỬ GIAO DỊCH", lines))

    # ---------- Admin ----------
    @commands.command(name="bankpayout", hidden=True)
    @commands.is_owner()
    async def bankpayout(self, ctx: commands.Context, rate: float | None = None) -> None:
        """Owner: trả lãi ngay lập tức (để test). Có thể chỉ định lãi suất, VD: bankpayout 4.3"""
        async with self.lock:
            s = apply_daily(self.state, rate)
            s["next"] = self.state["next_payout"]
            self._save()
        await self._announce_payout(s)
        await send_bank_view(ctx, bank_result_view("ĐÃ CẬP NHẬT THÔNG BÁO LÃI", [
            "Tin nhắn thông báo lãi suất cố định đã được cập nhật.",
            f"**Lãi suất kỳ test:** {fmt_rate(s['rate'])}",
            f"**Tổng lãi đã cộng:** {s['paid']:,} ZenCash",
        ], discord.Colour.green()))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(BankCog(bot))
