# Trading — Virtual Stock Market (discord.py 2.6+, Components V2, Pillow)

Dùng chung `bank.db` với `bank.py`: nạp/rút chạy trong MỘT transaction SQLite (trừ `bank_accounts`, cộng `trading_wallets`,
ghi `bank_transactions` với action `TRADING_DEPOSIT` / `TRADING_WITHDRAW`). Không sửa code của `bank.py`.

## Cài đặt
    pip install -r Trading/requirements.txt
    # trong setup_hook / on_ready của bot (cùng cách load bank.py):
    await bot.load_extension("Trading")
Đặt `BANK_DB` trỏ đúng file bank.db thật (mặc định `/home/container/bank.db`). Lưu ý: dùng discord.py, KHÔNG phải Pycord.

## Lệnh và giao diện (kiểu cũ)
- `trading` (alias `stock`, `ck`, `market`, `chungkhoan`): mở bảng + tin nhắn biểu đồ nến riêng. Bảng tự làm mới mỗi 60 giây.
- Hàng nút: **Thị trường | Tài sản | Lịch sử | Cập nhật**; ô chọn mã; hàng nút **Nạp tiền | Rút tiền | Mua | Bán**.
- Mua/Bán → nhập số lượng → màn xác nhận (giá hòa vốn khi mua, lãi/lỗ dự kiến khi bán) → **Xác nhận**.
- `marketchart FPT 1M` (khung 1D 1W 1M 3M 1Y), `tradinghelp`.
- Admin (Administrator / chủ bot / id trong `TRADING_ADMIN_IDS`): `tradeadmin grant|fee|source|status|audit`, đều ghi `admin_audit_logs` kèm lý do.

## Cấu hình (biến môi trường)
TRADING_ZEN_TO_VND=10 • TRADING_FEE_STOCK=0.10 • TRADING_FEE_CRYPTO=0.10 • TRADING_DATA_SOURCE=yahoo|http|simulated
TRADING_API_URL (có `{symbol}`) • TRADING_API_TOKEN • TRADING_ADMIN_IDS=1,2,3
Danh mục mã, lô giao dịch: sửa trong `config.py`.

## Dữ liệu giá
- `yahoo` (mặc định): endpoint công khai, có thể trễ/thiếu mã ngoài giờ, không có SLA. Cổ phiếu VN `XXX.VN`, crypto `XXX-USD` × USD/VND.
- Mất kết nối: giữ giá thật gần nhất và đánh dấu `stale`; quá 180s hoặc chưa từng có giá thì KHÓA đặt lệnh (không tự dùng giá giả).
- `simulated`: chỉ để thử, luôn gắn nhãn MÔ PHỎNG.

## Phí và lãi/lỗ
Phí mỗi chiều 0.10% ⇒ cần giá tăng > ~0.2% để có lãi. Bước **Mua** hiện giá hòa vốn; bước **Bán** hiện lãi/lỗ dự kiến (đã trừ phí) trước khi xác nhận.
Giá vốn gồm phí mua. Tiền = số nguyên ZenCash; crypto lưu theo đơn vị 1e-8; không dùng float.

## Chưa có
Lệnh giới hạn / hủy lệnh (hiện chỉ lệnh thị trường khớp ngay), biểu đồ tổng tài sản theo thời gian, bảng `market_prices` lưu giá lịch sử.

## Nâng cấp từ bản Trading cũ
Nếu `bank.db` đã có `trading_wallets(balance_zc)` / `trading_holdings` của bản cũ, `init_db()` tự đổi tên thành `trading_wallets_legacy` (không xóa) và chép số dư + danh mục sang bảng mới, chỉ một lần. Hãy `unload` Cog cũ trước khi load bản này. Lịch sử cũ (`trading_history`) được giữ nguyên nhưng không hiển thị ở bản mới.
