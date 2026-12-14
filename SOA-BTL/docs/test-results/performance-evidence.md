# Performance / Load Test · AI Student Assistant

Mốc mã nguồn phía server là [`e66701d`](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/e66701d) trên `origin/main`. Các lượt đo chạy ngày 14/12/2026 trên API local với database tổng hợp riêng. [Kịch bản k6](../../tests/performance/studymate.k6.js) · [Số liệu JSON](performance-k6.json)

## Môi trường và workload

- k6 `1.0.0` trên Windows x64, Intel Core i5-12450HX (8 lõi, 12 luồng logic). API dùng Python `3.12.8` và Waitress `3.0.2`. PostgreSQL `17.12` và pgvector `0.8.7` chạy trong Docker Desktop. Client và backend kết nối qua HTTP loopback, DB được tạo riêng và áp migration Alembic.
- Kiểm thử `POST /api/v1/client-sessions`, `GET/PUT /api/v1/consents`, `POST /api/v1/grade-goals/{id}/calculate` và `GET /api/v1/documents`. Hồ sơ điểm dùng nguồn `MANUAL`. Documents chỉ liệt kê metadata và trả danh sách rỗng hợp lệ cho phiên mới. Kết nối LLM/embedding tắt ở backend benchmark.
- Lượt `onboarding` tạo phiên. Lượt `mixed` chuẩn bị một phiên, một consent và một mục tiêu điểm cho mỗi VU trong `setup()`, sau đó luân phiên `GET consents`, `PUT consents`, `calculate` và `GET documents`. Payload tính dùng giữa kỳ 40%, đạt 8,5/10, cuối kỳ 60%, chưa chấm, mục tiêu 8,5/10. Script xác nhận response khả thi và điểm cần đạt bằng 8,5.

| Lượt đo | VU chạy đồng thời | Khởi động / đo | Nghỉ sau mỗi request | Xác thực | Luồng Waitress | Hạn mức API thường / khóa / phút |
| --- | ---: | --- | ---: | --- | ---: | ---: |
| Onboarding | 1 | 8 giây / 48 giây | 4 giây | Tạo phiên, kiểm tra token opaque trả về | 4 | 120 |
| Mixed tải thường | 8 | 10 giây / 60 giây | 0,8 giây | So sánh opaque và Bearer | 4 | 120 |
| Mixed tải liên tục, 2 lần mỗi cấu hình | 16 | 8 giây / 30 giây | 0 giây | Bearer | 4 hoặc 8 | 10.000 |

