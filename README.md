# SafeAnchor — Đồ án môn Mạng máy tính

**"Công cụ đồng hành, không phải phần mềm theo dõi lén."**

SafeAnchor là hệ thống hỗ trợ cha mẹ quản lý việc sử dụng máy tính của trẻ từ 6 đến 11 tuổi. Hệ thống có các chức năng chính:
- lọc trang web bằng DNS;
- giới hạn thời gian sử dụng máy;
- chặn ứng dụng;
- công khai cho trẻ biết các quy định đang được áp dụng.

> Trong quá trình thực hiện, nhóm đặt tên mã cho đồ án là **OpenGuard Kids (OGK)**. Vì vậy trong mã nguồn vẫn còn các tên `OGK_*`, dịch vụ `OGKAgent` và thư mục `%ProgramData%\OGK`.

### Kiến trúc hệ thống

| Thành phần | Vị trí chạy | Chức năng | Công nghệ |
|---|---|---|---|
| **Server** | Máy chủ | Lưu chính sách, nhận báo cáo, đẩy cập nhật xuống máy trẻ qua WebSocket | FastAPI, SQLite (WAL), SQLAlchemy |
| **Web phụ huynh** | Trình duyệt trên máy tính hoặc điện thoại | Đặt lịch, giới hạn thời gian, duyệt yêu cầu xin thêm giờ | Jinja2, HTMX, Chart.js |
| **Agent** | Máy của trẻ (Windows) | DNS proxy lọc web, đếm giờ chống chỉnh đồng hồ, chặn ứng dụng theo mã băm SHA-256 | Python asyncio |
| **SafeAnchor Kids** | Khay hệ thống trên máy của trẻ | Hiển thị thời gian còn lại, gửi yêu cầu xin thêm giờ | PySide6 |

---

## 1. Hướng dẫn chạy chương trình

