# Báo cáo Kiểm thử Hiệu năng & Tải (Performance / Load Test — Tuần 15)

- **Ngày thực hiện:** 2026-12-15
- **Công cụ:** **Locust `2.48.0`** (headless mode, script tại [tests/performance/locustfile.py](../../tests/performance/locustfile.py))
- **Hệ thống đích (SUT):**
  - Backend: Docker container `student-assistant-backend` (`Python 3.13`, `Flask 3.1.3`, `waitress-serve --listen=0.0.0.0:8000 --threads=4`) tại `http://127.0.0.1:8000`
  - Database: Docker container `student-assistant-db` (`PostgreSQL 17` + `pgvector 0.8.7`) tại `127.0.0.1:5432`
- **Phạm vi Workload (không tốn quota AI ngoài):**
  - Vòng đời mỗi Virtual User (`StudyMateUser`, think time `0.2s – 0.8s`):
    - **Setup:** `POST /api/v1/client-sessions` → `PUT /api/v1/consents` (2 quyền) → `POST /api/v1/grade-goals`
    - **Steady-state weighted tasks:** `GET /api/v1/consents` (3), `GET /api/v1/documents` (3), `POST /api/v1/grade-goals/{id}/calculate` (3), `GET /api/v1/grade-goals` (2), `PUT /api/v1/consents` (1), `PATCH /api/v1/grade-goals/{id}` (1)
    - **Teardown:** `DELETE /api/v1/client-sessions/current` (thu hồi phiên sạch sau khi kết thúc)

---

## 1. Tổng hợp Kết quả Đo đạc (2 Kịch bản)

| Chỉ số | Kịch bản 1: Tải thường (**20 users / 20s**, ramp `5 u/s`) | Kịch bản 2: Tải cao (**50 users / 20s**, ramp `10 u/s`) | Thay đổi (20u → 50u) |
| --- | :---: | :---: | :---: |
| **Tổng số requests** | `824` | `1,914` | `+132.3%` |
| **Error rate** | **`0.00%`** (`0` fails) | **`0.00%`** (`0` fails) | Ổn định 100% |
| **Throughput (RPS)** | **`41.72 req/s`** | **`97.86 req/s`** | `2.35×` |
| **Latency Trung bình (Avg)** | `11 ms` | `20 ms` | `1.82×` |
| **Latency p50 (Median)** | **`8 ms`** | **`9 ms`** | `1.13×` |
| **Latency p95** | **`32 ms`** | **`75 ms`** | **`2.34×`** |
| **Latency p99** | `49 ms` | `170 ms` | **`3.47×`** |
| **Latency Max** | `69 ms` | `240 ms` | **`3.48×`** |

---

## 2. Chi tiết p50 / p95 theo từng Endpoint

### Kịch bản 1 — 20 Concurrent Users, 20 giây (`0.00%` lỗi)

| Method & Endpoint | # Reqs | Fails | Avg (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) | RPS |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `GET /api/v1/documents` | 169 | 0 | 7 | 7 | 13 | 17 | 17 | 8.56 |
| `POST /api/v1/grade-goals/{id}/calculate` | 166 | 0 | 8 | 7 | 16 | 22 | 69 | 8.40 |
| `GET /api/v1/consents` | 164 | 0 | 7 | 7 | 15 | 21 | 25 | 8.30 |
| `GET /api/v1/grade-goals` | 118 | 0 | 8 | 7 | 15 | 23 | 27 | 5.97 |
| `PUT /api/v1/consents` | 61 | 0 | 13 | 12 | 25 | 30 | 30 | 3.09 |
| `PATCH /api/v1/grade-goals/{id}` | 46 | 0 | 8 | 8 | 17 | 21 | 21 | 2.33 |
| `POST /api/v1/client-sessions [setup]` | 20 | 0 | 27 | 25 | 52 | 52 | 52 | 1.01 |
| `POST /api/v1/grade-goals [setup]` | 20 | 0 | 24 | 24 | 32 | 32 | 32 | 1.01 |
| `PUT /api/v1/consents [setup]` | 40 | 0 | 30 | 30 | 42 | 48 | 48 | 2.03 |
| `DELETE /api/v1/client-sessions/current [teardown]` | 20 | 0 | 39 | 43 | 57 | 57 | 57 | 1.01 |
| **Aggregated** | **824** | **0 (0.00%)** | **11** | **8** | **32** | **49** | **69** | **41.72** |

