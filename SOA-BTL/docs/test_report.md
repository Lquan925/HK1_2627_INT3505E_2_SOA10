# Báo cáo Kiểm thử Tích hợp (Integration & E2E Test Report)

- **Nhánh kiểm thử:** `Nam_branch`
- **Môi trường:** Docker Compose (`backend`: Python 3.13 + Flask + Waitress; `db`: `pgvector/pgvector:0.8.7-pg17-bookworm`; `tests`: `student-assistant-tests` qua `compose.yaml` + `compose.database-tests.yaml`)
- **Dữ liệu fixture:** Nạp idempotent từ [`scripts/seed_integration.py`](../scripts/seed_integration.py) gồm 2 phiên (`session_a` có consent 2 môn `INT3306`, `INT2203`; `session_b` không cấp consent), 2 tài liệu `INDEXED` + 4 `document_chunks` (vector 8 chiều) và 1 `grade_goals`.
- **Cơ chế cô lập DB & Mock AI:**
  - Bộ test chạy trên PostgreSQL + pgvector thật trong schema tạm (`e2e_test_*` / `db_test_*`), chạy migration Alembic `0001_initial`, và `DROP SCHEMA ... CASCADE` sau khi xong — không ảnh hưởng dữ liệu ứng dụng.
  - Adapter AI (`MockDocumentAIAdapter` và mock hooks trong `integrations/`) giả lập embedding 8 chiều và tóm tắt có trích dẫn hợp lệ; kiểm tra quyền và lưu trữ dùng `DBDocumentAuthAdapter` và `DBDocumentChatAdapter` truy vấn PostgreSQL thật.

---

## 1. Tổng hợp kết quả `pytest`

| Bộ kiểm thử | Tổng số | Pass | Fail | Thời gian | Log bằng chứng |
| --- | ---: | ---: | ---: | ---: | --- |
| `tests/unit` + `tests/integration` (có sẵn) | 40 | **40** | 0 | 1.89s | [`evidence/pytest-unit-integration.log`](evidence/pytest-unit-integration.log) |
| `tests/e2e` (bộ tích hợp 4 luồng mới) | 14 | **4** | **10** | — | [`evidence/pytest-e2e.log`](evidence/pytest-e2e.log) |
| **Tổng cộng** | **54** | **44** | **10** | — | — |

---

## 2. Chi tiết từng Test Case trong `tests/e2e/`

### 2.1. Các ca PASS (`4 / 14`)

| File / Test Case | Kết quả | Ý nghĩa kiểm chứng |
| --- | --- | --- |
| `test_documents_flow.py::test_sync_without_consent_returns_403` | **PASS** | Chặn `session_b` (chưa cấp consent) khi gọi `POST /api/v1/documents/sync` với mã `403 DOCUMENT_ACCESS_DENIED`. |
| `test_documents_flow.py::test_sync_creates_then_updates_existing_document` | **PASS** | `session_a` đồng bộ tài liệu mới trả `201`, đồng bộ lại cùng `external_doc_id` trả `200` (upsert idempotent), lập chỉ mục `INDEXED` + lưu vector pgvector. |
| `test_documents_flow.py::test_list_search_chunk_detail_and_summarize_flow` | **PASS** | Kiểm chứng trọn luồng `GET /documents` $\rightarrow$ `GET /documents/search` (pgvector cosine + keyword hit) $\rightarrow$ `GET /documents/{id}/chunks/{chunk_id}` $\rightarrow$ `POST /documents/summarize` kèm lưu `chat_messages`, `message_documents`, `chat_citations` vào PostgreSQL. |
| `test_auth_consent.py::test_session_isolation_blocks_session_b_from_session_a_resources` | **PASS** | Xác minh `session_b` bị chặn (`404` / `403`) khi truy cập chunk và search tài liệu của `session_a`. *(Lưu ý: phần kiểm tra `PATCH /api/v1/grade-goals/{id}` trong ca này hiện nhận `404` do route Grade Planning chưa triển khai).* |

### 2.2. Các ca FAIL (`10 / 14`) và nguyên nhân

Tất cả 10 ca fail đều trả `404 NOT FOUND` do mã nguồn các module tương ứng chưa được merge/triển khai route trên `Nam_branch` (chi tiết xem [`api_contract_audit.md`](api_contract_audit.md)):

