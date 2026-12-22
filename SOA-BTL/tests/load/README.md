# Kiểm thử tải thực tế bằng Locust (Load / Stress / Spike Test)

Thư mục này chứa bộ kịch bản kiểm thử tải chuẩn bằng **Locust** chạy trên stack thật **Waitress WSGI + PostgreSQL/pgvector**, kèm **Stub AI Server có độ trễ kiểm soát** (nói đúng giao thức Ollama REST nên **không cần sửa mã nguồn backend production** và không tốn quota Gemini/OpenAI).

## 1. Kiến trúc môi trường đo

```text
Locust (10 / 50 / 100 VU hoặc Spike 10->100->10 VU)
   │  HTTP/1.1 (Bearer JWT + Consent + V1/V2 API)
   ▼
Backend Flask + Waitress (--threads=4, port 8000)
   ├──▶ PostgreSQL 17 + pgvector (vector 1536 chiều, cosine search, session, consent, grade, chat, audit log)
   └──▶ Stub AI Server (Ollama REST /api/embed & /api/chat, latency mặc định: embed 15ms, chat 60ms, jitter ±10ms)
```

### Hành vi người dùng ảo (Virtual User)

- **Chuẩn bị phiên (`on_start`)**:
  1. `POST /api/v1/client-sessions` → nhận Bearer JWT.
  2. `PUT /api/v1/consents` → cấp 4 quyền (`KNOWLEDGE_QA`, `KNOWLEDGE_SEARCH`, `DOCUMENT_SUMMARY`, `GRADE_PLANNING`) trên môn học `course_id=7040`.
  3. `POST /api/v1/documents/sync` → đồng bộ tài liệu 4 chương (`external_doc_id=9001`, tạo embedding 1536 chiều trên `pgvector`).
  4. `POST /api/v1/grade-goals` → tạo mục tiêu điểm học phần.
  5. `POST /api/v1/chat/sessions` → tạo 2 phiên chat (`COURSE_CONTEXT` cho RAG và `GENERAL`).
- **Vòng lặp tải hỗn hợp (`LOAD_PROFILE=full`, mặc định)**:
  | Trọng số | Endpoint | Mục đích đo |
  | ---: | --- | --- |
  | 4 | `GET /api/v2/documents` | Phân trang V2 (`{items, pagination}`), xác thực Bearer-only |
  | 4 | `GET /api/v1/documents/search` | Tìm kiếm vector cosine trên PostgreSQL/pgvector + Stub Embedding |
  | 4 | `POST /api/v1/grade-goals/{id}/calculate` | Tính toán điểm trọng số `Decimal` + ghi DB |
  | 3 | `GET /api/v1/consents` | Đọc ma trận quyền truy xuất dữ liệu |
  | 3 | `POST /api/v1/chat/sessions/{id}/messages` `[RAG]` | Hỏi đáp có trích dẫn verbatim (`COURSE_CONTEXT`) + Stub LLM |
  | 2 | `GET /api/v1/documents` `[deprecated]` | Kiểm chứng endpoint V1 deprecated trả đủ header RFC 8594 (`Deprecation: true`) |
  | 1 | `GET /api/v2/chat/sessions/{id}/messages` | Đọc lịch sử hội thoại theo chuẩn V2 |
  | 1 | `POST /api/v1/chat/sessions/{id}/messages` `[GENERAL]` | Hỏi đáp tổng quát + Stub LLM |
- **Kịch bản API thuần DB (`LOAD_PROFILE=db_only`)**: chỉ chạy các endpoint thuần PostgreSQL (`documents` V2/V1, `grade-goals/calculate`, `consents`, `chat/sessions` V2), không gọi Stub AI.

## 2. Chạy 1 lệnh bằng Docker (Khuyến nghị)

Yêu cầu duy nhất: **Docker Engine / Docker Desktop** (không cần cài Python hay Locust trên máy host).

Từ thư mục `SOA-BTL/`:

### Linux / macOS / WSL
```bash
# Chạy toàn bộ 4 kịch bản chuẩn: normal (10 VU), high (50 VU), stress (100 VU), spike (10->100->10 VU)
./tests/load/run_load_tests.sh all

# Hoặc chạy từng kịch bản riêng lẻ:
./tests/load/run_load_tests.sh normal     # 10 VU, 60s
./tests/load/run_load_tests.sh high       # 50 VU, 60s
./tests/load/run_load_tests.sh stress     # 100 VU, 60s
./tests/load/run_load_tests.sh spike      # 10 -> 100 -> 10 VU, 80s (SpikeLoadShape)
./tests/load/run_load_tests.sh db-only    # 50 VU, 60s (thuần DB, không gọi AI)

# Dừng stack sau khi đo xong:
./tests/load/run_load_tests.sh down
```

