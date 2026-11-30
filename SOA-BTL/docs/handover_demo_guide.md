# Hướng dẫn Bàn giao Kiểm thử Tích hợp, Hợp đồng API & Kịch bản Demo

Tài liệu này dùng để bàn giao phần **Seed dữ liệu, Kiểm thử tích hợp (`pytest` + Postman) và Đối chiếu hợp đồng OpenAPI** trên nhánh `Nam_branch` cho các thành viên nhóm và giảng viên đánh giá.

---

## 1. Thành phần đã bàn giao

| Thành phần | Đường dẫn | Mục đích |
| --- | --- | --- |
| Script seed tích hợp | [`scripts/seed_integration.py`](../scripts/seed_integration.py) | Nạp idempotent 2 phiên (`session_a`, `session_b`), 2 môn (`INT3306`, `INT2203`), tài liệu `INDEXED` + vector chunk và 1 `grade_goal`. |
| Bộ test tích hợp E2E | [`backend/tests/e2e/`](../backend/tests/e2e/) | Kiểm thử xuyên qua API $\rightarrow$ Service $\rightarrow$ Repository $\rightarrow$ PostgreSQL/pgvector thật (kèm mock AI). |
| Postman Collection | [`tests/postman/ai_student_assistant.postman_collection.json`](../tests/postman/ai_student_assistant.postman_collection.json) | 24 request chia 4 luồng theo chuẩn OpenAPI v2.0.0 dùng chạy demo trực quan. |
| Đối chiếu OpenAPI | [`docs/api_contract_audit.md`](api_contract_audit.md) | Ma trận trạng thái 22 endpoint và các điểm lệch cần sửa trước khi chốt bản cuối. |
| Báo cáo kiểm thử | [`docs/test_report.md`](test_report.md) | Tổng hợp kết quả `40/40` test nền + `4/14` test E2E hiện hành và nguyên nhân các ca `404`. |
| Bằng chứng chạy test | [`docs/evidence/`](evidence/) | Chứa log chạy `pytest` thực tế và hướng dẫn chụp ảnh minh chứng. |

---

## 2. Checklist cần hoàn thiện khi ghép nhánh vào `main`

Trước khi chạy nghiệm thu cuối cùng và quay/trình bày demo, nhóm cần hoàn tất các đầu việc sau (tham chiếu [`api_contract_audit.md`](api_contract_audit.md)):

- [ ] **Chuẩn hóa `url_prefix` trong [`backend/src/student_assistant/api/__init__.py`](../backend/src/student_assistant/api/__init__.py)** để khớp OpenAPI:
  - `auth_bp`: đổi từ `/api/v1/auth` sang `/api/v1` (cho `/client-sessions`, `/client-sessions/current`, `/consents`).
  - `grade_planning_bp`: đổi từ `/api/v1/grade-planning` sang `/api/v1` (cho `/grade-goals`, `/grade-goals/{goal_id}`, `/calculate`).
  - `recommendations_bp`: đổi từ `/api/v1/recommendations` sang `/api/v1` (cho `/learning-analyses`, `/learning-analyses/{analysis_id}`).
  - `comments_bp`: đổi sang `/api/v1/quiz-reviews` hoặc gắn route `POST /quiz-reviews/{review_id}/comment-suggestions` đúng đường dẫn OpenAPI.
- [ ] **Merge mã nguồn các route còn thiếu (`17/22` endpoint):** `auth`, `chat`, `grade_planning`, `quiz_review`, `comments`, `recommendations`.
- [ ] **Nối adapter runtime trong [`backend/src/student_assistant/factory.py`](../backend/src/student_assistant/factory.py):** cấu hình `DOCUMENT_AUTH`, `DOCUMENT_AI`, `DOCUMENT_CHAT` và triển khai `integrations/llm.py`, `integrations/embeddings.py` để HTTP server không trả `503 DOCUMENT_DEPENDENCY_UNAVAILABLE`.
- [ ] **Bổ sung global JSON error handler tại [`backend/src/student_assistant/errors.py`](../backend/src/student_assistant/errors.py)** cho `404`/`405`/`500` theo schema `ErrorResponse` (`error_code`, `message`).
- [ ] **(Nếu demo upload PDF)** Thêm `pypdf` vào [`backend/pyproject.toml`](../backend/pyproject.toml) và rebuild image `backend`.
- [ ] **Chạy lại toàn bộ `pytest`** sau khi merge để cập nhật số ca `PASS` từ `4/14` lên `14/14` và lưu log/ảnh mới vào `docs/evidence/`.

---

## 3. Hướng dẫn import & chạy Postman Collection

