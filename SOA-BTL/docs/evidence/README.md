# Bằng chứng Kiểm thử (`docs/evidence/`)

Thư mục này lưu giữ log chạy lệnh và ảnh chụp màn hình phục vụ báo cáo (`docs/test_report.md`) và slide thuyết trình.

## 1. Tệp log đã lưu sẵn

| Tệp | Nội dung | Trạng thái ghi nhận |
| --- | --- | --- |
| [`pytest-unit-integration.log`](pytest-unit-integration.log) | Kết quả chạy `tests/unit` và `tests/integration` trên PostgreSQL test schema | `40 passed in 1.89s` |
| [`pytest-e2e.log`](pytest-e2e.log) | Kết quả chạy `tests/e2e` trên nhánh `Nam_branch` (4 luồng Auth, Documents, Chat, GradePlanning) | `4 passed, 10 failed` (10 ca `404` do route chưa merge) |

## 2. Danh sách ảnh chụp màn hình cần bổ sung khi hoàn thiện/demo

Khi chụp màn hình, đặt tên tệp đúng quy ước bên dưới và lưu trực tiếp vào `docs/evidence/`:

1. **`docker-seed-idempotent.png`**
   - Terminal chạy `docker compose ps` (cả `backend` và `db` đều `healthy`) và chạy `seed_integration.py` 2 lần liên tiếp (Lần 1: `44 new records inserted`, Lần 2: `0 new records inserted`).
2. **`pytest-unit-integration-pass.png`**
   - Terminal hiển thị kết quả `40 passed` của bộ `tests/unit` + `tests/integration`.
3. **`pytest-e2e-results.png`**
   - Terminal hiển thị kết quả `pytest tests/e2e -v` (chụp bản hiện tại ghi nhận `4 passed, 10 failed` và chụp lại bản `14 passed` sau khi nhóm merge code đủ endpoint).
4. **`swagger-openapi-docs.png`**
   - Trình duyệt mở `http://localhost:8000/docs/` hiển thị danh sách endpoint OpenAPI v2.0.0.
5. **`postman-documents-consent-403.png`**
   - Postman gửi `POST /api/v1/documents/sync` bằng `{{session_b_token}}` (chưa cấp consent) và nhận `403 DOCUMENT_ACCESS_DENIED`.
6. **`postman-documents-search-summarize.png`**
   - Postman chạy `GET /api/v1/documents/search` hoặc `POST /api/v1/documents/summarize` bằng `{{session_a_token}}` (sau khi nối adapter thật), hiển thị `200 OK` kèm `citations`.
7. **`postman-chat-rag-and-grade-goal.png`**
   - Postman demo tạo phiên Chat RAG (`citations` / `INSUFFICIENT_CONTEXT`) và tính điểm `POST /api/v1/grade-goals/{goal_id}/calculate` sau khi nhóm merge đầy đủ route.
