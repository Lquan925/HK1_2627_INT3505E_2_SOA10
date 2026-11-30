# Hướng dẫn Giao tiếp Extension – Backend & Hợp đồng Tích hợp (`Nam_branch`)

Tài liệu này mô tả phạm vi API/message mà Chrome Extension (`extension/`) sử dụng, trạng thái sẵn sàng thực tế của backend trên nhánh `Nam_branch` và các điểm cần lưu ý khi ghép nối. Chi tiết từng endpoint xem thêm tại [`api_contract_audit.md`](api_contract_audit.md) và đặc tả OpenAPI [`openapi.yaml`](../backend/openapi/openapi_modular/openapi_modular/openapi.yaml).

---

## 1. Luồng giao tiếp & Endpoint / Message Extension sử dụng

Theo [`extension/README.md`](../extension/README.md) và [`architecture.md`](architecture.md), giao tiếp đi theo 2 chặng:
- **Nội bộ Extension** (`sidebar` $\leftrightarrow$ `background/messaging` $\leftrightarrow$ `content/extractors` + `portal-adapters`): Hiện `contracts/extension-messages/README.md` và `extension/src/` mới là khung (`.gitkeep`), chưa có schema message hay mã nguồn UI/worker.
- **Extension $\rightarrow$ Backend REST (`/api/v1`)**: Service Worker (`background/messaging/`) là nơi duy nhất gọi HTTP backend, đính kèm header `X-Session-Token` (trừ `POST /api/v1/client-sessions`).

| Luồng / Feature Extension | Message nội bộ cần có (dự kiến) | REST Endpoint Backend (OpenAPI) | Trạng thái trên `Nam_branch` |
| --- | --- | --- | --- |
| **UC01** Bật/tắt & nhận diện Portal (`content/portal-adapters`) | `PORTAL_DETECT_CONTEXT`, `SIDEBAR_TOGGLE` | Không gọi backend | Khung `.gitkeep` |
| **UC02** Phiên ẩn danh & Consent (`features/consent`, `background/storage`) | `SESSION_INIT`, `CONSENT_GET`, `CONSENT_UPDATE`, `SESSION_REVOKE` | `POST /api/v1/client-sessions`, `DELETE /api/v1/client-sessions/current`, `GET/PUT /api/v1/consents` | **404** (chưa triển khai route + lệch prefix `/api/v1/auth`) |
| **UC02, 04, 05** Đồng bộ, tìm kiếm & tóm tắt tài liệu (`features/documents`, `content/extractors`) | `PORTAL_EXTRACT_DOC`, `DOC_SYNC`, `DOC_SEARCH`, `DOC_SUMMARIZE` | `POST /api/v1/documents/sync`, `GET /api/v1/documents`, `GET /api/v1/documents/search`, `GET /api/v1/documents/{id}/chunks/{chunk_id}`, `POST /api/v1/documents/summarize` | **Đã có route (5/5)**; chạy qua test DB thật OK, nhưng server runtime trả **503** do `factory.py` chưa nối adapter `DOCUMENT_AUTH`/`AI`/`CHAT` |
| **UC03** Chat & RAG có trích dẫn (`features/chat`) | `CHAT_CREATE_SESSION`, `CHAT_SEND_MESSAGE`, `CHAT_LIST_MESSAGES` | `GET/POST /api/v1/chat/sessions`, `GET/POST /api/v1/chat/sessions/{session_id}/messages` | **404** (chưa triển khai route) |
| **UC06, 07** Đánh giá Quiz & gợi ý Comment (`features/quiz-review`, `features/comments`) | `PORTAL_EXTRACT_QUIZ`, `QUIZ_REVIEW_CREATE`, `COMMENT_SUGGEST` | `POST /api/v1/quiz-reviews`, `GET /api/v1/quiz-reviews/{review_id}`, `POST /api/v1/quiz-reviews/{review_id}/comment-suggestions` | **404** (chưa triển khai route; `comments_bp` lệch prefix `/api/v1/comments`) |
| **UC08, 09** Mục tiêu & tính điểm (`features/grade-planning`) | `PORTAL_EXTRACT_GRADES`, `GRADE_GOAL_UPSERT`, `GRADE_CALCULATE` | `GET/POST /api/v1/grade-goals`, `PATCH /api/v1/grade-goals/{goal_id}`, `POST /api/v1/grade-goals/{goal_id}/calculate` | **404** (chưa triển khai route + lệch prefix `/api/v1/grade-planning`) |
| **UC10** Gợi ý ôn tập (`features/recommendations`) | `RECOMMENDATION_ANALYZE`, `RECOMMENDATION_GET` | `POST /api/v1/learning-analyses`, `GET /api/v1/learning-analyses/{analysis_id}` | **404** (chưa triển khai route + lệch prefix `/api/v1/recommendations`) |