1. Mở Postman $\rightarrow$ **Import** $\rightarrow$ chọn [`tests/postman/ai_student_assistant.postman_collection.json`](../tests/postman/ai_student_assistant.postman_collection.json).
2. Kiểm tra tab **Variables** của Collection:
   - `base_url`: `http://localhost:8000` (hoặc đổi theo `API_PORT` trong `.env`).
   - `session_a_token`: `integration-test-token-session-a` (đã có sẵn consent `INT3306`, `INT2203` sau khi seed).
   - `session_b_token`: `integration-test-token-session-b` (chưa cấp consent).
   - `int3306_doc_id`: `e02fa3d8-c10f-5c3b-a2f7-4daeb87b8724`
   - `int3306_chunk_id`: `dea244e1-ec07-53f6-8a68-6c0d70f7b517`
   - `grade_goal_id`: `f30d8a4c-9696-55f8-9b41-e830491164f0`
3. Khi chạy thư mục **1. Auth & Consents**, request `POST /client-sessions` có sẵn script tự động lưu `session_token` vào biến collection để các request `PUT /consents`, `GET /consents`, `DELETE /client-sessions/current` dùng ngay.
4. Tương tự, `POST /chat/sessions` tự lưu `chat_session_id` và `POST /grade-goals` tự lưu `created_grade_goal_id`.

---

## 4. Kịch bản Demo 5 phút (từng bước)

### Bước 1: Khởi động hệ thống & nạp dữ liệu seed idempotent (1 phút)

```powershell
cd SOA-BTL
docker compose up --build -d
docker compose exec backend python -m flask --app wsgi:app db upgrade
docker compose cp scripts/seed_integration.py backend:/tmp/seed_integration.py
docker compose exec backend python /tmp/seed_integration.py
# Chạy lại lần 2 để chứng minh idempotent (0 new records inserted)
docker compose exec backend python /tmp/seed_integration.py
```

- Mở Swagger UI tại `http://localhost:8000/docs/` để giới thiệu hợp đồng OpenAPI 22 endpoint.

### Bước 2: Demo Phiên ẩn danh, Consent & Cô lập phiên (1 phút)

Trên Postman (thư mục **1. Auth & Consents**):
1. Gọi `GET /api/v1/consents` không gửi `X-Session-Token` $\rightarrow$ chứng minh bị chặn `401`.
2. Gọi `POST /api/v1/client-sessions` $\rightarrow$ nhận `201` + `session_token` ẩn danh.
3. Gọi `PUT /api/v1/consents` cấp quyền `COURSE_DOCUMENTS` / `KNOWLEDGE_QA` cho `INT3306` $\rightarrow$ `200`.
4. Dùng `{{session_b_token}}` gọi vào chunk của `session_a` (`GET /api/v1/documents/{{int3306_doc_id}}/chunks/{{int3306_chunk_id}}`) $\rightarrow$ bị chặn `403`/`404` (cô lập phiên).

### Bước 3: Demo Sync Tài liệu $\rightarrow$ Search $\rightarrow$ Chat RAG có trích dẫn (1.5 phút)

Trên Postman (thư mục **2. Documents Flow** và **3. Chat & RAG Flow**):
1. Dùng `{{session_b_token}}` gọi `POST /api/v1/documents/sync` $\rightarrow$ bị chặn `403 DOCUMENT_ACCESS_DENIED`.
2. Dùng `{{session_a_token}}` gọi `POST /api/v1/documents/sync` $\rightarrow$ `201`, sau đó gọi `GET /api/v1/documents/search?query=SOA&course_id=INT3306&document_id={{int3306_doc_id}}` $\rightarrow$ `200` trả về chunk và `relevance_score`.
3. Tạo phiên `COURSE_CONTEXT` (`POST /api/v1/chat/sessions`) $\rightarrow$ gửi câu hỏi SOA $\rightarrow$ trả lời kèm `citations`; thử câu hỏi ngoài tài liệu $\rightarrow$ đánh dấu `INSUFFICIENT_CONTEXT` hoặc `has_external_knowledge=true`.

### Bước 4: Demo Mục tiêu & Tính điểm (0.5 phút)

Trên Postman (thư mục **4. Grade Planning Flow**):
1. Gọi `GET /api/v1/grade-goals?course_id=INT3306` thấy mục tiêu `8.5 / 10` từ seed.
2. Gọi `POST /api/v1/grade-goals/{{grade_goal_id}}/calculate` với bài đã làm `4.0/10` (trọng số 60%) $\rightarrow$ trả `200`, `is_feasible: false` (mục tiêu bất khả thi).

### Bước 5: Chạy bộ kiểm thử tự động `pytest` trên PostgreSQL thật (1 phút)

```powershell
docker compose -f compose.yaml -f compose.database-tests.yaml run --rm tests python -m pytest tests/unit tests/integration -v -p no:cacheprovider --basetemp=/tmp/student-assistant-tests
docker compose -f compose.yaml -f compose.database-tests.yaml run --rm -v "${PWD}\scripts:/app/scripts:ro" tests python -m pytest tests/e2e -v -p no:cacheprovider --basetemp=/tmp/student-assistant-tests
```

- Cho giảng viên thấy rõ kết quả kiểm thử xuyên suốt từ API xuống PostgreSQL + pgvector thật trong schema cô lập.
