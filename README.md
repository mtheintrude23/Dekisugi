# Dekisugi

Bot Discord đa năng viết bằng Python (`discord.py`, Components V2): kinh tế, trò chơi, quản trị, AutoMod và tiện ích.

## Tính năng

- **Kinh tế:** ví ZenCash, điểm danh, ngân hàng, sổ tiết kiệm, chứng khoán và crypto mô phỏng.
- **Trò chơi:** Bầu Cua, Tài Xỉu, Blackjack, UNO, đua thú, xổ số, Ma Sói.
- **Nhập vai, chiến thuật:** Luyện Bá Khí (tu tiên) và Kingdom Empire.
- **Quản trị:** AutoMod, cách ly (quarantine), kiểm duyệt, lời chào thành viên.
- **Tiện ích:** thời tiết, từ điển, thông tin user, tự gửi video TikTok/YouTube.

## Cài đặt

Yêu cầu Python 3.10 trở lên.

```bash
pip install -r requirements.txt
pip install "discord.py>=2.6.0" imageio-ffmpeg
```

Trong [Discord Developer Portal](https://discord.com/developers/applications), bật cả ba **Privileged Gateway Intents** (Presence, Server Members, Message Content).

Sửa `OWNER_IDS` trong `config.py` và `ADMIN_ID` trong `bot.py` thành ID Discord của bạn.

## Cấu hình `.env`

```env
BOT_TOKEN=your_discord_bot_token
ECONOMY_DB=economy.db
BAKHI_DB=bakhi.db
BANK_DB=bank.db
MASOI_DB=masoi.sqlite3
MASOI_ASSET_ROOT=./masoi
```

Chỉ `BOT_TOKEN` là bắt buộc, nhưng nên đặt `BANK_DB` và `MASOI_ASSET_ROOT` vì mặc định trỏ tới `/home/container/`.

Biến tuỳ chọn:

| Biến | Công dụng |
|---|---|
| `BAUCUA_WEBHOOK_URL` | Webhook cho Bầu Cua |
| `WEATHER_DEFAULT_LOCATION` | Địa điểm mặc định (Ho Chi Minh City) |
| `WEATHER_USER_AGENT` | User-Agent kèm thông tin liên hệ |
| `TRADING_DATA_SOURCE` | `yahoo` (mặc định), `http`, `simulated` |
| `TRADING_API_URL`, `TRADING_API_TOKEN` | Dùng cho nguồn `http` |
| `TRADING_FEE_STOCK`, `TRADING_FEE_CRYPTO` | Phí giao dịch (%), mặc định 0.10 |
| `TRADING_ZEN_TO_VND`, `TRADING_USDT_TO_VND` | Tỷ giá quy đổi |
| `TRADING_ADMIN_IDS` | ID admin thị trường, cách nhau bằng dấu phẩy |

## Chạy bot

```bash
python main.py
```

## Cách dùng lệnh

Prefix là `d`, `z` (không phân biệt hoa thường) hoặc mention bot. Ví dụ: `dhelp`, `zcash`. Phần lớn lệnh cũng dùng được bằng slash `/`.

Trong bảng dưới, `<...>` là bắt buộc, `[...]` là tuỳ chọn.

### Chung

| Lệnh | Mô tả |
|---|---|
| `help [lệnh]` (`h`, `commands`) | Danh sách lệnh hoặc chi tiết một lệnh |
| `ping` | Độ trễ và trạng thái bot |
| `userinfo [user]` (`ui`, `whois`) | Thẻ thông tin người dùng |
| `weather [địa điểm]` (`wt`, `thoitiet`) | Thời tiết và dự báo |
| `tra <từ>` | Tra từ điển tiếng Việt |
| `tiktok [state]` | Bật/tắt tự gửi video, ảnh TikTok |
| `youtube [state]` | Bật/tắt tự gửi video YouTube |

### Kinh tế

| Lệnh | Mô tả |
|---|---|
| `daily` | Điểm danh nhận ZenCash |
| `cash [user]` (`bal`, `balance`) | Xem số dư |
| `give <user> <số tiền>` | Chuyển ZenCash |
| `history [user]` (`lichsu`, `his`) | Lịch sử tiền vào/ra |
| `top` | Bảng xếp hạng người giàu |

### Ngân hàng (`bank`, `nganhang`, `nh`)

| Lệnh | Mô tả |
|---|---|
| `bank tao` | Mở tài khoản |
| `bank info` | Thông tin tài khoản |
| `bank nap <tiền>` / `bank rut <tiền>` | Nạp / rút |
| `bank vay <tiền>` | Vay, hạn trả một tuần |
| `bank tra [tiền]` | Trả nợ (bỏ trống để trả hết) |
| `bank no` | Khoản vay và hạn trả |
| `bank chuyen <số TK> <tiền>` | Chuyển khoản, xác minh OTP qua DM |
| `bank lichsu` | 8 giao dịch gần nhất |
| `stk xem` | Sổ tiết kiệm và lãi suất |
| `stk gui <tiền>` / `stk rut <tiền>` | Gửi / rút tiết kiệm |

### Chứng khoán và crypto mô phỏng

| Lệnh | Mô tả |
|---|---|
| `trading` (`stock`, `ck`, `market`, `chungkhoan`) | Mở thị trường |
| `marketchart <mã> [khung]` (`bieudo`) | Biểu đồ nến 1D, 1W, 1M, 3M, 1Y |
| `tradinghelp` (`huongdan`, `stockhelp`) | Hướng dẫn |

### Trò chơi

| Lệnh | Mô tả |
|---|---|
| `baucua` (`bc`) | Bầu Cua cả kênh |
| `taixiu` (`tx`) | Tài Xỉu cả kênh |
| `blackjack <cược>` (`bj`, `21`) | Xì dách |
| `bjpvp <đối thủ> <cược>` | Blackjack PvP |
| `uno [cược]` | Phòng UNO |
| `race` (`srace`, `duathu`) | Đua thú |
| `races` (`sraces`, `duathuonline`) | Đua thú 3 người |
| `veso` | Bảng điều khiển xổ số |
| `lottery_channel <kênh>` | Đặt kênh xổ số |
| `masoi` (`ms`) | Phòng Ma Sói (chỉ prefix) |

### Luyện Bá Khí

Mở giao diện chính bằng `luyenba` (`lbk`, `lb`, `bk`, `game`). Dùng dạng `luyenba <lệnh con>`.

| Lệnh con | Mô tả |
|---|---|
| `ho-so [người]` | Hồ sơ nhân vật |
| `tu-luyen` | Tu luyện nhận EXP |
| `dot-pha` | Đột phá cảnh giới |
| `thien-kiep` | Bảng Thiên Kiếp |
| `ho-phap` | Thuê Hộ Pháp |
| `shop` | Cửa hàng NPC trong game |
| `mua <vật phẩm> [số lượng]` | Mua vật phẩm trong game |
| `tu-do` | Túi đồ |
| `trang-bi <vật phẩm>` | Trang bị |
| `thao-trang-bi <ô>` | Tháo trang bị |
| `su-dung <vật phẩm> [số lượng]` | Dùng vật phẩm |
| `che-tao <vật phẩm>` | Chế tạo đan dược |
| `chien-dau` | Đánh quái |
| `pvp <đối thủ>` | Thách đấu |
| `boss` | Đánh boss |
| `nhiem-vu` | Nhiệm vụ |
| `thanh-tuu` | Thành tựu |
| `diem-danh` | Điểm danh |
| `top` | Bảng xếp hạng |
| `lich-su` | Lịch sử giao dịch, trận đấu |

Hệ thống mở rộng: `thegioi` (`tg`, `world`), dùng dạng `thegioi <lệnh con>`.

| Lệnh con | Mô tả |
|---|---|
| `cho-dan` | Chợ người chơi |
| `rao-ban` | Rao bán vật phẩm |
| `linh-thu` | Linh thú |
| `cong-phap` | Công pháp |
| `bi-canh` | Bí cảnh |
| `thap-vo-tan` | Tháp vô tận |
| `be-quan` / `be-quan-nhan` | Bế quan / nhận thưởng |
| `tong-mon` | Tông môn |
| `truyen-thua` | Chọn truyền thừa |
| `dong-phu` | Động phủ |
| `ma-ton` | Boss Ma Tôn |
| `pvp-mua` | Điểm PvP mùa |

### Kingdom Empire

Chơi bằng nút bấm.

| Lệnh | Mô tả |
|---|---|
| `kingdom` (`k`, `menu`) | Mở bảng điều khiển |
| `kingdompanel` | Đăng bảng khởi chạy (quyền Quản lý máy chủ) |

### AutoMod và cách ly

| Lệnh | Mô tả |
|---|---|
| `setup` | Trình cài đặt bảo mật tự động |
| `automod` | Bảng điều khiển AutoMod |
| `monitor` | Giám sát server |
| `whitelist` | Xem whitelist |
| `whitelist add <mục tiêu>` / `whitelist remove <mục tiêu>` | Thêm / xoá whitelist |
| `quarantine add <member> [lý do]` (`qadd`, `jail`) | Cách ly |
| `quarantine remove <member> [lý do]` (`unjail`, `qremove`) | Gỡ cách ly |
| `quarantine list` (`qlist`) | Danh sách cách ly |
| `quarantine info <member>` (`qinfo`) | Hồ sơ cách ly |
| `quarantine grant <member>` / `quarantine revoke <member>` | Cấp / gỡ quyền dùng cách ly (chủ server) |
| `quarantine access` | Ai được quyền cách ly |

### Kiểm duyệt

| Lệnh | Mô tả |
|---|---|
| `timeout <member> <thời gian> [lý do]` (`mute`, `to`) | Timeout |
| `untimeout <member>` (`unmute`) | Gỡ timeout |
| `ban <member>` (`b`) | Ban |
| `unban <user>` (`ub`) | Gỡ ban |
| `softban <member>` (`sb`) | Ban rồi gỡ ngay để xoá tin nhắn |
| `kick <member>` | Kick |
| `vmute <member>` / `vunmute <member>` | Tắt / mở mic |
| `warn <member> [lý do]` (`w`) | Cảnh cáo |
| `warnings <member>` (`warns`) | Xem cảnh cáo |
| `clearwarn <member> [id]` (`cw`) | Xoá cảnh cáo |
| `purge <số lượng>` (`clear`, `clean`) | Xoá tin nhắn hàng loạt |
| `lock [kênh]` / `unlock [kênh]` | Khoá / mở kênh |
| `slowmode <giây> [kênh]` (`sm`) | Chế độ chậm |
| `nick <member> [biệt danh]` | Đổi biệt danh |
| `setlogchannel <kênh>` (`modlog`) | Đặt kênh log |

### Lời chào thành viên

| Lệnh | Mô tả |
|---|---|
| `welcome setup [kênh]` | Bảng cài đặt |
| `welcome test [member]` | Xem thử |
| `welcome variables` | Các biến dùng được |
| `welcome remove` | Tắt lời chào |

## Lệnh dành cho chủ bot và admin

| Lệnh | Mô tả |
|---|---|
| `eco add` / `eco remove` / `eco set <user> <tiền>` | Quản lý tiền |
| `eco resetdaily <user>` | Cho điểm danh lại |
| `eco addadmin` / `eco removeadmin <user>` | Quản lý admin eco (chủ bot) |
| `eco admins` | Danh sách admin eco (chủ bot) |
| `bankpayout [lãi suất]` | Trả lãi ngay |
| `tradeadmin grant <member> <tiền> <lý do>` | Cấp/trừ ví giao dịch |
| `tradeadmin fee <loại> <phần trăm> <lý do>` | Đặt phí |
| `tradeadmin source <nguồn> <lý do>` | Chọn nguồn giá |
| `tradeadmin status` / `tradeadmin audit` | Trạng thái / nhật ký |
| `addrole <member> <role>` / `unrole <member> <role>` | Thêm / gỡ role |
| `unbanbot <user>` | Gỡ ban-bot do spam |
| `bjemoji` / `unoemoji` | Quản lý emoji bài |
| `jsk` | Công cụ debug Jishaku |

Slash Luyện Bá Khí: `/bkadmin tang-vat-pham`, `tang-tien`, `dat-cap`, `xoa-ho-so`, `su-kien`, `boss-xuat-hien`, `bat-tat-vat-pham`.

**Gửi tin qua DM:** chủ bot nhắn riêng cho bot `[channel_id] nội dung` để bot gửi vào kênh đó.

## Chống spam

Gửi từ 5 lệnh trong 5 giây sẽ bị cấm dùng bot: lần đầu 10 phút, lần hai 2 giờ, từ lần ba 1 ngày.

## Cấu trúc thư mục

```
main.py          Điểm khởi chạy
bot.py           Lớp bot, help, chống spam
config.py        Cấu hình
wallet.py        Dữ liệu tiền tệ
cogs/            Các module lệnh
utils/           Tiện ích và UI dùng chung
assets/, cards/, fonts/, masoi/, uno_emojis/   Tài nguyên
```

## Lưu ý

Không commit `.env` hay file database lên Git.
