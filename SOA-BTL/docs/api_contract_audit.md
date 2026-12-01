# Đối chiếu Implementation – OpenAPI & Rà soát Hợp đồng API (`Nam_branch`)

- **Phạm vi đối chiếu:** Đặc tả OpenAPI `2.0.0` tại `backend/openapi/openapi_modular/openapi_modular/openapi.yaml` (server prefix `/api/v1`) so với mã nguồn Flask sau khi merge `origin/main` vào `Nam_branch` (bao gồm bản sửa prefix `grade_planning` ở commit `f4f96e5`).
- **Phương pháp kiểm tra:** Kiểm tra [`api/__init__.py`](../backend/src/student_assistant/api/__init__.py), [`factory.py`](../backend/src/student_assistant/factory.py), các Blueprint trong `modules/*/api.py`, chạy `flask routes` trong Docker, chạy bộ kiểm thử `tests/unit`, `tests/e2e`, và kiểm thử thủ công qua Postman.

---

## 1. Tóm tắt nhanh hiện trạng sau merge `main`

| Chỉ số | Giá trị | Ghi chú |
| --- | --- | --- |
| Tổng endpoint trong OpenAPI | **22** | 7 tag nghiệp vụ (`ClientSessions`, `Consents`, `Documents`, `Chat`, `QuizReviews`, `GradePlanning`, `Recommendations`) |
| `Implemented` (khớp URL OpenAPI) | **17 / 22** | `ClientSessions` (2), `Consents` (2), `Chat` (4), `Documents` (5), `GradePlanning` (4) |
| `Implemented (Lệch URL Prefix)` | **0 / 22** | Lỗi prefix của `GradePlanning` đã được khắc phục ở commit `f4f96e5` |
| `Missing / 404` | **5 / 22** | `QuizReviews` (2), `Comments` (1), `Recommendations` (2) |
| Route tài liệu / hệ thống | **4** | `/docs/`, `/docs/<path>`, `/openapi/<filename>`, `/static/<filename>` |

---

## 2. Bảng đối chiếu chi tiết từng Endpoint

### 2.1. Nhóm Auth & Consents (`client-sessions.yaml`, `consents.yaml`)

| Endpoint (Method + Path) | Trạng thái trên `Nam_branch` | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú kiểm chứng |
| --- | --- | --- | --- |
| `POST /api/v1/client-sessions` | `Implemented` | **Khớp**: `201`, `security: []`, trả `client_session_id`, `session_token`, `expires_at` | Đã tách `sessions_bp` gắn tại `/api/v1/client-sessions`. Pass trong `test_auth_consent.py`. |
| `DELETE /api/v1/client-sessions/current` | `Implemented` | **Khớp**: `204`, bắt buộc `X-Session-Token`, token cũ sau thu hồi trả `401` | Pass trong `test_auth_consent.py::test_revoke_current_session_invalidates_token`. |
| `GET /api/v1/consents` | `Implemented` | **Khớp**: `200 DataConsent[]`, thiếu token trả `401` | Đã tách `consents_bp` gắn tại `/api/v1/consents`. Pass trong `test_auth_consent.py`. |
| `PUT /api/v1/consents` | `Implemented` | **Khớp**: `200 DataConsent`, cấp & thu hồi consent đúng chuẩn `SELECTED_COURSES` / `ALL_AUTHORIZED_COURSES` | Pass trong `test_auth_consent.py::test_create_session_and_grant_then_revoke_consent`. |

### 2.2. Nhóm Documents (`documents.yaml`)

> **Lưu ý runtime:** [`factory.py`](../backend/src/student_assistant/factory.py) đã cấu hình mặc định `DOCUMENT_AUTH = DocumentAuthAdapter()` và `DOCUMENT_AI = DocumentAIAdapter()` (dùng `integrations/llm.py` và `integrations/embeddings.py` hỗ trợ OpenAI / Ollama). Tuy nhiên `DocumentAuthAdapter` gọi `require_portal_access()` đọc `PORTAL_ACCESS` ([`integrations/portal.py`](../backend/src/student_assistant/integrations/portal.py)) — hiện chưa có verifier mặc định nên các endpoint cần kiểm tra quyền Portal thời gian thực sẽ trả `503` nếu chưa cấu hình `PORTAL_ACCESS` hoặc provider AI. Riêng `GET /api/v1/documents` đã xác minh chạy `200 OK` trực tiếp trên Postman.