![Locust 20 Concurrent Users](./week15/03_locust_20u.png)

### Kịch bản 2 — 50 Concurrent Users, 20 giây (`0.00%` lỗi)

| Method & Endpoint | # Reqs | Fails | Avg (ms) | Med / p50 (ms) | Max (ms) | RPS |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| `GET /api/v1/documents` | 413 | 0 | 12 | 8 | 77 | 21.12 |
| `GET /api/v1/consents` | 388 | 0 | 11 | 8 | 94 | 19.84 |
| `POST /api/v1/grade-goals/{id}/calculate` | 382 | 0 | 11 | 7 | 101 | 19.53 |
| `GET /api/v1/grade-goals` | 255 | 0 | 9 | 7 | 75 | 13.04 |
| `PUT /api/v1/consents` | 118 | 0 | 21 | 14 | 105 | 6.03 |
| `PATCH /api/v1/grade-goals/{id}` | 108 | 0 | 15 | 9 | 96 | 5.52 |
| `POST /api/v1/client-sessions [setup]` | 50 | 0 | 72 | 37 | **240** | 2.56 |
| `POST /api/v1/grade-goals [setup]` | 50 | 0 | 59 | 59 | 80 | 2.56 |
| `PUT /api/v1/consents [setup]` | 100 | 0 | 71 | 67 | 116 | 5.11 |
| `DELETE /api/v1/client-sessions/current [teardown]` | 50 | 0 | 112 | **120** | **180** | 2.56 |
| **Aggregated** | **1,914** | **0 (0.00%)** | **20** | **9** *(p95: **75ms**, p99: **170ms**)* | **240** | **97.86** |

![Locust 50 Concurrent Users](./week15/04_locust_50u.png)

---

## 3. Phân tích Bottleneck thực tế & Giải pháp Cải tiến

