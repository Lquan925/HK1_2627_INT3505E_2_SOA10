# Đối chiếu Implementation – OpenAPI & Rà soát Hợp đồng API (`Nam_branch`)

- **Phạm vi đối chiếu:** Đặc tả OpenAPI `2.0.0` tại [`backend/openapi/openapi_modular/openapi_modular/openapi.yaml`](../backend/openapi/openapi_modular/openapi_modular/openapi.yaml) (kèm bản gộp [`openapi.bundled.yaml`](../backend/openapi/openapi.bundled.yaml), server prefix `/api/v1`) so với mã nguồn Flask sau khi merge `origin/main` (`f2b08e3` — PR #12).
- **Phương pháp kiểm tra:** Kiểm tra [`api/__init__.py`](../backend/src/student_assistant/api/__init__.py), [`factory.py`](../backend/src/student_assistant/factory.py), các Blueprint trong `modules/*/api.py`, chạy `flask routes` trong Docker, chạy bộ kiểm thử `tests/unit`, `tests/integration`, `tests/e2e`, và kiểm thử HTTP thật qua Gemini API trên `http://127.0.0.1:8000`.

---

## 1. Tóm tắt nhanh hiện trạng sau merge `main` (`f2b08e3`)

| Chỉ số | Giá trị | Ghi chú |
| --- | --- | --- |
| Tổng endpoint trong OpenAPI | **22** | 7 tag nghiệp vụ (`ClientSessions`, `Consents`, `Documents`, `Chat`, `QuizReviews`, `GradePlanning`, `Recommendations`) |
| `Implemented` (khớp URL OpenAPI) | **22 / 22** | Toàn bộ 7 nhóm nghiệp vụ đã triển khai đầy đủ route và logic |
| `Implemented (Lệch URL Prefix)` | **0 / 22** | Đã khớp chuẩn cho cả `GradePlanning` (`/api/v1/grade-goals`), `Comments` (`/api/v1/quiz-reviews/<id>/comment-suggestions`) và `Recommendations` (`/api/v1/learning-analyses`) |
| `Missing / 404` | **0 / 22** | Không còn endpoint khung 404 |
| Route mở rộng phục vụ Extension | **2** | `GET /api/v1/quiz-reviews`, `GET /api/v1/learning-analyses` |
| Route tài liệu / hệ thống | **4** | `/docs/`, `/docs/<path>`, `/openapi/<path:filename>`, `/static/<path:filename>` |

---

## 2. Bảng đối chiếu chi tiết từng Endpoint

### 2.1. Nhóm Auth & Consents (`client-sessions.yaml`, `consents.yaml`)

| Endpoint (Method + Path) | Trạng thái | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú kiểm chứng |
| --- | --- | --- | --- |
| `POST /api/v1/client-sessions` | `Implemented` | **Khớp**: `201`, `security: []`, trả `client_session_id`, `session_token`, `expires_at` | Pass trong `test_auth_api.py` & `test_auth_consent.py`. |
| `DELETE /api/v1/client-sessions/current` | `Implemented` | **Khớp**: `204`, bắt buộc `X-Session-Token`, token cũ sau thu hồi trả `401` | Pass trong `test_auth_consent.py`. |
| `GET /api/v1/consents` | `Implemented` | **Khớp**: `200 DataConsent[]`, thiếu token trả `401` | Pass trong `test_auth_consent.py`. |
| `PUT /api/v1/consents` | `Implemented` | **Khớp**: `200 DataConsent`, cấp & thu hồi đúng `SELECTED_COURSES` / `ALL_AUTHORIZED_COURSES` | Pass trong `test_auth_consent.py`. |

### 2.2. Nhóm Documents (`documents.yaml`)

> **Trạng thái runtime:** [`factory.py`](../backend/src/student_assistant/factory.py) đã cấu hình mặc định đủ 4 adapter (`CHAT_AUTH`, `DOCUMENT_AUTH`, `DOCUMENT_AI`, `DOCUMENT_CHAT` qua [`summary_adapter.py`](../backend/src/student_assistant/modules/chat/summary_adapter.py)). Hỗ trợ provider **Gemini**, **OpenAI** và **Ollama**; đã bổ sung `pypdf` trong [`pyproject.toml`](../backend/pyproject.toml) để đọc file `.pdf`. Quyền Portal khi demo cục bộ hỗ trợ `LOCAL_DEMO_ENABLED=true` ([`integrations/local_demo.py`](../backend/src/student_assistant/integrations/local_demo.py)).

| Endpoint (Method + Path) | Trạng thái | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú kiểm chứng |
| --- | --- | --- | --- |
| `POST /api/v1/documents/sync` | `Implemented` | **Khớp cao**: `201` / `200`, `400`, `401`, `403`, `422`, `503`; hỗ trợ JSON & `multipart/form-data` (`.txt`, `.pdf`) | Xác minh `201 INDEXED` live với Gemini (`gemini-embedding-001`, 1536 chiều). Trả `413 DOCUMENT_TOO_LARGE` nếu file > 8 MiB. |
| `GET /api/v1/documents` | `Implemented` | **Khớp**: `200 DocumentMetadata[]`, lọc theo `course_id` và consent còn hiệu lực | Pass trong `test_documents_flow.py`. |
| `GET /api/v1/documents/search` | `Implemented` | **Khớp**: `200 SearchResultItem[]`, bắt buộc truyền `document_id` hoặc `document_ids` | Xác minh `200 OK` live trên PostgreSQL/pgvector với Gemini. |
| `GET /api/v1/documents/{document_id}/chunks/{chunk_id}` | `Implemented` | **Khớp**: `200 DocumentChunkDetail`, chặn truy cập chéo phiên (`403`/`404`) | Pass trong `test_documents_flow.py` & `test_document_summary.py`. |
| `POST /api/v1/documents/summarize` | `Implemented` | **Khớp**: `200 SummarizeResponse`, lưu `ChatMessage (SUMMARY)` + `ChatCitation` qua `DocumentChatAdapter` | Xác minh `200 OK` live với Gemini (`SHORT`, `topic`) kèm 3 trích dẫn nguyên văn. |

### 2.3. Nhóm Chat / RAG (`chat.yaml`)

| Endpoint (Method + Path) | Trạng thái | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú kiểm chứng |
| --- | --- | --- | --- |
| `GET /api/v1/chat/sessions` | `Implemented` | **Khớp**: `200 ChatSession[]`, phân trang & lọc `course_id`/`mode` | Pass trong `test_chat.py`. |
| `POST /api/v1/chat/sessions` | `Implemented` | **Khớp**: `201 ChatSession`, `GENERAL` không cần consent, `COURSE_CONTEXT` kiểm tra `PORTAL_ACCESS` | Pass E2E & xác minh `201` live trên cổng `8000`. |
| `GET /api/v1/chat/sessions/{session_id}/messages` | `Implemented` | **Khớp**: `200 ChatMessageResponse[]`, thu hồi consent chặn ngay `403` | Pass trong `test_chat_auth.py` & `test_chat_rag_flow.py`. |
| `POST /api/v1/chat/sessions/{session_id}/messages` | `Implemented` | **Khớp**: `200 ChatMessageResponse`, RAG có `citations`, ngoài ngữ cảnh trả `INSUFFICIENT_CONTEXT`, `GENERAL` đánh dấu `has_external_knowledge=true` | Xác minh `200 ANSWERED` live với Gemini cho cả `COURSE_CONTEXT` và `GENERAL`. |

### 2.4. Nhóm Grade Planning (`grade-planning.yaml`)

| Endpoint (Method + Path) | Trạng thái | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú kiểm chứng |
| --- | --- | --- | --- |
| `GET /api/v1/grade-goals` | `Implemented` | **Khớp**: `200 GradeGoalResponse[]`, lọc `course_id`, loại bỏ mục tiêu `PORTAL` đã mất consent | Pass trong `test_grade_planning_api.py` & `test_grade_planning_flow.py`. |
| `POST /api/v1/grade-goals` | `Implemented` | **Khớp**: `201 GradeGoalResponse`, chặn `target_score > max_scale` (`422`) & trùng phạm vi (`409`) | Pass trong `test_grade_planning_flow.py`. |
| `PATCH /api/v1/grade-goals/{goal_id}` | `Implemented` | **Khớp**: `200 GradeGoalResponse`, cô lập theo phiên (`404` khi phiên khác gọi) | Pass trong `test_grade_planning_flow.py`. |
| `POST /api/v1/grade-goals/{goal_id}/calculate` | `Implemented` | **Khớp**: `200 GradeCalculationResponse`, bắt lỗi tổng trọng số (`422 INVALID_GRADE_WEIGHTS`), thiếu điểm bài đã chấm (`422 INSUFFICIENT_GRADE_DATA`) | Xác minh `200 OK` live (`is_feasible: true`, `required_avg_remaining_score: 8.5`). |

### 2.5. Nhóm Quiz Reviews, Comment Suggestions & Recommendations (`quiz-reviews.yaml`, `recommendations.yaml`)

| Endpoint (Method + Path) | Trạng thái | Khớp OpenAPI Schema / Status / `X-Session-Token` | Ghi chú kiểm chứng |
| --- | --- | --- | --- |
| `POST /api/v1/quiz-reviews` | `Implemented` | **Khớp**: `201 QuizReviewResponse`, kiểm tra consent `QUIZ_SUBMISSIONS` (+ `GRADE_BOOK` nếu có điểm Portal), ép `QUALITATIVE_ONLY` khi thiếu rubric | Xác minh `201 COMPLETE` live với Gemini & pass `test_quiz_review_api.py`, `test_quiz_review_flow.py`. |
| `GET /api/v1/quiz-reviews/{review_id}` | `Implemented` | **Khớp**: `200 QuizReviewResponse`, thu hồi consent trả `403`, khác owner trả `404` | Xác minh `200 OK` live & pass E2E. |
| `POST /api/v1/quiz-reviews/{review_id}/comment-suggestions` | `Implemented` | **Khớp**: `200 CommentSuggestionResponse` (stateless), kiểm tra consent `COMMENT_SUGGESTION`, gắn đúng trên `quiz_reviews_bp` | Pass trong `test_quiz_review_api.py` & `test_quiz_review_flow.py`. |
| `POST /api/v1/learning-analyses` | `Implemented` | **Khớp**: `201 LearningAnalysisResponse`, tách bạch `observed_evidence` và `ai_inference`, kiểm tra consent `LEARNING_ANALYSIS` | Pass trong `test_recommendations_api.py` & `test_recommendations_flow.py`. |
| `GET /api/v1/learning-analyses/{analysis_id}` | `Implemented` | **Khớp**: `200 LearningAnalysisResponse`, thu hồi consent trả `403`, khác owner trả `404` | Pass trong `test_recommendations_api.py` & `test_recommendations_flow.py`. |

---

## 3. Các vấn đề trước đây đã được khắc phục & lưu ý triển khai

1. **Đã khắc phục toàn bộ lỗi tồn đọng từ tuần 13:**
   - Hoàn thiện đủ `22/22` endpoint OpenAPI (`QuizReviews`, `Comments`, `Recommendations`) và gắn `DocumentChatAdapter` mặc định cho `POST /api/v1/documents/summarize`.
   - Đã thêm `pypdf` vào `pyproject.toml` (hết lỗi `503 PDF_READER_UNAVAILABLE`).
   - Đã sửa thứ tự dọn bảng theo trigger PostgreSQL trong `backend/tests/conftest.py` (toàn bộ `745/745` Unit + Integration tests và `19/19` E2E tests đều PASS trên PostgreSQL).
2. **Lưu ý môi trường production vs local demo:**
   - Chế độ `LOCAL_DEMO_ENABLED=true` chỉ dùng để trình diễn cục bộ trên `127.0.0.1:8000` (chấp nhận `course_id` dạng số theo Portal Canvas); triển khai thực tế nhiều người dùng cần tắt cờ này và thay bằng verifier `PORTAL_ACCESS` xác minh với nhà trường.
   - `POST /api/v1/documents/sync` trả `413 DOCUMENT_TOO_LARGE` khi file vượt `8 MiB` (chi tiết kỹ thuật bổ sung ngoài bộ mã lỗi chuẩn trong `paths/documents.yaml`).