---

## 2. Trạng thái thực tế trên nhánh hiện tại

- **Đã hoạt động ở mức API + PostgreSQL/pgvector (`5/22` endpoint):** Nhóm `Documents` đã triển khai đầy đủ kiểm tra `X-Session-Token`, ràng buộc consent/owner, chunking, vector search và summary provenance (`backend/tests/e2e/test_documents_flow.py` đạt `3/3` PASS cùng adapter test).
- **Chưa sẵn sàng cho tích hợp end-to-end (`17/22` endpoint còn `404`):** Các module `auth`, `chat`, `grade_planning`, `quiz_review`, `comments`, `recommendations` mới là Blueprint khung. Bộ kiểm thử tự động (`backend/tests/e2e/`) và Postman collection (`tests/postman/ai_student_assistant.postman_collection.json`) đã viết sẵn theo hợp đồng OpenAPI; **việc kiểm thử tích hợp đầy đủ cho Extension sẽ tiếp tục ngay khi các module kia được hoàn thiện và merge**.
- **Chưa có adapter runtime trong [`factory.py`](../backend/src/student_assistant/factory.py):** Gọi `http://localhost:8000/api/v1/documents/*` có `X-Session-Token` trên container `backend` hiện sẽ trả `503 DOCUMENT_DEPENDENCY_UNAVAILABLE` cho tới khi các adapter `DOCUMENT_AUTH`, `DOCUMENT_AI`, `DOCUMENT_CHAT` được gắn vào `create_app()`.

---

## 3. Lưu ý quan trọng cho Extension khi ghép với Backend

1. **Prefix đường dẫn phải theo OpenAPI (`/api/v1/...`), không gọi theo prefix khung hiện tại:**
   - Khi merge các nhánh backend, backend cần đổi `url_prefix` trong [`api/__init__.py`](../backend/src/student_assistant/api/__init__.py) cho `auth_bp` (`/api/v1/auth` $\rightarrow$ `/api/v1`), `grade_planning_bp` (`/api/v1/grade-planning` $\rightarrow$ `/api/v1`), `recommendations_bp` (`/api/v1/recommendations` $\rightarrow$ `/api/v1`), và `comments_bp` (gắn dưới `/api/v1/quiz-reviews/...`). Extension chỉ nên gọi đúng URL chuẩn OpenAPI.
2. **Quản lý `X-Session-Token` và cô lập phiên:**
   - Service Worker lưu `session_token` cục bộ sau `POST /api/v1/client-sessions`, gửi qua header `X-Session-Token` ở mọi request khác. Khi nhận `401` hoặc người dùng đổi tài khoản Portal/logout, xóa ngay token cục bộ và gọi `DELETE /api/v1/client-sessions/current`. Không thu thập mật khẩu/cookie Portal hay API key AI.
3. **Đồng bộ tài liệu (`POST /api/v1/documents/sync`) từ Content Script:**
   - Chỉ trích xuất DOM sau khi kiểm tra consent UC02. Ưu tiên gửi JSON (`raw_text` hoặc `sections` kèm `location_label` để hiển thị trích dẫn chính xác, giới hạn `250.000` ký tự) hoặc file `.txt` (`<= 8 MiB`). Tránh gửi file `.pdf` qua `multipart/form-data` vì backend hiện chưa cài `pypdf` (sẽ trả `503 PDF_READER_UNAVAILABLE`).
4. **Truyền phạm vi tài liệu tường minh khi Search / RAG:**
   - `GET /api/v1/documents/search` và `POST /api/v1/chat/sessions/{id}/messages` (`COURSE_CONTEXT`) yêu cầu Extension kiểm tra quyền truy cập Portal hiện tại và truyền `document_id` hoặc `document_ids` (nếu thiếu sẽ nhận `422 DOCUMENT_SCOPE_REQUIRED`).
5. **Hiển thị minh bạch trạng thái từ Backend & xử lý lỗi:**
   - UI Sidebar cần phân biệt rõ dữ liệu Portal chính thức với kết quả AI thông qua các cờ `is_partial_content`, `coverage_note`, `answer_status == "INSUFFICIENT_CONTEXT"`, `has_external_knowledge`, `external_knowledge_note`.
   - Backend `documents` trả JSON `{"error_code", "message"}`; tuy nhiên [`errors.py`](../backend/src/student_assistant/errors.py) chưa có handler toàn cục nên lỗi `404`/`500` ở Flask hiện có thể trả HTML — client trong `background/messaging/` cần kiểm tra `Content-Type` trước khi parse JSON.
