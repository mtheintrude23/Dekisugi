# Cập nhật: Components V2 + Ticket mua hàng + QR thanh toán (PayOS / SePay)

## Những gì đã thay đổi

1. **Thay embed cũ bằng Components V2** — khi khách chọn mặt hàng trong bảng giá
   (`cogs/store/ui.py` → `DynamicPriceListSelect`), bot không còn gửi `discord.Embed`
   nữa mà gửi một giao diện **Components V2** (`ProductPurchaseView`, kế thừa
   `utils.LayoutView` mới thêm trong `utils/ui.py`) gồm: tên/mô tả/ảnh mặt hàng,
   danh sách giá, một Select để chọn gói, và nút **"Tạo ticket mua hàng"**.

2. **Hệ thống Ticket mới** (`cogs/ticket/`) — khi khách bấm "Tạo ticket mua hàng",
   bot tạo một channel riêng tư (`ticket-<id>`) trong category cấu hình sẵn, chỉ
   khách hàng + role nhân viên (nếu có) nhìn thấy được. Trong ticket có panel
   Components V2 (`TicketPanelView`) hiển thị thông tin đơn hàng, mã QR thanh toán,
   và 3 nút: **Tôi đã thanh toán**, **Xác nhận thanh toán** (chỉ admin/staff),
   **Đóng ticket**.

3. **Cổng thanh toán tự động chọn PayOS hoặc SePay** (`cogs/store/payment.py`) —
   bot kiểm tra biến môi trường trong `.env`:
   - Nếu điền đủ `PAYOS_CLIENT_ID`, `PAYOS_API_KEY`, `PAYOS_CHECKSUM_KEY` → dùng **PayOS**
     (gọi API tạo `payment-request`, tự vẽ QR từ `qrCode` trả về).
   - Nếu không, nhưng điền đủ `SEPAY_ACCOUNT_NUMBER`, `SEPAY_BANK_CODE` → dùng **SePay**
     (dùng endpoint ảnh QR công khai `https://qr.sepay.vn/img`). Nếu điền thêm
     `SEPAY_API_TOKEN` thì khi bấm "Xác nhận thanh toán", bot **có thể** tra cứu API
     giao dịch để đối chiếu (hiện đang dùng để hỗ trợ thêm, việc xác nhận cuối cùng
     vẫn do staff bấm nút).
   - Nếu chưa điền gì cả, ticket vẫn được tạo bình thường nhưng sẽ báo
     "CHƯA CẤU HÌNH" thay vì hiện QR.

- **[SỬA] Bảng giá tự cập nhật khi sửa mặt hàng**: `/goods add`, `/goods remove` và
  nút **"Hoàn thành"** trong `/goods edit` giờ tự động `message.edit` lại **tất cả**
  bảng giá đã gửi bằng `/banggia send` (bot nhớ vị trí từng bảng trong `orders.db`,
  bảng nào không còn tồn tại — bị xoá tay — sẽ tự được bỏ theo dõi).

## Cần cấu hình trong file `.env`

```env
# Category chứa các channel ticket (bắt buộc để nút "Tạo ticket" hoạt động)
TICKET_CATEGORY_ID=123456789012345678

# Role staff được tự động thêm vào ticket + được bấm "Xác nhận thanh toán" (khuyến nghị)
TICKET_STAFF_ROLE_ID=123456789012345678

# ---- Chọn 1 trong 2 cổng bên dưới ----

# PayOS (ưu tiên nếu điền đủ 3 biến)
PAYOS_CLIENT_ID=
PAYOS_API_KEY=
PAYOS_CHECKSUM_KEY=

# SePay (dùng nếu không cấu hình PayOS)
SEPAY_API_TOKEN=
SEPAY_ACCOUNT_NUMBER=
SEPAY_ACCOUNT_NAME=
SEPAY_BANK_CODE=

# (Tuỳ chọn) Số giây giữa mỗi lần tự động gọi API kiểm tra thanh toán, mặc định 15
PAYMENT_AUTO_CHECK_INTERVAL=15

# (Tuỳ chọn) Nếu điền đủ cả PayOS và SePay, ép dùng 1 cổng: payos hoặc sepay (mặc định ưu tiên PayOS)
PAYMENT_PROVIDER=
```

