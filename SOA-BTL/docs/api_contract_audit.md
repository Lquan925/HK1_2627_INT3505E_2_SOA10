# Đối chiếu Implementation – OpenAPI & Rà soát Hợp đồng API (`Nam_branch`)

- **Phạm vi đối chiếu:** Đặc tả OpenAPI `2.0.0` tại `backend/openapi/openapi_modular/openapi_modular/openapi.yaml` (server prefix `/api/v1`) so với mã nguồn Flask tại `backend/src/student_assistant/` trên nhánh `Nam_branch`.
- **Phương pháp kiểm tra:** Đọc trực tiếp từng tệp YAML đặc tả (`paths/`, `schemas/`, `common/`), kiểm tra `api/__init__.py`, các Blueprint trong `modules/*/api.py`, kiểm tra danh sách route đăng ký qua `flask --app wsgi:app routes`, và chạy bộ kiểm thử tích hợp `backend/tests/e2e/` (`4 passed, 10 failed` đều do `404`).

---

## 1. Tóm tắt nhanh hiện trạng

| Chỉ số | Giá trị | Ghi chú |
| --- | --- | --- |
| Tổng endpoint trong OpenAPI | **22** | Gồm 6 nhóm nghiệp vụ (`ClientSessions`, `Consents`, `Documents`, `Chat`, `QuizReviews`, `GradePlanning`, `Recommendations`) |
| `Implemented` | **5 / 22** | Toàn bộ thuộc module `documents` |
| `Partial / Stub` | **0 / 22** | Các Blueprint còn lại mới khai báo `Blueprint(...)`, chưa có route |
| `Missing / 404` | **17 / 22** | Thuộc `auth` (4), `chat` (4), `quiz_review` + `comments` (3), `grade_planning` (4), `recommendations` (2) |
| Route hệ thống đang chạy | **4** | `/docs/`, `/docs/<path>`, `/openapi/<filename>`, `/static/<filename>` |

---

## 2. Bảng đối chiếu chi tiết từng Endpoint

### 2.1. Nhóm Auth & Consents (`client-sessions.yaml`, `consents.yaml`)

| Endpoint (Method + Path) | Trạng thái trên `Nam_branch` | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú chênh lệch / Phụ thuộc / Rủi ro |
| --- | --- | --- | --- |
| `POST /api/v1/client-sessions` | `Missing / 404` | Chưa kiểm chứng (dự kiến `201`, `security: []`) | `modules/auth/api.py` chưa có route. **Rủi ro prefix:** `api/__init__.py` đang gắn `auth_bp` ở `/api/v1/auth`, lệch với `/api/v1/client-sessions` trong OpenAPI. |
| `DELETE /api/v1/client-sessions/current` | `Missing / 404` | Chưa kiểm chứng (dự kiến `204`, cần `X-Session-Token`) | Chưa có route. Cần đảm bảo token bị thu hồi không thể tái sử dụng (`401`). |
| `GET /api/v1/consents` | `Missing / 404` | Chưa kiểm chứng (dự kiến `200 DataConsent[]`, cần `X-Session-Token`) | Chưa có route. **Rủi ro prefix:** `auth_bp` đang ở `/api/v1/auth` thay vì `/api/v1`. |
| `PUT /api/v1/consents` | `Missing / 404` | Chưa kiểm chứng (dự kiến `200 DataConsent`, cần `X-Session-Token`) | Chưa có route. Cần đồng bộ transaction với trigger deferred `validate_consent_courses` (`SELECTED_COURSES` bắt buộc có `consent_courses`). |

### 2.2. Nhóm Documents (`documents.yaml`)

> **Lưu ý runtime chung:** `documents` kiểm tra `X-Session-Token` qua `@bp.before_request` và trả JSON `{"error_code", "message"}` khớp `ErrorResponse`. Tuy nhiên, module yêu cầu `app.config["DOCUMENT_AUTH"]`, `DOCUMENT_AI`, `DOCUMENT_CHAT` ([`dependencies.py`](../backend/src/student_assistant/modules/documents/dependencies.py)). Hiện tại [`factory.py`](../backend/src/student_assistant/factory.py) chưa nạp adapter production, nên gọi API thật với token (ngoài bộ test có inject adapter) sẽ nhận `503 DOCUMENT_DEPENDENCY_UNAVAILABLE`.

