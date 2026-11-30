# Hướng dẫn Giao tiếp Extension – Backend & Hợp đồng Tích hợp (`Nam_branch`)

Tài liệu này mô tả phạm vi API/message mà Chrome Extension (`extension/`) sử dụng, trạng thái sẵn sàng thực tế của backend sau khi merge `origin/main` vào `Nam_branch` và các điểm cần lưu ý khi ghép nối. Chi tiết từng endpoint xem tại [`api_contract_audit.md`](api_contract_audit.md) và đặc tả OpenAPI [`openapi.yaml`](../backend/openapi/openapi_modular/openapi_modular/openapi.yaml).

---

## 1. Luồng giao tiếp & Endpoint / Message Extension sử dụng

Theo [`extension/README.md`](../extension/README.md) và [`architecture.md`](architecture.md), giao tiếp đi theo 2 chặng:
- **Nội bộ Extension** (`sidebar` $\leftrightarrow$ `background/messaging` $\leftrightarrow$ `content/extractors` + `portal-adapters`): Hiện `contracts/extension-messages/README.md` và `extension/src/` mới là khung (`.gitkeep`), chưa có schema message hay mã nguồn UI/worker.
- **Extension $\rightarrow$ Backend REST (`/api/v1`)**: Service Worker (`background/messaging/`) gọi HTTP backend và đính kèm header `X-Session-Token` (trừ `POST /api/v1/client-sessions`).

| Luồng / Feature Extension | Message nội bộ cần có (dự kiến) | REST Endpoint Backend (OpenAPI) | Trạng thái trên `Nam_branch` |
| --- | --- | --- | --- |
| **UC01** Bật/tắt & nhận diện Portal (`content/portal-adapters`) | `PORTAL_DETECT_CONTEXT`, `SIDEBAR_TOGGLE` | Không gọi backend | Khung `.gitkeep` |
| **UC02** Phiên ẩn danh & Consent (`features/consent`, `background/storage`) | `SESSION_INIT`, `CONSENT_GET`, `CONSENT_UPDATE`, `SESSION_REVOKE` | `POST /api/v1/client-sessions`, `DELETE /api/v1/client-sessions/current`, `GET/PUT /api/v1/consents` | **Đã chạy (4/4 E2E PASS)**, khớp OpenAPI |
| **UC02, 04, 05** Đồng bộ, tìm kiếm & tóm tắt tài liệu (`features/documents`, `content/extractors`) | `PORTAL_EXTRACT_DOC`, `DOC_SYNC`, `DOC_SEARCH`, `DOC_SUMMARIZE` | `POST /api/v1/documents/sync`, `GET /api/v1/documents`, `GET /api/v1/documents/search`, `GET /api/v1/documents/{id}/chunks/{chunk_id}`, `POST /api/v1/documents/summarize` | **Đã chạy (3/3 E2E PASS)**; runtime cần `PORTAL_ACCESS`, `DOCUMENT_CHAT` (summarize) & cấu hình AI |
| **UC03** Chat & RAG có trích dẫn (`features/chat`) | `CHAT_CREATE_SESSION`, `CHAT_SEND_MESSAGE`, `CHAT_LIST_MESSAGES` | `GET/POST /api/v1/chat/sessions`, `GET/POST /api/v1/chat/sessions/{session_id}/messages` | **Đã chạy (3/3 E2E PASS)**; `COURSE_CONTEXT` cần `PORTAL_ACCESS` & cấu hình AI |
| **UC08, 09** Mục tiêu & tính điểm (`features/grade-planning`) | `PORTAL_EXTRACT_GRADES`, `GRADE_GOAL_UPSERT`, `GRADE_CALCULATE` | `GET/POST /api/v1/grade-goals`, `PATCH /api/v1/grade-goals/{goal_id}`, `POST /api/v1/grade-goals/{goal_id}/calculate` | **Lệch prefix (`404` theo OpenAPI)**: code đang chạy ở `/api/v1/grade-planning/grade-goals...` |
| **UC06, 07** Đánh giá Quiz & gợi ý Comment (`features/quiz-review`, `features/comments`) | `PORTAL_EXTRACT_QUIZ`, `QUIZ_REVIEW_CREATE`, `COMMENT_SUGGEST` | `POST /api/v1/quiz-reviews`, `GET /api/v1/quiz-reviews/{review_id}`, `POST /api/v1/quiz-reviews/{review_id}/comment-suggestions` | **404** (chưa triển khai route; `comments_bp` còn lệch prefix `/api/v1/comments`) |
| **UC10** Gợi ý ôn tập (`features/recommendations`) | `RECOMMENDATION_ANALYZE`, `RECOMMENDATION_GET` | `POST /api/v1/learning-analyses`, `GET /api/v1/learning-analyses/{analysis_id}` | **404** (chưa triển khai route; `recommendations_bp` còn lệch prefix `/api/v1/recommendations`) |

