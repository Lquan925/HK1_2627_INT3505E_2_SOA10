# Báo cáo Kiểm thử Tự động & Độ phủ Mã nguồn (Test Report — Tuần 15)

- **Ngày thực hiện:** 2026-12-15
- **Phiên bản mã nguồn:** `d9d8320` (nhánh `main` / `Nam_branch`, tương ứng Release `v1.0.0`)
- **Môi trường kiểm thử:**
  - Backend: Python `3.14.6`, `pytest 9.2.0`, `pytest-cov 7.1.0`, SQLite in-memory & **PostgreSQL 17 + `pgvector 0.8.7`** (Docker container `127.0.0.1:5432`)
  - Chrome Extension: Node.js `node --test` (Manifest V3 unit tests)

---

## 1. Tổng quan Kết quả Kiểm thử (100% PASS)

| Bộ kiểm thử | Phạm vi / Cơ sở dữ liệu | Số ca chạy | Đạt (PASS) | Lỗi (FAIL) | Bỏ qua (SKIP) | Thời gian |
| --- | --- | :---: | :---: | :---: | :---: | :---: |
| **Backend Full Suite** (`tests/unit` + `tests/integration` + `tests/e2e`) | SQLite + PostgreSQL 17 / `pgvector 0.8.7` thật (schema cô lập + Alembic `0001_initial`) | **813** | **813** | **0** | **0** | `72.33s` |
| **Chrome Extension Unit Tests** (`node --test`) | `api-client`, `service-worker`, `portal`, `pdf-download`, `file-permissions`, `chat-model`, `features` | **67** | **67** | **0** | **0** | `0.25s` |
| **Tổng cộng** | Toàn bộ hệ thống Backend + Extension | **880** | **880** | **0** | **0** | **`72.58s`** |

### Lệnh tái hiện trực tiếp
```powershell
# 1. Backend Full Suite + Coverage trên PostgreSQL thật
cd SOA-BTL/backend
$env:TEST_DATABASE_URL="postgresql+psycopg://ai_student_assistant:student_assistant_local@127.0.0.1:5432/ai_student_assistant"
.\.venv\Scripts\python.exe -m pytest -q --cov=student_assistant --cov-report=term-missing

# 2. Chrome Extension Unit Tests
cd SOA-BTL/extension
node --test
```

---

## 2. Báo cáo Độ phủ Mã nguồn Backend (`pytest --cov=student_assistant`)

- **Tổng số dòng lệnh (Statements):** `3,473`
- **Đã phủ (Covered):** `3,060`
- **Chưa phủ (Missed):** `413`
- **Độ phủ tổng thể (Total Statement Coverage):** **`88%`**

### Độ phủ chi tiết theo từng module / thành phần

| Nhóm / Module | File tiêu biểu | Stmts | Miss | Coverage | Đánh giá |
| --- | --- | :---: | :---: | :---: | --- |
| **Core App & API Bootstrap** | `factory.py`, `config.py`, `api/__init__.py`, `api/docs.py`, `errors.py` | 126 | 1 | **99.2%** | Phủ gần như tuyệt đối |
| **Shared Auth & JWT HS256** | `shared/auth.py` (94%), `shared/jwt.py` (93%), `shared/validation.py` (86%) | 204 | 16 | **92.2%** | Phủ đầy đủ ký/xác minh HS256, `alg:none`, non-ASCII, thu hồi tức thì |
| **Auth & Consents** | `modules/auth/api.py` (100%), `models.py` (100%), `repository.py` (97%), `schemas.py` (97%), `service.py` (89%) | 184 | 8 | **95.7%** | Phủ tốt luồng cấp/thu hồi phiên, Bearer JWT refresh & consent |
| **Chat & RAG** | `modules/chat/api.py` (100%), `service.py` (98%), `rag.py` (95%), `repository.py` (100%), `summary_adapter.py` (75%) | 407 | 19 | **95.3%** | Phủ mạnh luồng `GENERAL`, `COURSE_CONTEXT`, citation & hậu kiểm |
| **Documents & pgvector** | `service.py` (97%), `vector_repository.py` (100%), `api.py` (84%), `summary.py` (87%), `schemas.py` (70%), `extraction.py` (33%) | 580 | 96 | **83.4%** | Logic đồng bộ/vector/tóm tắt phủ cao; nhánh lỗi binary PDF ở `extraction.py` còn thấp |
| **Grade Planning (UC08–09)** | `api.py` (100%), `models.py` (100%), `repository.py` (100%), `service.py` (92%), `schemas.py` (80%) | 278 | 29 | **89.6%** | Phủ đầy đủ công thức `Decimal`, tổng trọng số ≠ 100 và mục tiêu bất khả thi |
| **Quiz Review & Comments (UC06–07)** | `quiz_review/` (`models` 100%, `api` 90%, `service` 79%, `schemas` 69%), `comments/` (`service` 80%, `schemas` 88%) | 455 | 92 | **79.8%** | Phủ đủ luồng chính, rubric thiếu (`QUALITATIVE_ONLY`) & lệch điểm |
| **Recommendations (UC10)** | `recommendations/` (`models` 100%, `api` 87%, `repository` 85%, `schemas` 67%, `service` 60%) | 396 | 109 | **72.5%** | Phủ đủ luồng E2E/unit chính; còn nhiều nhánh kết hợp dữ liệu phụ chưa phủ hết |
| **AI & Portal Integrations** | `embeddings.py` (99%), `llm.py` (96%), `gemini.py` (89%), `ollama.py` (81%), `local_demo.py` (100%), `portal.py` (100%) | 585 | 35 | **94.0%** | Phủ rất cao adapter AI, retry & xử lý lỗi chuẩn hóa |