| Endpoint (Method + Path) | Trạng thái trên `Nam_branch` | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú chênh lệch / Phụ thuộc / Rủi ro |
| --- | --- | --- | --- |
| `POST /api/v1/documents/sync` | `Implemented` | **Khớp cao**: `201` (tạo mới) / `200` (cập nhật), `400`, `401`, `403`, `422`, `503`; kiểm tra `X-Session-Token` | Hỗ trợ cả JSON (`raw_text`/`sections`) và `multipart/form-data`. **Chênh lệch nhỏ:** trả `413 DOCUMENT_TOO_LARGE` nếu quá 8 MiB (chưa khai báo `413` trong OpenAPI); upload `.pdf` hiện trả `503 PDF_READER_UNAVAILABLE` vì `pypdf` chưa có trong `backend/pyproject.toml`. |
| `GET /api/v1/documents` | `Implemented` | **Khớp cao**: `200 DocumentMetadata[]`, `400`, `401`; kiểm tra `X-Session-Token` | **Chênh lệch nhỏ:** OpenAPI liệt kê `403 ForbiddenError`, nhưng code lọc theo `document_consent(...)` nên khi không có môn nào được cấp quyền sẽ trả `200 []` thay vì `403`. |
| `GET /api/v1/documents/search` | `Implemented` | **Khớp**: `200 SearchResultItem[]`, `400`, `401`, `403`, `422`; kiểm tra `X-Session-Token` | Hỗ trợ `document_id` hoặc `document_ids` (thiếu cả hai trả `422 DOCUMENT_SCOPE_REQUIRED`). Phụ thuộc `DOCUMENT_AI.embedding_profile()` khớp model & chiều vector đã lập chỉ mục. |
| `GET /api/v1/documents/{document_id}/chunks/{chunk_id}` | `Implemented` | **Khớp**: `200 DocumentChunkDetail`, `401`, `403`, `404`; kiểm tra `X-Session-Token` | Kiểm tra sở hữu + consent `KNOWLEDGE_SEARCH` (hoặc fallback `DOCUMENT_SUMMARY` qua `DOCUMENT_CHAT.summary_citation_title`). |
| `POST /api/v1/documents/summarize` | `Implemented` | **Khớp cao**: `200 SummarizeResponse`, `400`, `401`, `403`, `409`, `422`, `503`; kiểm tra `X-Session-Token` | **Chênh lệch nhỏ:** Khi `document_id` không tồn tại hoặc thuộc phiên khác, `scoped_documents()` đều trả `403 DOCUMENT_ACCESS_DENIED` (tránh lộ ID) thay vì `404`. Ngoài ra phụ thuộc `DOCUMENT_CHAT.save_summary()` phải flush `message_documents` trước `chat_citations` do trigger `validate_citation_scope()`. |

### 2.3. Nhóm Chat / RAG (`chat.yaml`)

| Endpoint (Method + Path) | Trạng thái trên `Nam_branch` | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú chênh lệch / Phụ thuộc / Rủi ro |
| --- | --- | --- | --- |
| `GET /api/v1/chat/sessions` | `Missing / 404` | Chưa kiểm chứng (dự kiến `200 ChatSession[]`, cần `X-Session-Token`) | `modules/chat/api.py` mới là Blueprint trống (`prefix: /api/v1/chat` đã đúng với OpenAPI). |
| `POST /api/v1/chat/sessions` | `Missing / 404` | Chưa kiểm chứng (dự kiến `201 ChatSession`, cần `X-Session-Token`) | Cần kiểm tra constraint DB: `GENERAL` có `course_id=NULL`, `COURSE_CONTEXT` bắt buộc có `course_id`. |
| `GET /api/v1/chat/sessions/{session_id}/messages` | `Missing / 404` | Chưa kiểm chứng (dự kiến `200 ChatMessageResponse[]`, cần `X-Session-Token`) | Phải trả lại `is_partial_content` và `coverage_note` của message `SUMMARY`, lọc nội dung đã mất consent. |
| `POST /api/v1/chat/sessions/{session_id}/messages` | `Missing / 404` | Chưa kiểm chứng (dự kiến `200 ChatMessageResponse`, cần `X-Session-Token`) | Cần tái sử dụng `documents/vector_repository.py`, tách `INSUFFICIENT_CONTEXT` / `has_external_knowledge`, và cài `integrations/llm.py` + `embeddings.py`. |