---

## 2. Trạng thái thực tế trên nhánh hiện tại

- **Đã tích hợp & pass E2E (`10/14` ca trong `tests/e2e/`):** Toàn bộ `Auth & Consents` (`4/4`), `Documents` (`3/3`) và `Chat/RAG` (`3/3`) đã chạy xuyên suốt qua API $\rightarrow$ Service $\rightarrow$ PostgreSQL/pgvector thật (với `PORTAL_ACCESS` và mock AI adapter trong test).
- **Đang lệch URL prefix ở `GradePlanning` (`4/14` ca E2E fail `404`):** Module `grade_planning` đã có logic xử lý nhưng `api/__init__.py` gắn prefix `/api/v1/grade-planning` nên URL thực tế là `/api/v1/grade-planning/grade-goals...` thay vì `/api/v1/grade-goals...` theo OpenAPI.
- **Chưa triển khai (`5/22` endpoint còn `404`):** `QuizReviews`, `Comments` và `Recommendations` vẫn là Blueprint khung. Kiểm thử tích hợp đầy đủ cho toàn bộ Extension sẽ tiếp tục sau khi sửa prefix `GradePlanning` và merge các module còn lại.

---

## 3. Lưu ý quan trọng cho Extension khi ghép với Backend

1. **Extension bám URL chuẩn OpenAPI (`/api/v1/...`), yêu cầu Backend sửa prefix lệch:**
   - Extension gọi `/api/v1/client-sessions`, `/api/v1/consents`, `/api/v1/documents/*`, `/api/v1/chat/*` đã hoạt động đúng đường dẫn.
   - Riêng `GradePlanning`, Extension nên giữ đường dẫn OpenAPI `/api/v1/grade-goals` và yêu cầu Backend bỏ bớt tiền tố `/grade-planning` trong [`api/__init__.py`](../backend/src/student_assistant/api/__init__.py#L22). Tương tự cho `Comments` và `Recommendations` khi triển khai.
2. **Quản lý `X-Session-Token` và cô lập phiên:**
   - Service Worker gọi `POST /api/v1/client-sessions` (không cần header), lưu `session_token` vào `chrome.storage`, và đính kèm `X-Session-Token` cho mọi API khác. Khi nhận `401` hoặc người dùng logout/đổi tài khoản Portal, xóa token cục bộ và gọi `DELETE /api/v1/client-sessions/current`. Không thu thập mật khẩu/cookie Portal hay API key AI.
3. **Phụ thuộc runtime trên Backend (`PORTAL_ACCESS` & AI Provider):**
   - `factory.py` đã nối `CHAT_AUTH`, `DOCUMENT_AUTH`, `DOCUMENT_AI`; tuy nhiên khi chạy container `backend` thật (`http://localhost:8000`):
     - Các luồng đọc/sync Portal (`Documents`, `Chat COURSE_CONTEXT`) cần cấu hình `PORTAL_ACCESS` ([`integrations/portal.py`](../backend/src/student_assistant/integrations/portal.py)), nếu thiếu sẽ trả `503`.
     - Các luồng gọi AI (`Chat`, `Documents sync/search/summarize`) cần biến môi trường `LLM_PROVIDER`/`EMBEDDING_PROVIDER` (`openai` hoặc `ollama`, kèm `EMBEDDING_DIMENSIONS`), nếu thiếu sẽ trả `503`. `Chat GENERAL` không cần `PORTAL_ACCESS` nhưng vẫn cần cấu hình `LLM_PROVIDER`.
4. **Đồng bộ tài liệu & Search / RAG:**
   - Chỉ trích xuất DOM Portal sau khi có consent (UC02). Ưu tiên gửi JSON (`raw_text` hoặc `sections` kèm `location_label`, tối đa `250.000` ký tự) hoặc file `.txt` (`<= 8 MiB`), tránh gửi `.pdf` vì backend chưa cài `pypdf` (`503 PDF_READER_UNAVAILABLE`).
   - `GET /api/v1/documents/search` và `POST /api/v1/chat/sessions/{id}/messages` (`COURSE_CONTEXT`) bắt buộc truyền `document_id` hoặc `document_ids`.
5. **Hiển thị minh bạch & xử lý lỗi JSON chuẩn:**
   - [`errors.py`](../backend/src/student_assistant/errors.py) đã đăng ký global error handler trả JSON `{"error_code", "message", "details"}` cho cả lỗi hệ thống (`404`, `405`, `500`), giúp Extension parse JSON đồng nhất ở mọi endpoint.
   - Sidebar cần hiển thị rõ các cờ phân biệt AI với dữ liệu Portal: `is_partial_content`, `coverage_note`, `answer_status == "INSUFFICIENT_CONTEXT"`, `has_external_knowledge`, `external_knowledge_note`.