### Windows (PowerShell)
```powershell
.\tests\load\run_load_tests.ps1 all
.\tests\load\run_load_tests.ps1 normal
.\tests\load\run_load_tests.ps1 high
.\tests\load\run_load_tests.ps1 stress
.\tests\load\run_load_tests.ps1 spike
.\tests\load\run_load_tests.ps1 db-only
.\tests\load\run_load_tests.ps1 down
```

### Tùy chỉnh độ trễ Stub AI hoặc thời lượng
```bash
# Ví dụ: tăng độ trễ Stub LLM lên 120ms và chạy tải cao trong 90s
STUB_CHAT_LATENCY_MS=120 LOAD_RUN_TIME=90s ./tests/load/run_load_tests.sh high
```

### Mở giao diện Web UI của Locust (tùy chọn quan sát trực tiếp)
```bash
docker compose -f compose.yaml -f compose.load-test.yaml up -d --wait db stub-ai backend
docker compose -f compose.yaml -f compose.load-test.yaml run --rm --service-ports locust \
  -f /mnt/locust/locustfile.py --host http://backend:8000
# Truy cập http://127.0.0.1:8089
```

## 3. Chạy trực tiếp bằng Python trên máy local (tùy chọn)

```bash
# Cài đặt Locust vào virtualenv của backend
pip install -e "./backend[load]"
# hoặc: pip install -r ./tests/load/requirements.txt

# Terminal 1: bật Stub AI Server
python tests/load/stub_ai_server.py --port 11434 --embed-latency-ms 15 --chat-latency-ms 60

# Terminal 2: chạy Locust headless trỏ tới Waitress (http://127.0.0.1:8000)
LOAD_SCENARIO_NAME=normal_10vu LOCUST_JSON_SUMMARY=docs/test-results/load/normal_10vu_summary.json \
  locust --headless -f tests/load/locustfile.py --host http://127.0.0.1:8000 \
  -u 10 -r 2 -t 60s \
  --html docs/test-results/load/normal_10vu_report.html \
  --csv docs/test-results/load/normal_10vu --csv-full-history
```

## 4. Đầu ra báo cáo (Deliverables)

Sau mỗi lần chạy, toàn bộ kết quả đo thật được xuất trực tiếp từ Locust vào `SOA-BTL/docs/test-results/load/`:

- `<scenario>_report.html` — Báo cáo HTML trực quan từ Locust kèm biểu đồ RPS, Response Time (P50/P95), số lượng VU và tỷ lệ lỗi theo thời gian thực.
- `<scenario>_stats.csv` — Bảng thống kê thô từng endpoint (Request count, Failure count, Median/P50, Average, P90, P95, P99, RPS).
- `<scenario>_stats_history.csv` — Chuỗi thời gian (time-series) từng giây để vẽ biểu đồ bổ sung nếu cần.
- `<scenario>_failures.csv` & `<scenario>_exceptions.csv` — Chi tiết lỗi (nếu có).
- `<scenario>_summary.json` — Tóm tắt JSON thô có cấu trúc (tên kịch bản, thời gian bắt đầu/kết thúc, tổng thời lượng thực tế, RPS, P50/P90/P95/P99, error rate %, chi tiết từng endpoint).

## 5. Danh mục kịch bản chuẩn

| Kịch bản | Profile | Số VU | Spawn rate | Thời lượng | Mục tiêu |
| --- | --- | ---: | ---: | ---: | --- |
| `normal_10vu` | `full` | 10 VU | 2 VU/s | 60s | Đo baseline tải thường (P50/P90/P95, 0% lỗi) |
| `high_50vu` | `full` | 50 VU | 10 VU/s | 60s | Đo khả năng chịu tải cao đồng thời trên Waitress + PostgreSQL |
| `stress_100vu` | `full` | 100 VU | 20 VU/s | 60s | Tìm điểm bão hòa (saturation) và quan sát độ trễ/tỷ lệ lỗi |
| `spike_10_to_100vu` | `full` (`LOAD_SHAPE=spike`) | 10 → 100 → 10 VU | 5 / 30 / 20 VU/s | 80s | Kiểm tra khả năng chịu tăng đột biến và hồi phục sau tải đỉnh |
| `db_only_50vu` | `db_only` | 50 VU | 10 VU/s | 60s | Tách riêng hiệu năng tầng API + PostgreSQL không chịu độ trễ AI |