> Lưu ý: admin luôn có quyền bấm "Xác nhận thanh toán" (không cần role staff).

## Cài thêm thư viện

`requirements.txt` đã được thêm:
```
discord.py>=2.6.0   # cần bản có Components V2 (LayoutView, Container, ...)
qrcode[pil]          # để vẽ ảnh QR cho PayOS
```

Chạy lại: `pip install -r requirements.txt`

## Giới hạn / điều cần lưu ý

- **Chưa test được với discord.py thật** (môi trường chỉnh sửa code không có mạng
  để cài `discord.py`), nên hãy chạy thử kỹ trước khi đưa vào production. Các API
  Components V2 (`ui.Container`, `ui.Section`, `ui.Thumbnail`, `ui.Separator`,
  `ui.MediaGallery`, `ui.LayoutView`...) được viết dựa trên tài liệu chính thức của
  discord.py PR #10166 + docs Pycord v2.7 mà bạn gửi, nhưng nếu bản discord.py bạn
  cài có chữ ký tham số hơi khác (vd. `Separator` không nhận tham số nào so với
  `divider=...`), bạn có thể cần chỉnh nhẹ trong `utils/ui.py`, `cogs/store/ui.py`,
  `cogs/ticket/ui.py`.
- Nút trong ticket panel **không phải Dynamic Item** (không có `custom_id` cố định
  qua `template=...` như `DynamicQuitButton`), nên nếu bot **restart** trong lúc
  ticket đang mở, các nút cũ sẽ ngừng phản hồi (khách cần tạo ticket mới, hoặc bạn
  tự thêm `DynamicItem` nếu cần bền qua restart).
- PayOS: `orderCode` được tạo từ timestamp nên gần như không trùng, nhưng bạn nên
  tự kiểm tra logic này nếu có traffic rất cao.
- **[CẬP NHẬT] Tự động xác nhận thanh toán qua API PayOS/SePay đã được bật:**
  - Nút **"Tôi đã thanh toán"**: khi khách bấm, bot gọi ngay `provider.is_paid(order_code)`.
    Nếu API xác nhận đã có giao dịch khớp → **tự động xác nhận đơn hàng ngay lập tức**
    (ghi order, khoá nút, thông báo; ticket KHÔNG tự đóng, staff tự bấm "Đóng ticket" khi xong) mà **không cần staff**.
    Nếu API chưa thấy giao dịch → báo cho staff kiểm tra thủ công như cũ.
  - **Vòng lặp nền tự động**: mỗi ticket còn tự động gọi API kiểm tra định kỳ
    (mặc định mỗi `15` giây, cấu hình qua `PAYMENT_AUTO_CHECK_INTERVAL` trong `.env`)
    ngay cả khi khách chưa bấm nút nào — nên nếu khách chuyển khoản đúng nội dung
    rồi quên bấm nút, đơn vẫn được tự động xác nhận.
  - Lưu ý với **SePay**: việc tự động đối soát chỉ hoạt động nếu bạn điền thêm
    `SEPAY_API_TOKEN` (API tra cứu giao dịch). Nếu không có token, `is_paid()`
    luôn trả về `False` và ticket sẽ cần staff xác nhận tay như trước.
  - Đừng đặt `PAYMENT_AUTO_CHECK_INTERVAL` quá thấp để tránh bị PayOS/SePay giới
    hạn tần suất gọi API (rate limit) khi có nhiều ticket mở cùng lúc.
- File `.env` đã được thêm các biến mới nhưng vẫn giữ `BOT_TOKEN` cũ của bạn — hãy
  điền lại token thật (đã bị ẩn khi mình đọc file gốc) trước khi chạy bot.
# Dekisugi-Open-Source