**Yêu cầu:** Windows 10/11 và Python 3.11–3.14 (tải tại [python.org](https://www.python.org/downloads/). Khi cài đặt, chọn *Add python.exe to PATH*). Không cần quyền quản trị (admin).

Thầy/cô mở **PowerShell** tại thư mục dự án và chạy lệnh sau:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_demo.ps1
```

Script sẽ tự động thực hiện các bước:
1. Ở lần chạy đầu tiên, tạo môi trường ảo `.venv` và cài các thư viện cần thiết. Bước này mất vài phút và chỉ làm một lần.
2. Tạo dữ liệu mẫu gồm một phụ huynh ("Mẹ Lan") và hai trẻ (bé Bin, bé Na).
3. Khởi động **server** tại `http://127.0.0.1:8000`.
4. Ghép đôi agent với tài khoản của bé Bin.
5. Khởi động **agent**, với DNS proxy lắng nghe tại `127.0.0.1:53`.
6. Mở ứng dụng **SafeAnchor Kids**.
7. Mở trình duyệt vào trang web phụ huynh.

Mỗi thành phần chạy trong một cửa sổ PowerShell riêng. Để dừng hệ thống, thầy/cô chỉ cần đóng các cửa sổ này.

**Chạy bộ kiểm thử** (sau khi đã chạy script trên ít nhất một lần):

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Kết quả mong đợi: **153 passed**.

### Tài khoản dùng thử

| | |
|---|---|
| Trang web phụ huynh | http://127.0.0.1:8000 |
| Email / mật khẩu | `demo@ogk.local` / `OgkDemo@2026` |
| Trang chỉ đọc dành cho trẻ | http://127.0.0.1:8000/kid/xem-cua-bin-demo-token-2026 |
| Truy cập từ điện thoại cùng mạng Wi-Fi | `http://<IP máy chạy server>:8000` (script sẽ in địa chỉ này ra màn hình) |

---

## 2. Các chức năng có thể kiểm tra

| STT | Chức năng | Cách kiểm tra | Kết quả mong đợi |
|---|---|---|---|
| 1 | Chặn mạng xã hội bằng DNS | `nslookup tiktok.com 127.0.0.1` | Trả về `Non-existent domain` (NXDOMAIN); SafeAnchor Kids hiện thông báo |
| 2 | Không chặn trang học tập | `nslookup www.khanacademy.org 127.0.0.1` | Trả về địa chỉ IP bình thường |
| 3 | Chặn DNS-over-HTTPS (chống vượt bộ lọc) | `nslookup dns.google 127.0.0.1` | Trả về `Non-existent domain` |
| 4 | Cập nhật chính sách theo thời gian thực | Trên web phụ huynh: chọn bé Bin → thay đổi lịch hoặc giới hạn giờ → Lưu | Agent nhận chính sách mới qua WebSocket trong vài giây; SafeAnchor Kids cập nhật thời gian còn lại |
| 5 | Trẻ xin thêm giờ | Trong SafeAnchor Kids chọn **Xin thêm giờ** → trên web phụ huynh chọn Duyệt | Thời gian còn lại của trẻ được cộng thêm |
| 6 | Minh bạch với trẻ | Mở trang chỉ đọc dành cho trẻ (đường dẫn ở trên) | Trẻ xem được các quy định đang áp dụng và lịch sử thay đổi |
| 7 | Nhật ký thay đổi | Web phụ huynh → trang của bé Bin → mục **Ai đã đổi gì** | Mỗi lần thay đổi chính sách đều ghi lại người thay đổi, thời điểm và địa chỉ IP |

> **Về chế độ chạy thử:** khi chạy bằng `run_demo.ps1`, agent chạy như một chương trình bình thường, ở chế độ chỉ ghi nhận:
> - **không thay đổi cấu hình DNS của card mạng;**
> - **không thêm luật firewall;**
> - **không tắt tiến trình thật.**
>
> Muốn quay demo cảnh ứng dụng bị đóng thật, thêm tham số `-CloseBlockedApps`: agent chỉ đóng những ứng dụng phụ huynh đã chặn đích danh (theo tên tệp hoặc SHA-256), không đóng ứng dụng vì hết giờ, không khóa máy, không đổi DNS hay firewall.
>
> Nhóm em chọn cách này vì các thao tác trên cần quyền quản trị và tác động trực tiếp tới cấu hình mạng của máy. Nếu agent dừng đột ngột khi đang chạy thử, máy có thể bị mất kết nối Internet.
>
> Do đó, ở chế độ này thầy/cô vui lòng kiểm tra chức năng lọc web bằng lệnh `nslookup … 127.0.0.1` như bảng trên. Trình duyệt vẫn dùng DNS mặc định của máy nên sẽ không thấy trang bị chặn.
>
> Để kiểm tra chế độ chặn đầy đủ, agent cần được cài thành dịch vụ Windows theo [agent/INSTALL.md](agent/INSTALL.md). Nhóm em khuyến nghị thực hiện trên máy ảo.

---

## 3. Xử lý sự cố

| Hiện tượng | Cách khắc phục |
|---|---|
| Báo lỗi không tìm thấy Python | Cài Python từ python.org và chọn *Add python.exe to PATH* khi cài đặt |
| Báo lỗi *running scripts is disabled* | Chạy script đúng lệnh ở mục 1, trong đó có tham số `-ExecutionPolicy Bypass` |
| Agent báo cổng 53 đang được sử dụng | Chạy `powershell -ExecutionPolicy Bypass -File .\run_demo.ps1 -DnsPort 15353`, sau đó kiểm tra bằng `nslookup -port=15353 tiktok.com 127.0.0.1` |
| Cổng 8000 đang được sử dụng | Tắt chương trình đang dùng cổng 8000, hoặc chạy server thủ công với tham số `--port 8001` (xem mục 4) |
| Muốn chạy lại từ đầu | Chạy lại `run_demo.ps1`, dữ liệu mẫu sẽ được tạo mới. Thêm tham số `-NoReset` nếu muốn giữ dữ liệu cũ |

---

## 4. Chạy từng thành phần thủ công (tùy chọn)

```powershell
$env:OGK_COOKIE_SECURE = "0"                                   # cho phép đăng nhập qua HTTP khi chạy trong mạng LAN
.\.venv\Scripts\python.exe -m server.seed                      # tạo lại dữ liệu mẫu và in mã ghép đôi
.\.venv\Scripts\python.exe -m server.main --host 0.0.0.0       # server tại http://<IP>:8000
.\.venv\Scripts\python.exe -m agent.run_agent enroll --code XXXX-XXXX --server http://<IP>:8000
.\.venv\Scripts\python.exe -m agent.run_agent run --dns-port 15353
.\.venv\Scripts\python.exe -m agent.tray.app
```

- **Chạy server và agent trên hai máy khác nhau:** khởi động server với `--host 0.0.0.0`. Trên máy của trẻ, chạy lệnh `enroll` với `--server http://<IP máy server>:8000`.
- **Dùng HTTPS trong phòng thực hành:** chạy `python tools/gen_lab_ca.py --ip <IP server>`, sau đó chạy `python -m server.main --host 0.0.0.0 --tls`.
- **Cài agent thành dịch vụ Windows (chế độ chặn đầy đủ):** xem [agent/INSTALL.md](agent/INSTALL.md).

---

## 5. Cấu trúc thư mục

```text
agent/        Agent chạy trên máy của trẻ
  dns_wire.py, dns_proxy.py        phân tích gói tin DNS (RFC 1035) và DNS proxy UDP/TCP
  domain_rules.py                  so khớp tên miền theo danh mục, chặn DoH
  clock.py, schedule.py, core.py   đếm giờ chống chỉnh đồng hồ, lịch theo tuần
  app_control.py                   chặn ứng dụng theo mã băm SHA-256
  policy_verify.py, sync.py, ws_client.py   xác thực chữ ký chính sách, đồng bộ, WebSocket
  netguard.py, service.py          luật firewall, dịch vụ Windows
  tray/                            giao diện SafeAnchor Kids (PySide6)
server/       FastAPI: models, security, signing (Ed25519/HMAC), access (chống IDOR),
              reports, audit, jobs (xóa dữ liệu sau 90 ngày), routers/{agent_api, auth, dashboard, kid}
dashboard/    Giao diện web: templates Jinja2 và static (CSS, HTMX, Chart.js, mascot SVG)
tests/        153 test: kiểm thử đơn vị (DNS, đồng hồ, lịch, SHA-256, chữ ký...) và kiểm thử tích hợp (proxy, server)
tools/        Script đo hiệu năng (measure_dns, measure_resources, measure_policy_latency) và các công cụ hỗ trợ
data/         categories.csv (237 tên miền, 6 nhóm), test_domains.csv (bộ tên miền kiểm thử)
docs/         DECISIONS, PRIVACY, THREATMODEL, AI_USAGE
```

## 6. Tài liệu kèm theo

| Tài liệu | Nội dung |
|---|---|
| [docs/PRIVACY.md](docs/PRIVACY.md) | Dữ liệu được thu thập, thời gian lưu trữ, người được phép truy cập |
| [docs/THREATMODEL.md](docs/THREATMODEL.md) | Các cách trẻ có thể vượt qua hệ thống và biện pháp phòng chống |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Lý do lựa chọn các giải pháp kỹ thuật |
| [docs/AI_USAGE.md](docs/AI_USAGE.md) | Các phần có sử dụng công cụ AI hỗ trợ |
| [agent/INSTALL.md](agent/INSTALL.md) | Hướng dẫn cài agent thành dịch vụ Windows |

## 7. Bảo mật và phạm vi sử dụng

- **Không có chế độ ẩn:** biểu tượng SafeAnchor luôn hiển thị trên khay hệ thống. Nếu không hiển thị được biểu tượng, agent tự dừng kiểm soát.
- **Phạm vi sử dụng:** chỉ dành cho trẻ dưới 18 tuổi, trên thiết bị do gia đình quản lý, và trẻ được biết mình đang được quản lý. Không sử dụng để theo dõi người lớn.
- **Không lưu khóa bí mật trong mã nguồn.** Server đọc khóa từ các biến môi trường sau:

  | Biến môi trường | Dùng để |
  |---|---|
  | `OGK_SECRET` | khóa bí mật chung của server |
  | `OGK_DATA_KEY` | mã hóa dữ liệu bằng AES-256-GCM |
  | `OGK_SIGNING_KEY` | ký chính sách bằng Ed25519 |
  | `OGK_POLICY_ALG` | chọn thuật toán ký chính sách (`ed25519` hoặc `hmac-sha256`) |
  | `OGK_DB_URL` | đường dẫn cơ sở dữ liệu |
  | `OGK_COOKIE_SECURE` | bật/tắt cookie chỉ gửi qua HTTPS |

  Khi chạy thử mà chưa đặt các biến này, server tự sinh khóa *chỉ dùng cho môi trường phát triển* và lưu vào `server/instance/`. Thư mục này không được đưa lên Git.