### 2.4. Nhóm Grade Planning (`grade-planning.yaml`)

| Endpoint (Method + Path) | Trạng thái trên `Nam_branch` | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú chênh lệch / Phụ thuộc / Rủi ro |
| --- | --- | --- | --- |
| `GET /api/v1/grade-goals` | `Missing / 404` | Chưa kiểm chứng (dự kiến `200 GradeGoalResponse[]`, cần `X-Session-Token`) | `modules/grade_planning/api.py` chưa có route. **Rủi ro prefix:** `api/__init__.py` đang gắn `grade_planning_bp` ở `/api/v1/grade-planning`, lệch với `/api/v1/grade-goals` trong OpenAPI. |
| `POST /api/v1/grade-goals` | `Missing / 404` | Chưa kiểm chứng (dự kiến `201 GradeGoalResponse`, cần `X-Session-Token`) | Cần xử lý `409` khi trùng partial unique index (`uq_grade_goals_course_final`, `uq_grade_goals_quiz_group`), `422` khi `target_score > max_scale` hoặc sai `grading_rule`. |
| `PATCH /api/v1/grade-goals/{goal_id}` | `Missing / 404` | Chưa kiểm chứng (dự kiến `200 GradeGoalResponse`, cần `X-Session-Token`) | Không được thay đổi `scope_type`, `grading_rule`, `data_source` (trigger `immutable_grade_scope` cũng chặn ở DB). |
| `POST /api/v1/grade-goals/{goal_id}/calculate` | `Missing / 404` | Chưa kiểm chứng (dự kiến `200 GradeCalculationResponse`, cần `X-Session-Token`) | Stateless; kiểm tra tổng `weight_percent == 100` (`422 INVALID_GRADE_WEIGHTS`), thiếu điểm bài đã làm (`422 INSUFFICIENT_GRADE_DATA`), và consent `GRADE_BOOK`/`GRADE_PLANNING` khi có thành phần `PORTAL`. |

### 2.5. Nhóm Quiz Reviews, Comment Suggestions & Recommendations (`quiz-reviews.yaml`, `recommendations.yaml`)

| Endpoint (Method + Path) | Trạng thái trên `Nam_branch` | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú chênh lệch / Phụ thuộc / Rủi ro |
| --- | --- | --- | --- |
| `POST /api/v1/quiz-reviews` | `Missing / 404` | Chưa kiểm chứng (dự kiến `201 QuizReviewResponse`, cần `X-Session-Token`) | `modules/quiz_review/api.py` chưa có route (`prefix: /api/v1/quiz-reviews` khớp OpenAPI). |
| `GET /api/v1/quiz-reviews/{review_id}` | `Missing / 404` | Chưa kiểm chứng (dự kiến `200 QuizReviewResponse`, cần `X-Session-Token`) | Chưa có route. |
| `POST /api/v1/quiz-reviews/{review_id}/comment-suggestions` | `Missing / 404` | Chưa kiểm chứng (dự kiến `200 CommentSuggestionResponse`, cần `X-Session-Token`) | `modules/comments/api.py` chưa có route. **Rủi ro prefix:** `api/__init__.py` gắn `comments_bp` tại `/api/v1/comments`, lệch với `/api/v1/quiz-reviews/{review_id}/comment-suggestions`. |
| `POST /api/v1/learning-analyses` | `Missing / 404` | Chưa kiểm chứng (dự kiến `201 LearningAnalysisResponse`, cần `X-Session-Token`) | `modules/recommendations/api.py` chưa có route. **Rủi ro prefix:** `api/__init__.py` gắn `recommendations_bp` tại `/api/v1/recommendations`, lệch với `/api/v1/learning-analyses`. |
| `GET /api/v1/learning-analyses/{analysis_id}` | `Missing / 404` | Chưa kiểm chứng (dự kiến `200 LearningAnalysisResponse`, cần `X-Session-Token`) | Chưa có route. |