### Bottleneck 1 (Đo được trực tiếp): Bão hòa hàng đợi trên Waitress 4 Threads (`backend/Dockerfile`)
- **Bằng chứng thực nghiệm:**
  - Trong [backend/Dockerfile](../../backend/Dockerfile#L21), backend chạy duy nhất 1 tiến trình WSGI với `waitress-serve --threads=4`.
  - Khi tăng tải từ `20` lên `50` concurrent users (`2.5×`), độ trễ đuôi (`p95`, `p99`) tăng mạnh do các request phải xếp hàng chờ 4 worker threads giải phóng:
    - Toàn hệ thống (`Aggregated`): `p95` tăng **2.34×** (`32 ms → 75 ms`), `p99` tăng **3.47×** (`49 ms → 170 ms`), `Max` tăng **3.48×** (`69 ms → 240 ms`).
    - `PUT /api/v1/consents`: `p95` tăng **2.56×** (`25 ms → 64 ms`).
    - `POST /api/v1/grade-goals/{id}/calculate`: `p95` tăng **2.25×** (`16 ms → 36 ms`), `p99` tăng **3.5×** (`22 ms → 77 ms`).
    - Burst `DELETE /api/v1/client-sessions/current` (50 user teardown cùng lúc): `p50` tăng **2.79×** (`43 ms → 120 ms`, max `180 ms`), và `POST /api/v1/client-sessions [setup]` chạm đỉnh `240 ms`.
- **Giải pháp cải tiến:**
  1. Chuyển sang **Gunicorn multi-worker** (`gunicorn -w 4 --threads 4 -b 0.0.0.0:8000 wsgi:app`) để vượt giới hạn Python GIL của 1 tiến trình và nâng tổng concurrency lên `16` luồng song song.
  2. Cấu hình connection pool của SQLAlchemy (`pool_size=10`, `max_overflow=20`) tương xứng với tổng số worker threads.

### Bottleneck 2 (Rủi ro nghẽn cổ chai nghiêm trọng khi bật tải AI): Blocking I/O khi gọi Gemini / Ollama
- **Bằng chứng kiến trúc:**
  - Các lời gọi HTTP tới Gemini/Ollama trong [integrations/gemini.py](../../backend/src/student_assistant/integrations/gemini.py) dùng `httpx` đồng bộ (`AI_REQUEST_TIMEOUT_SECONDS=30`, độ trễ thực tế mỗi lượt LLM `1.5s – 5s`).
  - Với chỉ `4` threads Waitress, **chỉ cần 4 sinh viên cùng lúc gửi câu hỏi RAG / Tóm tắt / Review Quiz là toàn bộ 4 threads bị giữ kín**, khiến các API nhẹ như `GET /consents`, `POST /grade-goals/{id}/calculate` bị treo chờ theo.
- **Giải pháp cải tiến:**
  1. Tách nhóm endpoint AI nặng (`POST /chat/sessions/{id}/messages`, `POST /documents/summarize`, `POST /quiz-reviews`, `POST /learning-analyses`) sang worker pool riêng (hoặc kiến trúc async ASGI như FastAPI/Quart + `httpx.AsyncClient` / hàng đợi Celery/RQ cho tác vụ đồng bộ PDF + embedding).
  2. Gắn middleware **Rate Limiting** (`Flask-Limiter` + Redis) khớp với đặc tả `429 RateLimitError` trong OpenAPI để bảo vệ worker pool và quota AI.

### Bottleneck 3 (Tăng trưởng dữ liệu dài hạn): Thiếu chỉ mục ANN (`HNSW` / `IVFFlat`) cho `pgvector`
- **Bằng chứng schema:**
  - Bảng `document_chunks` hiện khai báo cột `embedding` dạng `vector` không cố định chiều để linh hoạt đổi model (`1536` chiều Gemini / `768` chiều Ollama), do đó PostgreSQL chưa thể tạo chỉ mục `HNSW` hay `IVFFlat` và phải thực hiện **Sequential Scan** toàn bộ các chunk thuộc phiên/môn khi tính cosine distance (`<=>`).
  - Ở quy mô demo (< 1.000 chunks) độ trễ vẫn dưới `15 ms`, nhưng khi mở rộng lên hàng chục nghìn chunks/môn học, chi phí tìm kiếm tăng tuyến tính `O(N)`.
- **Giải pháp cải tiến:**
  1. Chốt chuẩn 1 model embedding (`gemini-embedding-001`, cố định `vector(1536)`) trong bản production.
  2. Tạo chỉ mục **HNSW** (`CREATE INDEX idx_chunks_embedding_hnsw ON document_chunks USING hnsw (embedding vector_cosine_ops)`) kết hợp composite index `(document_id, index_generation)` để giữ p95 tìm kiếm ngữ nghĩa dưới `30 ms` ở quy mô lớn.

---

## 4. Lệnh tái hiện
```powershell
cd SOA-BTL
# Đảm bảo Docker backend đang chạy tại http://127.0.0.1:8000
docker compose up -d

# Kịch bản 1: 20 users / 20s
.\backend\.venv\Scripts\locust.exe -f tests\performance\locustfile.py --headless `
  --host http://127.0.0.1:8000 -u 20 -r 5 -t 20s --only-summary

# Kịch bản 2: 50 users / 20s
.\backend\.venv\Scripts\locust.exe -f tests\performance\locustfile.py --headless `
  --host http://127.0.0.1:8000 -u 50 -r 10 -t 20s --only-summary
```