| Endpoint (Method + Path) | Trạng thái trên `Nam_branch` | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú chênh lệch / Phụ thuộc |
| --- | --- | --- | --- |
| `POST /api/v1/documents/sync` | `Implemented` | **Khớp cao**: `201` / `200`, `400`, `401`, `403`, `422`, `503`; kiểm tra `X-Session-Token` | Hỗ trợ JSON và `multipart/form-data`. Trả `413 DOCUMENT_TOO_LARGE` (> 8 MiB, chưa khai báo `413` trong OpenAPI); upload `.pdf` trả `503 PDF_READER_UNAVAILABLE` do thiếu `pypdf` trong `pyproject.toml`. |
| `GET /api/v1/documents` | `Implemented` | **Khớp cao**: `200 DocumentMetadata[]`, `400`, `401`; kiểm tra `X-Session-Token` | Lọc theo consent nên khi chưa cấp quyền trả `200 []` thay vì `403`. Đã xác minh `200 OK` qua Postman. |
| `GET /api/v1/documents/search` | `Implemented` | **Khớp**: `200 SearchResultItem[]`, `400`, `401`, `403`, `422`; kiểm tra `X-Session-Token` | Pass với PostgreSQL + pgvector trong `test_documents_flow.py`. |
| `GET /api/v1/documents/{document_id}/chunks/{chunk_id}` | `Implemented` | **Khớp**: `200 DocumentChunkDetail`, `401`, `403`, `404`; kiểm tra `X-Session-Token` | Chặn truy cập chéo phiên (`session_b` nhận `404`). |
| `POST /api/v1/documents/summarize` | `Implemented` | **Khớp cao**: `200 SummarizeResponse`, `400`, `401`, `403`, `409`, `422`, `503` | Khi `document_id` không tồn tại hoặc thuộc phiên khác đều trả `403 DOCUMENT_ACCESS_DENIED` thay vì `404`. Phụ thuộc `DOCUMENT_CHAT` adapter. |

### 2.3. Nhóm Chat / RAG (`chat.yaml`)

> **Lưu ý runtime:** [`factory.py`](../backend/src/student_assistant/factory.py) đã gắn `CHAT_AUTH = ChatAuthAdapter()`. Tương tự `Documents`, các thao tác cần Portal (`COURSE_CONTEXT`) yêu cầu `PORTAL_ACCESS`, và gửi câu hỏi dùng `LLMClient` / `EmbeddingClient` (hoặc inject `CHAT_AI` / `CHAT_EMBEDDING` khi test).

| Endpoint (Method + Path) | Trạng thái trên `Nam_branch` | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú kiểm chứng |
| --- | --- | --- | --- |
| `GET /api/v1/chat/sessions` | `Implemented` | **Khớp**: `200 ChatSession[]`, phân trang & lọc `course_id`/`mode`, kiểm tra `X-Session-Token` | Prefix `/api/v1/chat` khớp OpenAPI. |
| `POST /api/v1/chat/sessions` | `Implemented` | **Khớp**: `201 ChatSession`, `GENERAL` không cần consent, `COURSE_CONTEXT` kiểm tra `PORTAL_ACCESS` | Pass trong `test_chat_rag_flow.py` khi inject `PORTAL_ACCESS`. |
| `GET /api/v1/chat/sessions/{session_id}/messages` | `Implemented` | **Khớp**: `200 ChatMessageResponse[]`, trả kèm `citations`, `answer_status`, `has_external_knowledge` | Pass trong `test_chat_rag_flow.py`. |
| `POST /api/v1/chat/sessions/{session_id}/messages` | `Implemented` | **Khớp**: `200 ChatMessageResponse`, RAG có `citations`, ngoài ngữ cảnh trả `INSUFFICIENT_CONTEXT`, `GENERAL` đánh dấu `has_external_knowledge=true` | Pass `3/3` trong `test_chat_rag_flow.py` khi inject `PORTAL_ACCESS`, `CHAT_AI`, `CHAT_EMBEDDING`. |

### 2.4. Nhóm Grade Planning (`grade-planning.yaml`)