---

## 3. Các điểm lệch hợp đồng & rủi ro cần xử lý trước khi ghép nhánh

1. **4/7 Blueprint `url_prefix` trong [`api/__init__.py`](../backend/src/student_assistant/api/__init__.py) đang lệch với OpenAPI:**
   - `auth_bp`: đang gắn `/api/v1/auth` $\rightarrow$ OpenAPI yêu cầu `/api/v1/client-sessions` và `/api/v1/consents` (cần gắn tại `/api/v1` hoặc tách Blueprint).
   - `grade_planning_bp`: đang gắn `/api/v1/grade-planning` $\rightarrow$ OpenAPI yêu cầu `/api/v1/grade-goals`.
   - `recommendations_bp`: đang gắn `/api/v1/recommendations` $\rightarrow$ OpenAPI yêu cầu `/api/v1/learning-analyses`.
   - `comments_bp`: đang gắn `/api/v1/comments` $\rightarrow$ OpenAPI đặt route tại `/api/v1/quiz-reviews/{review_id}/comment-suggestions`.
2. **17/22 endpoint còn thiếu (`404`):**
   - Toàn bộ nhóm `Auth & Consents` (4), `Chat` (4), `GradePlanning` (4), `QuizReviews & Comments` (3), `Recommendations` (2) chưa được merge lên `Nam_branch` (chạy `backend/tests/e2e/` hiện pass `4/14`, fail `10/14` đều do `404`).
3. **Thiếu dây nối adapter runtime & AI client:**
   - `factory.py` chưa cấu hình `DOCUMENT_AUTH`, `DOCUMENT_AI`, `DOCUMENT_CHAT`; `integrations/llm.py` và `integrations/embeddings.py` chưa có implementation. Khi gọi trực tiếp qua HTTP server (`localhost:8000`) với token bất kỳ, các endpoint `documents` sẽ trả `503 DOCUMENT_DEPENDENCY_UNAVAILABLE`.
4. **Xử lý lỗi HTTP toàn cục ([`errors.py`](../backend/src/student_assistant/errors.py)):**
   - Mới chỉ `documents` có `@bp.errorhandler(DocumentError)` trả JSON `{"error_code", "message"}`; `errors.py` dùng chung chưa đăng ký handler trả JSON chuẩn `ErrorResponse` cho `400`/`404`/`405`/`500` ở cấp app.
5. **Chi tiết nhỏ ở `Documents`:**
   - Thiếu `pypdf` trong `backend/pyproject.toml` nếu muốn demo sync file `.pdf` qua `multipart/form-data`.
   - `413 DOCUMENT_TOO_LARGE` chưa được liệt kê trong `paths/documents.yaml` (`POST /documents/sync`).

---

## 4. Khuyến nghị bước tiếp theo cho nhóm

1. Khi các thành viên merge nhánh (`Kien_branch`, `Hung_branch`, `Quan_branch`, nhánh của Tấn) vào `main`:
   - Chuẩn hóa lại `url_prefix` trong `api/__init__.py` theo đúng OpenAPI `/api/v1/...`.
   - Nối adapter `auth`, `chat` và `integrations/` vào `create_app()`.
2. Chạy lại `docker compose exec backend python -m flask --app wsgi:app routes` và bộ test `backend/tests/e2e/` để cập nhật trạng thái từ `Missing / 404` sang `Implemented` và phát hiện sớm sai lệch JSON field / status code.