| File / Test Case | Status thực tế / Kỳ vọng | Nguyên nhân |
| --- | --- | --- |
| `test_auth_consent.py::test_missing_session_token_returns_401` | `404` / `401` | Route `GET /api/v1/consents` chưa triển khai (`modules/auth/api.py` là Blueprint trống); ngoài ra `auth_bp` đang gắn prefix `/api/v1/auth` thay vì `/api/v1`. |
| `test_auth_consent.py::test_create_session_and_grant_then_revoke_consent` | `404` / `201` | Route `POST /api/v1/client-sessions` và `PUT/GET /api/v1/consents` chưa triển khai + lệch prefix `/api/v1/auth`. |
| `test_auth_consent.py::test_revoke_current_session_invalidates_token` | `404` / `201` | Route `POST /api/v1/client-sessions` và `DELETE /api/v1/client-sessions/current` chưa triển khai. |
| `test_chat_rag_flow.py::test_general_chat_session_and_message_history` | `404` / `201` | Các route `/api/v1/chat/sessions` và `/messages` chưa triển khai (`modules/chat/api.py` là Blueprint trống). |
| `test_chat_rag_flow.py::test_course_context_rag_returns_citations_and_persists_history` | `404` / `201` | Chưa có route Chat và chưa nối LLM/Embedding integration trong `integrations/`. |
| `test_chat_rag_flow.py::test_out_of_scope_question_marks_insufficient_context_or_external_knowledge` | `404` / `201` | Chưa có route Chat RAG. |
| `test_grade_planning_flow.py::test_create_get_and_patch_grade_goal_persists_in_db` | `404` / `201` | Các route `/api/v1/grade-goals` chưa triển khai (`modules/grade_planning/api.py` là Blueprint trống); ngoài ra `grade_planning_bp` đang gắn prefix `/api/v1/grade-planning` thay vì `/api/v1`. |
| `test_grade_planning_flow.py::test_create_grade_goal_rejects_target_above_max_scale` | `404` / `400` or `422` | Chưa có route `POST /api/v1/grade-goals`. |
| `test_grade_planning_flow.py::test_calculate_grade_rejects_invalid_weights_and_missing_completed_score` | `404` / `422` | Chưa có route `POST /api/v1/grade-goals/{goal_id}/calculate`. |
| `test_grade_planning_flow.py::test_calculate_grade_detects_infeasible_goal` | `404` / `200` | Chưa có route `POST /api/v1/grade-goals/{goal_id}/calculate`. |

> **Lưu ý vận hành thực tế ngoài test:** Do [`factory.py`](../backend/src/student_assistant/factory.py) chưa cấu hình adapter production cho `DOCUMENT_AUTH`, `DOCUMENT_AI`, `DOCUMENT_CHAT`, khi gọi trực tiếp HTTP server (`http://localhost:8000`) với header `X-Session-Token`, các endpoint `documents` sẽ trả `503 DOCUMENT_DEPENDENCY_UNAVAILABLE` cho đến khi các adapter thật được nối vào app.

---

## 3. Hướng dẫn chạy lại kiểm thử & Postman Collection

### 3.1. Khởi động DB và build image test (chạy tại thư mục `SOA-BTL`)

```powershell
docker compose up -d db backend
docker compose exec backend python -m flask --app wsgi:app db upgrade
docker compose build tests
```

### 3.2. Nạp seed tích hợp (idempotent)

```powershell
docker compose cp scripts/seed_integration.py backend:/tmp/seed_integration.py
docker compose exec backend python /tmp/seed_integration.py
```

### 3.3. Chạy `pytest` trong Docker

```powershell
# 1) Chạy bộ unit + integration có sẵn (40 tests)
docker compose -f compose.yaml -f compose.database-tests.yaml run --rm tests python -m pytest tests/unit tests/integration -v -p no:cacheprovider --basetemp=/tmp/student-assistant-tests

# 2) Chạy bộ E2E tích hợp 4 luồng (cần mount scripts/ để đọc seed_integration.py)
docker compose -f compose.yaml -f compose.database-tests.yaml run --rm -v "${PWD}\scripts:/app/scripts:ro" tests python -m pytest tests/e2e -v -p no:cacheprovider --basetemp=/tmp/student-assistant-tests
```

*(Trên Linux/macOS, thay `${PWD}\scripts` bằng `$(pwd)/scripts`).*

### 3.4. Chạy Postman Collection

Import tệp [`tests/postman/ai_student_assistant.postman_collection.json`](../tests/postman/ai_student_assistant.postman_collection.json) vào Postman, giữ mặc định `base_url = http://localhost:8000`, và chạy theo 4 thư mục tương ứng (xem chi tiết tại [`handover_demo_guide.md`](handover_demo_guide.md)).