> **Trạng thái sửa lỗi:** Đã khắc phục lỗi lệch prefix ở commit `f4f96e5` — [`api/__init__.py`](../backend/src/student_assistant/api/__init__.py#L22) đã đổi `grade_planning_bp` sang `/api/v1`, khớp hoàn toàn đường dẫn `/api/v1/grade-goals...` theo OpenAPI.

| Endpoint (Method + Path) | Trạng thái trên `Nam_branch` | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú kiểm chứng |
| --- | --- | --- | --- |
| `GET /api/v1/grade-goals` | `Implemented` | **Khớp**: `200 GradeGoalResponse[]`, lọc `course_id`, kiểm tra `X-Session-Token` | Pass trong `test_grade_planning_flow.py` và xác minh `200 OK` trực tiếp qua Postman. |
| `POST /api/v1/grade-goals` | `Implemented` | **Khớp**: `201 GradeGoalResponse`, chặn `target_score > max_scale` (`400`/`422`), lưu DB thật | Pass trong `test_grade_planning_flow.py`. |
| `PATCH /api/v1/grade-goals/{goal_id}` | `Implemented` | **Khớp**: `200 GradeGoalResponse`, cô lập theo phiên (`404` khi phiên khác gọi) | Pass trong `test_grade_planning_flow.py` và `test_auth_consent.py`. |
| `POST /api/v1/grade-goals/{goal_id}/calculate` | `Implemented` | **Khớp**: `200 GradeCalculationResponse`, chặn sai tổng trọng số (`422 INVALID_GRADE_WEIGHTS`), thiếu điểm bài đã làm (`422 INSUFFICIENT_GRADE_DATA`) | Pass trong `test_grade_planning_flow.py` và xác minh `200 OK` trực tiếp qua Postman. |

### 2.5. Nhóm Quiz Reviews, Comment Suggestions & Recommendations (`quiz-reviews.yaml`, `recommendations.yaml`)

| Endpoint (Method + Path) | Trạng thái trên `Nam_branch` | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú chênh lệch / Rủi ro |
| --- | --- | --- | --- |
| `POST /api/v1/quiz-reviews` | `Missing / 404` | Chưa triển khai (`modules/quiz_review/api.py` là Blueprint trống) | Prefix `/api/v1/quiz-reviews` trong `api/__init__.py` đã khớp OpenAPI. |
| `GET /api/v1/quiz-reviews/{review_id}` | `Missing / 404` | Chưa triển khai | Nt. |
| `POST /api/v1/quiz-reviews/{review_id}/comment-suggestions` | `Missing / 404` | Chưa triển khai (`modules/comments/api.py` là Blueprint trống) | **Rủi ro prefix:** `api/__init__.py` đang gắn `comments_bp` tại `/api/v1/comments`, lệch với `/api/v1/quiz-reviews/{review_id}/comment-suggestions`. |
| `POST /api/v1/learning-analyses` | `Missing / 404` | Chưa triển khai (`modules/recommendations/api.py` là Blueprint trống) | **Rủi ro prefix:** `api/__init__.py` đang gắn `recommendations_bp` tại `/api/v1/recommendations`, lệch với `/api/v1/learning-analyses`. |
| `GET /api/v1/learning-analyses/{analysis_id}` | `Missing / 404` | Chưa triển khai | Nt. |

---

## 3. Các điểm tồn đọng & vấn đề phát hiện khi kiểm thử

1. **Còn `5/22` endpoint chưa triển khai (`404`) & rủi ro prefix cho module sắp tới:**
   - `QuizReviews` (2), `Comments` (1), `Recommendations` (2) chưa có route nghiệp vụ.
   - Khi triển khai `Comments` và `Recommendations`, cần chỉnh lại `url_prefix` của `comments_bp` và `recommendations_bp` trong [`api/__init__.py`](../backend/src/student_assistant/api/__init__.py#L23-L24) tương tự cách đã sửa cho `grade_planning_bp` (`f4f96e5`).
2. **`PORTAL_ACCESS` chưa có adapter runtime mặc định:**
   - [`integrations/portal.py`](../backend/src/student_assistant/integrations/portal.py) không cung cấp verifier mặc định (`require_portal_access()` trả `503` nếu `PORTAL_ACCESS` chưa cấu hình). Cần thống nhất cách cấu hình/verifier trước khi chạy `Documents` (sync/search/summarize) và `Chat (COURSE_CONTEXT)` qua HTTP thật.
3. **Lỗi teardown trên PostgreSQL trong bộ test có sẵn (`tests/integration/test_chat_auth.py`):**
   - Khi chạy `tests/unit tests/integration` trên PostgreSQL, `test_chat_auth.py` (dòng 64) dọn bảng theo `reversed(db.metadata.sorted_tables)` nên xóa `message_documents` trước `chat_citations`, vi phạm trigger `validate_message_document_scope()` và gây lỗi dây chuyền ở các ca `[postgresql]` của `test_chat_auth.py`, `test_chat_rag.py`, `test_documents_auth_ai.py`.
4. **Chi tiết nhỏ ở `Documents`:**
   - Upload `.pdf` trả `503 PDF_READER_UNAVAILABLE` do thiếu `pypdf`; `413 DOCUMENT_TOO_LARGE` chưa có trong `paths/documents.yaml`.
