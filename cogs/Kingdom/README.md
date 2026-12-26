# Kingdom Empire — game chiến lược Discord, chơi 100% bằng nút bấm

Không còn lệnh gõ tay. Người chơi chỉ cần **mở menu một lần**, sau đó mọi thứ — xây dựng, luyện quân, nghiên cứu,
chợ, liên minh, hành quân PvP, nhận thưởng… — đều là **nút bấm và menu chọn** trên cùng một tin nhắn (bấm là đổi trang tại chỗ,
không spam kênh chat).

## Cách mở game

| Cách | Mô tả |
|---|---|
| Nút **🏰 Mở đế chế của tôi** | Quản trị viên đăng bảng khởi chạy một lần (`kingdompanel`). Người chơi chỉ bấm nút → nhận bảng điều khiển **riêng, ẩn**. Nút vẫn dùng được sau khi khởi động lại bot. |
| `/kingdom` (slash) | Mở bảng riêng (ẩn). Cần đồng bộ slash command (`await bot.tree.sync()`) ở bot chủ. |
| `<prefix>kingdom` (alias `k`, `menu`) | Mở bảng điều khiển trong kênh; chỉ chủ sở hữu bấm được. |

Hai lệnh duy nhất còn lại: `kingdom` (mở menu) và `kingdompanel` (đăng bảng khởi chạy, cần quyền *Quản lý máy chủ*).

## Các trang

- **Trang chủ**: ảnh thành trì, chỉ số, tài nguyên, hàng đợi xây/nghiên cứu, gợi ý thu hoạch/nhận thưởng; nút Thu hoạch, Khám phá, Đột kích.
- **Lần đầu**: chọn tên gợi ý, đổi tên ngẫu nhiên, hoặc tự đặt tên (hộp nhập — chỗ duy nhất cần gõ chữ).
- **Xây dựng**: chọn nhóm → chọn công trình → xem chi phí/điều kiện (✅/❌) → bấm Xây/Nâng cấp.
- **Quân đội**: huấn luyện (×1/×10/×50/×100/Tối đa), trang bị, đột kích NPC, hành quân PvP (chọn mục tiêu bằng menu hoặc chọn người chơi), gọi quân về, báo cáo trận.
- **Nghiên cứu**, **Bản đồ** (ảnh + Khám phá), **Kinh tế** (sản lượng/giờ, duy trì quân).
- **Chợ**: mua hàng NPC, mua của người chơi, đăng bán (chọn tài nguyên → số lượng → giá), hủy đơn, lịch sử.
- **Nhiệm vụ / Sự kiện**: nút *Nhận tất cả*. **Xếp hạng**, **Hồ sơ** (kho đồ, thành tựu).
- **Ngoại giao**: lập liên minh (chọn biểu tượng), mời bằng menu chọn người dùng, chấp nhận/từ chối lời mời, chuyển quyền, giải tán, rời; hòa bình/tuyên chiến/đình chiến 6-24-72 giờ.
- **Quản trị** (chỉ chủ bot, nút chỉ hiện với chủ bot): cộng/đặt về 0 tài nguyên, chỉnh cấp/uy danh, xóa đế chế (có xác nhận).

Thao tác nguy hiểm (giải tán, rời liên minh, chuyển quyền, xóa đế chế) luôn có trang **Xác nhận**.
Bảng hết hạn sau 10 phút không thao tác (nút bị khóa) — mở lại bằng nút/menu là xong; dữ liệu nằm trong SQLite.

## Cấu trúc

- `kingdom.py` — extension entry point (database, scheduler, lệnh mở menu, bảng khởi chạy bền vững).
- `commands/menu.py` — hai lệnh duy nhất.
- `views/app.py` — khung giao diện: một tin nhắn điều hướng tại chỗ, kiểm tra chủ sở hữu, banner kết quả, xử lý lỗi/hết phiên.
- `views/pages/` — từng trang (`core`, `army`, `market`, `social`), đăng ký bằng `@register("tên")`.
- `queries.py` — truy vấn chỉ-đọc cho giao diện. `systems/` — logic gameplay (không đổi, thêm `admin.py`, `construction_quote`, `leave_alliance`).
- `rendering/` — ảnh PNG/GIF bằng Pillow (cache ở `cache/images/`).
- `tests/` — kiểm thử luồng nút bấm.

## Cài đặt

Python 3.10+, `discord.py>=2.6.0` (cần Components V2), `aiosqlite`, `Pillow`.

```bash
python -m pip install -r requirements.txt
```

```python
class Bot(commands.Bot):
    async def setup_hook(self):
        await self.load_extension("cogs.Kingdom.kingdom")
        # await self.tree.sync()   # nếu muốn dùng /kingdom
```

Slash/prefix: bật **Message Content Intent** nếu dùng prefix. Không ghi token thật vào mã nguồn.

## Kiểm thử

```bash
python -m unittest discover -s tests -v
```

Bộ test dựng mọi trang, bấm nút thật trên SQLite thật và kiểm tra giới hạn Components V2 (≤40 component, ≤5 nút/hàng,
≤25 lựa chọn, ≤4000 ký tự). Nếu `discord.py`/`aiosqlite` chưa cài, test tự dùng bản giả tối thiểu trong `tests/fakes.py`.

## Phạm vi xác minh

Logic trang/nút và game đã được kiểm thử như trên. **Chưa thử trên Discord thật** (môi trường tạo file không cài được
`discord.py`): hãy thử nhanh sau khi triển khai — đặc biệt gửi/sửa tin nhắn kèm ảnh GIF và menu chọn người dùng.
