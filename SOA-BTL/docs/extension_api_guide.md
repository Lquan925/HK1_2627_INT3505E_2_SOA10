# Hướng dẫn Giao tiếp Extension – Backend & Hợp đồng Tích hợp (`Nam_branch`)

Tài liệu này mô tả luồng giao tiếp giữa Chrome Extension **UET StudyMate** (`extension/`) và Backend Flask (`/api/v1`), trạng thái tích hợp thực tế sau khi merge `origin/main` (`f2b08e3`), cùng các điểm cần lưu ý khi chạy demo. Chi tiết đối chiếu từng endpoint xem tại [`api_contract_audit.md`](api_contract_audit.md) và đặc tả OpenAPI [`openapi.yaml`](../backend/openapi/openapi_modular/openapi_modular/openapi.yaml).

---

## 1. Luồng giao tiếp & Endpoint Backend Extension sử dụng

Theo [`extension/README.md`](../extension/README.md) và [`architecture.md`](architecture.md), giao tiếp đi theo 2 chặng tách biệt:
- **Nội bộ Extension (Manifest V3 — thuần HTML/CSS/JS):** `sidebar/app.js` $\leftrightarrow$ `background/service-worker.js` (`background/api-client.js`, `background/portal.js`, `background/pdf-download.js`) $\leftrightarrow$ `content/portal-extractor.js` (`portal-policy.js`). Không đặt `X-Session-Token` hay API key AI trong content script hoặc trang Portal.
- **Extension $\rightarrow$ Backend REST (`/api/v1`):** Service Worker gọi HTTP tới `http://127.0.0.1:8000/api/v1` (hoặc `8001` khi dùng `demo_server.py`), tự động đính kèm header `X-Session-Token` lưu trong `chrome.storage.local` (trừ `POST /api/v1/client-sessions`).

| Luồng / Feature Extension | Thành phần Extension | REST Endpoint Backend (OpenAPI) | Trạng thái sau merge `f2b08e3` |
| --- | --- | --- | --- |
| **UC01** Nhận diện trang Portal & đọc nội dung/PDF | `content/portal-extractor.js`, `background/portal.js`, `background/pdf-download.js` | Đọc cục bộ theo lệnh **Đọc trang** (`PORTAL_READ`), chỉ gửi lên backend sau khi người dùng xác nhận | **Đã triển khai** (65/65 unit test JS PASS) |
| **UC02** Phiên ẩn danh & Consent | `background/service-worker.js`, `sidebar/app.js` | `POST /api/v1/client-sessions`, `DELETE /api/v1/client-sessions/current`, `GET/PUT /api/v1/consents` | **Đã tích hợp & PASS E2E** |
| **UC02, 04, 05** Đồng bộ, tìm kiếm & tóm tắt tài liệu | `sidebar/features/documents/`, `background/pdf-download.js` | `POST /api/v1/documents/sync`, `GET /api/v1/documents`, `GET /api/v1/documents/search`, `GET /api/v1/documents/{id}/chunks/{chunk_id}`, `POST /api/v1/documents/summarize` | **Đã tích hợp & PASS live Gemini** (đã có `DOCUMENT_CHAT` & `pypdf`) |
| **UC03** Chat GENERAL & RAG có trích dẫn | `sidebar/features/chat/model.js` | `GET/POST /api/v1/chat/sessions`, `GET/POST /api/v1/chat/sessions/{session_id}/messages` | **Đã tích hợp & PASS live Gemini** |
| **UC06, 07** Review Quiz & Gợi ý Comment | `sidebar/features/quiz-review/model.js` | `GET/POST /api/v1/quiz-reviews`, `GET /api/v1/quiz-reviews/{review_id}`, `POST /api/v1/quiz-reviews/{review_id}/comment-suggestions` | **Đã tích hợp & PASS live Gemini** |
| **UC08, 09** Mục tiêu & dự tính điểm | `sidebar/features/grade-planning/model.js` | `GET/POST /api/v1/grade-goals`, `PATCH /api/v1/grade-goals/{goal_id}`, `POST /api/v1/grade-goals/{goal_id}/calculate` | **Đã tích hợp & PASS live** |
| **UC10** Phân tích điểm yếu & gợi ý ôn tập | `sidebar/features/recommendations/model.js` | `GET/POST /api/v1/learning-analyses`, `GET /api/v1/learning-analyses/{analysis_id}` | **Đã tích hợp & PASS E2E** |

---

## 2. Kết quả kiểm chứng hiện tại

- **Backend (`tests/unit` + `tests/integration` trên SQLite & PostgreSQL/pgvector):** **745/745 PASS**.
- **Backend E2E (`tests/e2e` trên PostgreSQL/pgvector thật):** **19/19 PASS** (phủ đủ 7 nhóm nghiệp vụ).
- **Chrome Extension (`extension/`: `node --test`):** **65/65 PASS** (kiểm tra allowlist route, bảo mật token, thu hồi consent, tải PDF từ `s3.evgcloud.net`, xử lý lỗi 401/403/timeout).

---

## 3. Lưu ý quan trọng khi chạy Extension với Backend

1. **Cấu hình một cổng `http://127.0.0.1:8000` qua Docker Compose:**
   - Điền `GEMINI_API_KEY` vào `SOA-BTL/.env` (cùng `LLM_PROVIDER=gemini`, `EMBEDDING_PROVIDER=gemini`, `EMBEDDING_DIMENSIONS=1536`) và bật `LOCAL_DEMO_ENABLED=true`, `LOCAL_DEMO_OWNER_ID=*`, `LOCAL_DEMO_COURSE_IDS=*`, rồi chạy `docker compose up -d --build backend`.
   - Chế độ `LOCAL_DEMO_ENABLED=true` chỉ dùng trình diễn cục bộ trên `127.0.0.1` cho `course_id` dạng số (ví dụ `/courses/7040` trên Portal UET).
2. **Bảo mật & quyền riêng tư trong Extension:**
   - Token ứng dụng chỉ lưu trong `chrome.storage.local` của Service Worker; không thu thập mật khẩu, cookie hay token đăng nhập Portal.
   - Khi tải PDF trên Portal UET chuyển hướng sang `s3.evgcloud.net`, Chrome sẽ hỏi quyền tùy chọn một lần — cần bấm **Allow** để đồng bộ file PDF (`<= 8 MiB`).
   - Khi thu hồi consent (`is_granted: false`), backend chặn ngay `403` cho cả lịch sử chat/quiz/analysis cũ và sidebar tự xóa nội dung đang hiển thị.
3. **Minh bạch phản hồi AI:**
   - Sidebar hiển thị rõ các cờ phân biệt dữ liệu Portal với nhận định AI: `is_partial_content`, `coverage_note`, `answer_status == "INSUFFICIENT_CONTEXT"`, `has_external_knowledge`, `external_knowledge_note`, `assessment_status` (`COMPLETE`/`PARTIAL`/`QUALITATIVE_ONLY`), `disclaimer`, và `observed_evidence` vs `ai_inference`.