---

## 3. Phân tích các phần chưa được kiểm thử tự động (Test Gaps & Limitations)

1. **Tương tác DOM thật trên UET / Canvas Portal**:
   - Bộ test Extension (`67` tests) kiểm thử bằng fixture HTML mô phỏng (`tests/fixtures/portal-course.html`) và mock `chrome.*` APIs, chưa chạy trình duyệt Chrome thật (Playwright/Puppeteer) đăng nhập tài khoản sinh viên thật trên cổng đào tạo của trường.
   - Nếu cấu trúc DOM hoặc URL attachment của Canvas/Portal thay đổi, bộ trích xuất `portal-extractor.js` cần được kiểm tra thủ công hoặc bổ sung browser E2E test.
2. **Tải thực tế trên nhà cung cấp AI ngoài (Gemini API / Ollama)**:
   - Trong `813` test tự động, tầng gọi HTTP tới Gemini/Ollama được giả lập (fake transport) để đảm bảo test chạy nhanh, tất định và không tiêu tốn quota/chi phí API.
   - Luồng gọi **Gemini API thật** (`gemini-3.5-flash-lite` + `gemini-embedding-001`) đã được xác minh thủ công qua Postman & Extension (xem [docs/test-results/README.md](README.md)), nhưng chưa chạy load test trực tiếp lên Gemini API để tránh vượt hạn mức rate limit (`429`).
3. **Các nhánh ngoại lệ file PDF và tổ hợp validation ít gặp**:
   - `modules/documents/extraction.py` mới đạt `33%` coverage: chưa có bộ test fuzzing cho các file PDF hỏng cấu trúc, PDF mã hóa mật khẩu, PDF ảnh scan không có text layer hoặc file lớn sát ngưỡng `8 MiB`.
   - `modules/recommendations/service.py` (`60%`) và một số nhánh validation âm tính ở `quiz_review/schemas.py` (`69%`), `recommendations/schemas.py` (`67%`) cần bổ sung thêm unit test cho các kịch bản kết hợp nhiều nguồn evidence/Portal.
4. **Hạ tầng Rate Limiting & CI/CD tự động**:
   - OpenAPI đã đặc tả mã lỗi `429 RateLimitError`, nhưng backend chưa gắn middleware rate limiter nên chưa có test xác minh ngưỡng chặn `429`.

---

## 4. Ảnh chụp Bằng chứng Kiểm thử (Tuần 15)

### 4.1. Backend Full Suite & Test Coverage (`813 passed in 72.33s`, `88%`)
![Backend Pytest Coverage](./week15/01_pytest_coverage.png)

### 4.2. Chrome Extension Unit Tests (`67 pass, 0 fail, 247.3ms`)
![Extension Unit Tests](./week15/02_extension_tests.png)

---

## 5. Liên kết bằng chứng liên quan
- **Kết quả kiểm thử hiệu năng & tải (Locust p50/p95 & Bottleneck):** [performance-evidence.md](performance-evidence.md)
- **Kịch bản Load Test (Locust):** [tests/performance/locustfile.py](../../tests/performance/locustfile.py)
- **Ảnh chụp bằng chứng kiểm thử & Postman chạy Gemini thật:** [docs/test-results/README.md](README.md)