Tất cả lượt dùng `constant-vus`. Mỗi VU chờ response rồi mới gửi tiếp. Chỉ tính các request bắt đầu trong cửa sổ đo, sau phần làm ấm. Throughput là số request đo chia thời lượng cửa sổ. Goodput chỉ tính response đạt kiểm tra. Latency p50/p95 dùng duration HTTP của k6 và được ghi riêng cho response thành công. Error rate gồm status ngoài kỳ vọng hoặc body sai kiểm tra nghiệp vụ. `429` được đếm riêng. Ngưỡng lỗi dưới 1% dùng để báo lượt đạt hoặc trượt. [Tài liệu metric k6](https://grafana.com/docs/k6/latest/using-k6/metrics/reference/) · [Executor constant-vus](https://grafana.com/docs/k6/latest/using-k6/scenarios/executors/constant-vus/)

Rate limiting và audit log bật trong mọi lượt. Tạo phiên giữ giới hạn 20 lần/phút theo IP. Hai lượt tải thường dùng cùng cấu hình backend có cấp Bearer JWT. Kịch bản chỉ đổi loại token đã được API cấp cho mỗi phiên. Trong phép so sánh Waitress, cả hai cấu hình dùng Bearer và đặt hạn mức `general_api` trên instance lab ở 10.000 lần/phút cho mỗi khóa. Hai cấu hình dùng cùng workload, thời lượng, môi trường và DB. Backend khởi động lại trước mỗi lượt, thứ tự chạy 4 → 8 → 8 → 4 luồng.

## Kết quả

### Toàn bộ lượt đo

| Lượt đo | Request | p50 (ms) | p95 (ms) | Request/s | Goodput/s | Lỗi | HTTP 429 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Tạo phiên (1 VU) | 12 | 16,83 | 23,66 | 0,25 | 0,25 | 0 (0,00%) | 0 |
| Mixed · opaque (8 VU) | 584 | 8,70 | 41,65 | 9,73 | 5,47 | 256 (43,84%) | 256 |
| Mixed · Bearer (8 VU) | 577 | 20,67 | 52,63 | 9,62 | 9,62 | 0 (0,00%) | 0 |
| Mixed · 4 luồng A (16 VU) | 8.616 | 53,87 | 69,99 | 287,20 | 287,20 | 0 (0,00%) | 0 |
| Mixed · 8 luồng A (16 VU) | 8.061 | 54,74 | 87,27 | 268,70 | 268,70 | 0 (0,00%) | 0 |
| Mixed · 8 luồng B (16 VU) | 8.126 | 54,20 | 85,94 | 270,87 | 270,87 | 0 (0,00%) | 0 |
| Mixed · 4 luồng B (16 VU) | 8.615 | 53,96 | 70,11 | 287,17 | 287,17 | 0 (0,00%) | 0 |

Lượt opaque vượt ngưỡng lỗi nên k6 trả exit code `99`. Sáu lượt còn lại trả `0`. Ca onboarding có 12 mẫu do nhịp gửi 4 giây/lần, phù hợp kiểm tra luồng tạo phiên ở tải nhẹ. [Kết quả theo từng lượt](performance-k6.json)

### Từng API ở tải thường

Tạo phiên lấy từ lượt onboarding. Bốn thao tác sau lấy từ cùng lượt mixed 8 VU dùng Bearer. Request gửi trong `setup()` được loại khỏi bảng.

| API | Request | p50 (ms) | p95 (ms) | Request/s | Lỗi |
| --- | ---: | ---: | ---: | ---: | ---: |
| POST `/client-sessions` | 12 | 16,83 | 23,66 | 0,25 | 0,00% |
| GET `/consents` | 145 | 18,27 | 42,91 | 2,42 | 0,00% |
| PUT `/consents` | 144 | 31,53 | 63,44 | 2,40 | 0,00% |
| POST `/grade-goals/{id}/calculate` | 144 | 15,64 | 35,87 | 2,40 | 0,00% |
| GET `/documents` | 144 | 16,98 | 42,65 | 2,40 | 0,00% |

Phạm vi phép đo Documents là liệt kê metadata với phiên mới. Số liệu search, tóm tắt và PoC chỉ mục vector được lưu trong một phép đo riêng. [Bằng chứng Documents và pgvector](../final-defense/evidence.json)

## Nút thắt và đề xuất

### 1. Hạn mức IP của token opaque làm giảm thông lượng thành công

Hai lượt 8 VU dùng cùng workload, thời lượng, bốn luồng Waitress và cùng hạn mức mặc định. Với `X-Session-Token`, **256/584 request trả `429` (43,84%)**, tất cả audit lỗi đều có mã `RATE_LIMITED`. Dùng `Authorization: Bearer` với JWT do API phát hành, **577/577 request** đạt kiểm tra. Goodput tăng từ **5,47 lên 9,62 request/s**, khoảng **75,9%**. P95 của riêng response thành công là **47,62 ms** với opaque và **52,63 ms** với Bearer. Goodput thể hiện tác động của hạn mức rõ hơn latency tổng, vì `429` có thể kết thúc sớm.

Mã backend phân hạn mức opaque theo hash token và thêm một trần chung theo IP là `max(3 × limit, 180)`. Với `general_api = 120`, tám phiên opaque từ cùng IP cùng chịu trần **360 request/phút**. JWT hợp lệ dùng khóa `client_session_id` của phiên. Client mới nên ưu tiên Bearer đã được API hỗ trợ và theo dõi tỷ lệ `429` riêng cho traffic legacy, nhất là khi nhiều người dùng chung một IP. [Mã rate limiter](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/e66701d/SOA-BTL/backend/src/student_assistant/shared/rate_limit.py#L208)

### 2. Hàng đợi Waitress xuất hiện khi 16 VU gửi liên tục

Audit Flask đo thời gian từ lúc bắt đầu xử lý trong Flask tới lúc ghi audit cho cùng request đã đánh dấu. Cảnh báo và đỉnh queue lấy từ log Waitress của toàn lượt, gồm cả phần làm ấm.

| Cấu hình tải liên tục | p95 HTTP (ms) | p95 Flask audit (ms) | Cảnh báo queue | Đỉnh queue ghi nhận |
| --- | ---: | ---: | ---: | ---: |
| 4 luồng A | 69,99 | 22,40 | 10.785 | 14 |
| 8 luồng A | 87,27 | 47,51 | 10.233 | 10 |
| 8 luồng B | 85,94 | 47,23 | 10.273 | 10 |
| 4 luồng B | 70,11 | 22,46 | 10.901 | 14 |

Tăng từ 4 lên 8 luồng làm đỉnh queue ghi nhận giảm từ 14 xuống 10, đồng thời thời gian xử lý bên Flask tăng. Trung vị p95 HTTP của hai lượt tăng **70,05 → 86,60 ms** (**+23,6%**) và thông lượng giảm **287,18 → 269,78 request/s** (**−6,1%**). Với cấu hình lab này, chọn **4 luồng**. Trước khi thử mức đồng thời cao hơn, đo thời gian SQL và chờ kết nối theo endpoint, bắt đầu từ `PUT /consents`, thao tác có p95 cao nhất ở lượt tải thường. Kiểm chứng lại trên DB có kích thước đại diện trước khi chọn cấu hình triển khai.

## Chạy lại trên môi trường local

Chuẩn bị k6, Python với các dependency backend, Docker Desktop, và database riêng cho thử nghiệm. Từ `SOA-BTL`, có thể khởi động PostgreSQL như sau. Mật khẩu dưới đây chỉ thuộc container local dùng cho phép đo.

```powershell
docker run --rm -d --name soa-load-pg -p 127.0.0.1:55442:5432 -e POSTGRES_DB=soa_load_perf -e POSTGRES_PASSWORD=soa_load_local pgvector/pgvector:0.8.7-pg17-bookworm
```

Mở terminal backend ở thư mục `SOA-BTL/backend`. Chạy lệnh migration sau khi PostgreSQL sẵn sàng, rồi giữ tiến trình Waitress đang chạy. Cho phép rate limiting và audit log để quan sát các ca giống báo cáo.

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://postgres:soa_load_local@127.0.0.1:55442/soa_load_perf'
$env:PYTHON_DOTENV_DISABLED = '1'
$env:LOCAL_DEMO_ENABLED = 'false'
$env:JWT_SECRET = 'soa-load-local-jwt-secret-only-for-this-test'
$env:RATE_LIMIT_ENABLED = 'true'
$env:RATE_LIMIT_WINDOW_SECONDS = '60'
$env:RATE_LIMIT_SESSION_CREATE_PER_MINUTE = '20'
$env:RATE_LIMIT_DEFAULT_PER_MINUTE = '120'
$env:AUDIT_LOG_ENABLED = 'true'
python -m flask --app wsgi:app db upgrade
waitress-serve --listen=127.0.0.1:8000 --threads=4 wsgi:app
```

Ở terminal thứ hai từ `SOA-BTL`, chạy từng kịch bản. Khởi động lại backend giữa các lượt để cửa sổ giới hạn tạo phiên bắt đầu lại, đặc biệt trước `setup()` với 16 VU. Có thể đổi cổng nếu `8000` đang được dùng.

```powershell
k6 run --no-usage-report -e BASE_URL=http://127.0.0.1:8000 -e PROFILE=onboarding -e AUTH_MODE=opaque -e VUS=1 -e WARMUP_SECONDS=8 -e MEASURE_SECONDS=48 -e THINK_SECONDS=4 -e SUMMARY_PATH=onboarding.json tests/performance/studymate.k6.js
k6 run --no-usage-report -e BASE_URL=http://127.0.0.1:8000 -e PROFILE=mixed -e AUTH_MODE=opaque -e VUS=8 -e WARMUP_SECONDS=10 -e MEASURE_SECONDS=60 -e THINK_SECONDS=0.8 -e SUMMARY_PATH=mixed-opaque.json tests/performance/studymate.k6.js
```

Khởi động lại Waitress với cùng cấu hình rồi chạy lại lệnh `PROFILE=mixed` bằng `AUTH_MODE=bearer` và `SUMMARY_PATH=mixed-bearer.json`. Ở lượt opaque, k6 có thể trả exit code 99 khi error rate vượt ngưỡng. File JSON vẫn ghi lại số request bị giới hạn.

Để so sánh tải liên tục, đặt `RATE_LIMIT_DEFAULT_PER_MINUTE=10000` tại terminal backend trước khi khởi động Waitress. Chạy kịch bản dưới đây lần lượt với `--threads=4` và `--threads=8`, đổi `SUMMARY_PATH` để giữ cả hai kết quả. Tìm `Task queue depth is` trong log Waitress. Dùng `X-Request-ID` có tiền tố `perf-measure-` để chọn các dòng audit thuộc cửa sổ đo.

```powershell
k6 run --no-usage-report -e BASE_URL=http://127.0.0.1:8000 -e PROFILE=mixed -e AUTH_MODE=bearer -e VUS=16 -e WARMUP_SECONDS=8 -e MEASURE_SECONDS=30 -e THINK_SECONDS=0 -e SUMMARY_PATH=capacity.json tests/performance/studymate.k6.js
```

Kết thúc đo, dừng Waitress và container `soa-load-pg` đã tạo cho phép thử.
