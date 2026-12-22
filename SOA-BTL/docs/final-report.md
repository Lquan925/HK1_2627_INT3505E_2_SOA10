# Báo cáo Cuối kỳ — Dự án AI Student Assistant (SOA-BTL)

- **Học phần:** Kiến trúc Hướng dịch vụ (INT3505E) — Nhóm SOA10
- **Phiên bản phát hành (Final Release):** `v1.0.0`
- **Hợp đồng API:** OpenAPI `3.0.3` ([openapi.yaml](../backend/openapi/openapi_modular/openapi_modular/openapi.yaml) | [openapi.bundled.yaml](../backend/openapi/openapi.bundled.yaml)) — `19` paths, `23` operations
- **Tài liệu kỹ thuật liên quan:** [API Lifecycle Plan](lifecycle-plan.md) · [Quickstart & DX Guide](quickstart.md) · [Security Review Report](security-review.md) · [Load Test Report (Locust)](testing/load-test-report.md) · [Database ERD](database.md) · [API Contract Audit](api_contract_audit.md) · [Evidence JSON](final-defense/evidence.json)

---

## 1. Tổng quan & Đối chiếu Phạm vi MVP với Kết quả Cuối kỳ

| Use Case / Thành phần | Phạm vi MVP ban đầu | Kết quả kỹ thuật đạt được (`v1.0.0`) | Trạng thái |
| --- | --- | --- | --- |
| **UC01 — Extension & Phiên ẩn danh** | Sidebar bật/tắt trên Portal, xác thực qua `X-Session-Token` | Hoàn thiện Chrome Extension MV3 (`UET StudyMate`), bổ sung **Bearer JWT HS256 (TTL 15 phút)**, endpoint làm mới `POST /api/v1/client-sessions/current/token`, cơ chế **proactive single-flight refresh** trong Service Worker, vẫn giữ tương thích ngược `X-Session-Token`. | **Vượt mục tiêu** |
| **UC02 — Quản lý Consent** | Cấp/sửa/thu hồi quyền theo `(data_category, purpose, scope)` | Triển khai `GET/PUT /api/v1/consents` (upsert idempotent), kiểm tra sống bằng SQL `EXISTS` (`consent_clause`) kết hợp CHECK constraint `ck_data_consents_category_purpose` và deferred trigger DB; thu hồi có hiệu lực tức thì. | **Hoàn thành 100%** |
| **UC03 — Chat & RAG** | Chat `GENERAL` và `COURSE_CONTEXT` có trích dẫn | 4 endpoint Chat lưu lịch sử + snapshot `chat_citations`, tách bạch `has_external_knowledge`, chống bịa đặt (`INSUFFICIENT_CONTEXT`), chống prompt injection qua Structured Outputs JSON Schema. | **Hoàn thành 100%** |
| **UC04 — Đồng bộ & Tìm kiếm tài liệu** | Sync text/PDF, tạo embedding, tìm kiếm ngữ nghĩa, xem chunk | `POST /documents/sync` hỗ trợ JSON (`≤ 4 MiB`) và multipart `.txt`/`.pdf` (`≤ 8 MiB`, kiểm tra magic bytes `%PDF-` qua `pypdf`), lưu vector 1536 chiều (`pgvector`) theo `active_index_generation`, `GET /documents/search`, `GET /documents/{id}/chunks/{cid}`. | **Hoàn thành 100%** |
| **UC05 — Tóm tắt tài liệu** | Tóm tắt `SHORT`/`DETAILED` theo chủ đề | `POST /documents/summarize` ghép `DocumentChatAdapter` lưu lịch sử tóm tắt vào mô hình Chat và kiểm tra `checked_citations` buộc 100% trích dẫn khớp nguyên văn chunk gốc. | **Hoàn thành 100%** |
| **UC06 — Đánh giá tham khảo Quiz** | Đánh giá quiz đã chấm, không bịa điểm khi thiếu rubric | `GET/POST /quiz-reviews`, `GET /quiz-reviews/{id}`; ép `ai_estimated_points = null` khi thiếu `correct_answer_or_rubric`, chỉ đánh giá định tính và đính kèm disclaimer tham khảo. | **Hoàn thành 100%** |
| **UC07 — Gợi ý Comment** | Sinh nháp comment lịch sự (stateless), sinh viên tự gửi | `POST /quiz-reviews/{id}/comment-suggestions` theo `purpose` (`REQUEST_REGRADE`/`ASK_EXPLANATION`) và `tone` (`CONCISE`/`FORMAL`/`DETAILED`); không lưu bảng riêng, không tự gửi lên Portal. | **Hoàn thành 100%** |
| **UC08 & UC09 — Mục tiêu & Dự tính điểm** | Tạo/sửa mục tiêu và tính điểm cần đạt theo trọng số | 4 endpoint `grade-goals` + `calculate` dùng `Decimal` (tránh sai số float IEEE 754), bắt lỗi tổng trọng số ≠ 100 (`422 INVALID_GRADE_WEIGHTS`), phát hiện mục tiêu bất khả thi (`is_feasible: false`). | **Hoàn thành 100%** |
| **UC10 — Phân tích & Gợi ý ôn tập** | Phân tích điểm yếu từ bài làm & tài liệu | `GET/POST /learning-analyses`, `GET /learning-analyses/{id}`; tách bạch `observed_evidence` và `ai_inference`, tự động che (`redact`) tài liệu khi mất consent `COURSE_DOCUMENTS`. | **Hoàn thành 100%** |
| **Bảo mật biên & Vận hành** | Xác thực cơ bản, Docker Compose | Bổ sung **Sliding-Window Rate Limiter (`429`)**, HTTP Security Headers, Structured Audit Logging (`X-Request-ID` + `SecretRedactingFilter`), Input Validation Hardening, bộ test **818 Backend + 67 Extension**. | **Vượt mục tiêu** |

---

## 2. Tổng kết Kiến trúc Kỹ thuật

### 2.1. Kiến trúc Modular Monolith theo định hướng SOA & Adapter Pattern
- **Tổ chức theo 7 module nghiệp vụ độc lập:** `auth`, `documents`, `chat`, `quiz_review`, `comments`, `grade_planning`, `recommendations` dưới `backend/src/student_assistant/modules/`. Mỗi module tách rõ 4 lớp: `api.py` (HTTP Blueprint), `schemas.py` (validation & serialization), `service.py` (nghiệp vụ & giao dịch), `repository.py` / `models.py` (truy vấn SQLAlchemy).
- **Dependency Injection qua Application Factory (`factory.py`):** Các phụ thuộc liên module và hạ tầng ngoài được nối qua 5 adapter chuẩn hóa trong `app.config`: `CHAT_AUTH`, `DOCUMENT_AUTH`, `DOCUMENT_AI`, `DOCUMENT_CHAT` (`summary_adapter.py`) và `PORTAL_ACCESS`. Thiết kế này cho phép:
  - Đổi nhà cung cấp AI (**Google Gemini**, **OpenAI**, **Ollama local**) hoàn toàn qua biến môi trường (`LLM_PROVIDER`, `EMBEDDING_PROVIDER`) mà không sửa code nghiệp vụ.
  - Thay thế `PORTAL_ACCESS` bằng bộ xác minh ghi danh thật của trường trong tương lai mà không ảnh hưởng các module khác.
  - Cô lập toàn bộ bài test unit/integration/E2E bằng stub nhẹ, đảm bảo kiểm thử nhanh và ổn định.
- **Đối chiếu hợp đồng OpenAPI (`route_audit`):** `23/23` operations khai báo trong `openapi_modular/` khớp hoàn toàn với Flask `url_map` (`missing: 0`), được gộp tự động bằng `backend/scripts/bundle_openapi.py` và phục vụ trực tiếp trên Swagger UI `/docs/`.

### 2.2. Thiết kế Cơ sở dữ liệu & Toàn vẹn Dữ liệu (PostgreSQL 17.12 + `pgvector 0.8.7`)
- **Mô hình 18 bảng theo ERD (`0001_initial`):** Toàn bộ khóa chính dùng `UUID`, mốc thời gian dùng `timestamptz`, điểm số và trọng số dùng kiểu `NUMERIC` (ánh xạ sang `Decimal` trong Python để tránh sai số làm tròn khi tính điểm trung bình có trọng số).
- **Ràng buộc toàn vẹn ở tầng Database:**
  - CHECK constraints đối chiếu kép với tầng ứng dụng (`ck_data_consents_category_purpose`, `ck_client_sessions_expiry`, `ck_client_sessions_revocation`).
  - Hai **Partial Unique Index** trên `grade_goals` để đảm bảo tính duy nhất cho cả mục tiêu toàn môn (`quiz_group_id IS NULL`) lẫn mục tiêu theo từng nhóm quiz (`quiz_group_id IS NOT NULL`).
  - **Deferred Triggers** kiểm tra tính nhất quán giữa `data_consents.scope_type` (`SELECTED_COURSES` vs `ALL_AUTHORIZED_COURSES`) và bảng con `consent_courses` tại thời điểm `COMMIT`.
- **Quản lý thế hệ chỉ mục vector (`active_index_generation`):** Mỗi lần đồng bộ lại tài liệu hoặc thay đổi model embedding sẽ sinh một UUID `index_generation` mới trong `document_chunks` và cập nhật `documents.active_index_generation`. Các chunk cũ đang được `chat_citations` tham chiếu vẫn được giữ nguyên (ràng buộc bảo toàn nguồn), giúp lịch sử hội thoại cũ không bao giờ bị gãy trích dẫn.

### 2.3. Kiến trúc Bảo mật Đa lớp (Defense-in-Depth)
Chi tiết kiểm chứng đầy đủ nằm tại [docs/security-review.md](security-review.md) và bằng chứng [security-demo-evidence.json](test-results/security-demo-evidence.json):
1. **Lớp biên HTTP (`shared/rate_limit.py`, `shared/security.py`):**
   - **Sliding-Window Rate Limiter** an toàn đa luồng (`threading.Lock`, phù hợp Waitress 4 threads), chia 4 hạn mức: `session_create` (20 req/phút theo IP), `token_refresh` (30 req/phút), `ai_workload` (30 req/phút bảo vệ quota Gemini/OpenAI), `general_api` (120 req/phút). Chống IP spoofing (`RATE_LIMIT_TRUST_PROXY=false`), chống xoay JWT để nhân bội quota (khóa đếm gắn theo `sess:<client_session_id>`), giới hạn tối đa 10.000 key chống cạn RAM, trả chuẩn `429 RATE_LIMITED` kèm `Retry-After` và `X-RateLimit-*`.
   - **Security Headers:** Đính kèm `Cache-Control: no-store`, `Pragma: no-cache` cho mọi `/api/*` (ngăn cache token và dữ liệu học tập), cùng `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`.
   - **Payload Size Limits:** Đặt `request.max_content_length` theo từng nhóm endpoint (`16–32 KiB` cho Chat, `64 KiB` cho Consents/Comments, `128 KiB` cho Grade Calculate, `512 KiB` cho Quiz/Recommendations, `4 MiB` cho Document JSON, `8 MiB` cho multipart PDF).
2. **Lớp Xác thực (`shared/jwt.py`, `shared/auth.py`):**
   - `session_token` sinh bằng `secrets.token_urlsafe(32)` (256-bit entropy), chỉ lưu `SHA-256` hash trong DB.
   - **Bearer JWT HS256** cài đặt bằng thư viện chuẩn Python: yêu cầu `JWT_SECRET ≥ 32 bytes`, xác minh chữ ký constant-time (`hmac.compare_digest`) trước khi giải mã JSON, chặn `alg: none`, chặn ký tự non-ASCII (trả `401` thay vì `500`), chặn bẫy kiểu `bool` của Python trên `exp`/`iat`, từ chối `400 AMBIGUOUS_SESSION_TOKEN` khi gửi xung đột `Authorization` và `X-Session-Token`.
   - **Thu hồi tức thì:** Sau khi xác minh chữ ký JWT, backend luôn truy vấn `find_active_session_by_id()` với `populate_existing=True`; khi gọi `DELETE /client-sessions/current`, cả `session_token` lẫn JWT còn hạn 15 phút đều bị chặn `401` ngay lập tức.
3. **Lớp Phân quyền & Chống TOCTOU:**
   - **Owner Isolation (chống IDOR):** Mọi truy vấn lọc theo `client_session_id == current_owner_id()`; truy cập chéo phiên trả `404`/`403` không tiết lộ sự tồn tại tài nguyên.
   - **Live Consent & Chống TOCTOU quanh AI:** Biểu thức SQL `EXISTS` (`consent_clause`) kiểm tra quyền trực tiếp trong DB. Trước khi gọi AI provider, service thực hiện `db.session.rollback()` để không giữ kết nối DB nhàn rỗi, và ngay sau khi AI phản hồi, backend tái kiểm tra `is_active_session` + `require_consent` trước khi ghi/trả kết quả.
4. **Lớp Đầu vào, AI Guardrails & Audit Logging (`logging.py`):**
   - Chặn NUL byte (`\x00`), chặn integer overflow (>4300 chữ số), kiểm tra magic bytes `%PDF-`.
   - Đóng gói dữ liệu sinh viên vào JSON tách biệt `systemInstruction`, ép Structured Outputs JSON Schema (`additionalProperties: false`), bắt buộc `checked_citations` khớp nguyên văn chunk nguồn.
   - Structured JSON Audit Logging gắn `X-Request-ID` và bộ lọc `SecretRedactingFilter` tự động che mọi token/API key.
5. **Bảo vệ phía Chrome Extension MV3 (`extension/src/`):**
   - Khóa CSP `script-src 'self'; object-src 'none'; base-uri 'none'`, chỉ cấp `optional_host_permissions` cho `https://s3.evgcloud.net/*` khi người dùng xác nhận đồng bộ PDF, không đọc cookie/mật khẩu Portal.
   - `service-worker.js` kiểm tra hạn `exp` của JWT cục bộ và thực hiện **proactive single-flight refresh** (`POST /client-sessions/current/token`) trước khi gửi request — đảm bảo không bao giờ tự retry mutation (`POST`) gây trùng lặp dữ liệu.

### 2.4. Phân tích Kỹ thuật Chuyên sâu từng Module

#### 1. Module `auth` (`modules/auth/`, `shared/auth.py`, `shared/jwt.py`)
- **Bảng dữ liệu sở hữu:** `client_sessions`, `data_consents`, `consent_courses`.
- **Cơ chế phiên & hai lớp token song song:** `service.create_client_session()` sinh token opaque 256-bit bằng `secrets.token_urlsafe(32)`, băm `SHA-256` trước khi ghi `client_sessions.token_hash` (TTL mặc định 30 ngày). Đồng thời `issue_access_token_details()` ký JWT HS256 ngắn hạn (TTL `900s`, không vượt quá `session.expires_at`) chứa `sub`, `iss`, `iat`, `exp`. Endpoint `POST /client-sessions/current/token` cho phép đổi `session_token` (hoặc JWT còn hạn) lấy JWT mới mà không tạo `client_session_id` mới.
- **Quản lý Consent & tính nhất quán giao dịch:** `PUT /consents` là thao tác upsert idempotent theo khóa `(client_session_id, data_category, purpose)`. Trong `service.update_consent()`, việc ghi `DataConsent` và gọi `repository.replace_courses()` chạy trong **cùng một transaction** để đáp ứng deferred trigger của PostgreSQL (chặn `SELECTED_COURSES` rỗng hoặc `ALL_AUTHORIZED_COURSES` có danh sách môn). Hàm dùng chung `consent_clause()` sinh biểu thức SQL `EXISTS` tương quan (`correlate_except`) cho toàn bộ module khác tái sử dụng.

#### 2. Module `documents` (`modules/documents/`, `integrations/embeddings.py`)
- **Bảng dữ liệu sở hữu:** `documents`, `document_access`, `document_chunks`.
- **Trích xuất văn bản an toàn (`extraction.py`):** Hỗ trợ `.txt` (giải mã `utf-8-sig`, chặn `\x00`) và `.pdf` (kiểm tra magic bytes `%PDF-`, từ chối PDF mã hóa qua `pypdf`, giới hạn tối đa `8 MiB`, `500` trang, `1 MiB` stream mỗi trang và tổng `250.000` ký tự; tự động gắn cờ `is_partial_content = true` và giữ nguyên nhãn `Trang N` khi nội dung bị cắt).
- **Lập chỉ mục vector & chống race condition (`service.py`, `vector_repository.py`):** Văn bản sau khi chia chunk được gửi tới `EmbeddingClient.embed_texts()` theo từng lô `BATCH_SIZE = 32` (hỗ trợ Gemini `gemini-embedding-001` 1.536 chiều, OpenAI `text-embedding-3-*` và Ollama). Trước khi ghi DB, `lock_sync_target()` khóa dòng mục tiêu và kiểm tra `active_index_generation` (trả `409 DOCUMENT_SYNC_CONFLICT` nếu có tiến trình đồng bộ khác vừa cập nhật). Nếu nội dung và hồ sơ embedding trùng khớp, hệ thống trả `200 OK` (no-op) mà không gọi lại AI.
- **Tóm tắt có kiểm chứng trích dẫn (`summary.py` + `DocumentChatAdapter`):** Thu thập các chunk liên quan tối đa `24.000` ký tự (`MAX_CONTEXT_CHARS`), gọi `LLMClient.summarize_excerpts()`, sau đó `build_citations()` kiểm tra bắt buộc `1–10` trích dẫn, mỗi `quote` (`≤ 300` ký tự) phải khớp **nguyên văn** (`quote in chunk.content`) trước khi lưu lịch sử tóm tắt vào mô hình Chat.

#### 3. Module `chat` (`modules/chat/`, `integrations/llm.py`)
- **Bảng dữ liệu sở hữu:** `chat_sessions`, `chat_messages`, `chat_citations`, `message_documents`.
- **Tách biệt luồng `GENERAL` và `COURSE_CONTEXT`:** `GENERAL` không truy vấn tài liệu Portal và đánh dấu `has_external_knowledge = true`. `COURSE_CONTEXT` khóa phạm vi theo `course_id` gắn cố định trên `ChatSession` (không tin `course_id` từ body câu hỏi).
- **Pipeline RAG chống bịa đặt (`rag.py`, `service.py`):**
  1. `require_documents()` lọc tài liệu thuộc đúng `owner_id`, `course_id`, consent `KNOWLEDGE_QA` còn hiệu lực, `PORTAL_ACCESS` hợp lệ và `index_status == "INDEXED"`.
  2. `require_profile()` đối chiếu `embedding_model` và `vector_dims(embedding)` trong DB khớp với profile embedding hiện tại (tránh so sánh vector khác không gian).
  3. Tạo vector câu hỏi (`question_embedding`), truy vấn top `RETRIEVAL_LIMIT = 24` chunks qua `vector_repository`, gọi `LLMClient` với `ANSWER_SCHEMA` (Structured Outputs).
  4. `check_sources()` tái kiểm tra `(active_index_generation, source_revision)` sau khi AI trả lời (trả `409 DOCUMENT_CHANGED` nếu tài liệu vừa bị sửa giữa chừng), sau đó lưu `ChatMessage`, `MessageDocument` và snapshot `ChatCitation`.

#### 4. Module `quiz_review` (`modules/quiz_review/`)
- **Bảng dữ liệu sở hữu:** `quiz_reviews`, `quiz_review_items`.
- **Validation & Chống bịa điểm (`schemas.py`, `service.py`):** Chỉ chấp nhận `quiz_status == "GRADED"`, giới hạn `1–200` câu hỏi, kiểm tra không trùng `question_number`, điểm nằm trong `[0, max_points]`. Nếu câu hỏi không có `correct_answer_or_rubric`, hệ thống ép `ai_estimated_points = null` (chỉ đánh giá định tính và ghi rõ `assessment_limitations`). Khi có đáp án/rubric, phát hiện lệch điểm với ngưỡng `DISCREPANCY_TOLERANCE = Decimal("0.01")`, luôn gắn `QUIZ_DISCLAIMER` khẳng định chỉ mang tính tham khảo.
- **Chống TOCTOU:** Thực hiện `db.session.rollback()` trước khi gọi LLM để giải phóng connection DB, rồi tái xác minh `is_active_session()` và `_require_portal_consents()` (`QUIZ_SUBMISSIONS`, kèm `GRADE_BOOK` nếu có điểm tổng Portal) ngay trước khi commit.

#### 5. Module `comments` (`modules/comments/`)
- **Thiết kế Stateless:** Không sở hữu bảng DB riêng; gắn endpoint `POST /api/v1/quiz-reviews/{review_id}/comment-suggestions` trên `quiz_reviews_bp`.
- **Nghiệp vụ kiểm soát ngữ điệu (`service.py`, `schemas.py`):** Truy xuất `QuizReview` thuộc `owner_id`, kiểm tra consent `COMMENT_SUGGESTION`, gom ngữ cảnh các câu hỏi được chọn (`question_numbers`) cùng `student_note` (≤ 2.000 ký tự), gọi `LLMClient.complete_structured()` theo `COMMENT_SCHEMA` với `purpose` (`REQUEST_REGRADE`/`ASK_EXPLANATION`) và `tone` (`CONCISE`/`FORMAL`/`DETAILED`). Chỉ trả nháp văn bản kèm lưu ý sinh viên tự kiểm duyệt và tự gửi trên Portal.

#### 6. Module `grade_planning` (`modules/grade_planning/`)
- **Bảng dữ liệu sở hữu:** `grade_goals`.
- **Tính toán chính xác bằng `Decimal` (`service.py`, `schemas.py`):** Mọi phép tính đều dùng `Decimal` thay vì `float` để tránh sai số làm tròn. `create_goal()` kiểm tra trùng phạm vi (đồng bộ với 2 partial unique index DB cho `COURSE_FINAL` và `QUIZ_AVERAGE`).
- **Thuật toán dự tính điểm Stateless (`calculate_grade`):** Kiểm tra tổng `weight_percent == Decimal("100")` (`422 INVALID_GRADE_WEIGHTS`), bắt thiếu `earned_score` ở thành phần đã hoàn thành (`422 INSUFFICIENT_GRADE_DATA`), tính chính xác điểm trung bình cần đạt ở các thành phần còn lại, tự động gắn `is_feasible = false` khi điểm cần vượt quá `max_scale` và không bao giờ tự giả định trọng số các bài quiz bằng nhau. `list_goals()` ẩn động các mục tiêu nguồn `PORTAL` khi mất consent `GRADE_PLANNING`.

#### 7. Module `recommendations` (`modules/recommendations/`)
- **Bảng dữ liệu sở hữu:** `knowledge_topics`, `learning_analyses`, `learning_evidence`, `learning_recommendations`, `analysis_documents`.
- **Tách bạch Bằng chứng & Suy luận (`service.py`):** `_verify_documents()` kiểm tra đồng thời consent `("COURSE_DOCUMENTS", "LEARNING_ANALYSIS")`, `DocumentAccess.access_status == "ALLOWED"` và `PORTAL_ACCESS`. Schema AI bắt buộc mỗi đề xuất phải có cả `observed_evidence` (mảng chuỗi dẫn chứng thực từ `evidence`, tối thiểu 1 mục) và `ai_inference` (suy luận & lộ trình ôn tập). Khi sinh viên thu hồi consent `COURSE_DOCUMENTS` nhưng vẫn giữ `QUIZ_SUBMISSIONS`, các API đọc (`get_analysis`, `list_analyses`) tự động che (`redact`) `related_document_id` và `related_document_title`.

#### 8. Module Chrome Extension MV3 (`extension/src/`)
- **Kiến trúc 3 tầng cô lập quyền:**
  - **Sidebar UI (`src/sidebar/features/*`):** Render 7 màn hình chức năng (Consent, Chat, Documents, Quiz Review, Comments, Grade Planning, Recommendations), không bao giờ đọc trực tiếp token (chỉ nhận `publicState` có `hasToken: boolean`).
  - **Background Service Worker (`service-worker.js`, `api-client.js`, `portal.js`, `storage/settings.js`):** Khóa `chrome.storage.local` ở mức `TRUSTED_CONTEXTS`; xác minh nguồn gửi bằng `isTrustedSidebar(sender, runtimeId)`; áp dụng allowlist URL (`127.0.0.1:8000|8001/api/v1`) và 21 route regex; thực hiện **proactive single-flight JWT refresh** trước khi gửi request và giữ worker sống theo vòng đời có giới hạn (`keepAlive` 20s) trong lúc chờ AI phản hồi.
  - **Content Scripts & Portal Adapters (`src/content/portal-adapters/`, `extractors/`):** Tự động nhận diện trang Canvas/UET Portal (`Modules`, `Files`, `Quiz`, `Grades`), giữ grant đọc trang tạm 15 phút gắn theo tab/URL, tải PDF qua `s3.evgcloud.net` sau khi người dùng chấp nhận `optional_host_permissions`, và hủy ngay mọi tác vụ upload đang chạy qua `AbortController` khi người dùng bấm `PORTAL_FORGET`.

---

## 3. Kết quả Kiểm thử Tự động & Đánh giá Hiệu năng Thực nghiệm

Toàn bộ số liệu dưới đây được trích xuất từ bằng chứng thực thi thực tế tại [docs/final-defense/evidence.json](final-defense/evidence.json) (PostgreSQL `17.12`, `pgvector 0.8.7`, Python `3.12.8`, Waitress `3.0.2`, 12 logical CPUs).

### 3.1. Kết quả Test Suite & Độ phủ mã nguồn (Test Coverage)
| Bộ kiểm thử | Pass | Fail | Skip | Độ phủ (Coverage) | Ghi chú môi trường |
| --- | :---: | :---: | :---: | --- | --- |
| **Backend — Unit** | `382` | `0` | `0` | Tổng Backend (`coverage.py 7.6.12`):<br>**Line: `88.24%`** (`3.145 / 3.564`)<br>**Branch: `74.65%`** (`848 / 1.136`) | SQLite + logic thuần (JWT, rate limiter, validation, grade math, AI client parsers) |
| **Backend — Integration** | `417` | `0` | `0` | Theo module trọng tâm:<br>• `chat`: **96.08%** line / 87.79% branch<br>• `auth`: **95.74%** line / 89.29% branch<br>• `documents`: **84.79%** line / 64.95% branch | PostgreSQL 17.12 + pgvector (schema cô lập mỗi lượt chạy, migration upgrade/downgrade) |
| **Backend — E2E** | `19` | `0` | `0` | Bao phủ đủ luồng UC02–UC10 | PostgreSQL thật + AI provider stub |
| **Chrome Extension (`node --test`)** | `67` | `0` | `0` | 100% pass (allowlist, JWT refresh, Portal scope, PDF download) | Node.js ≥ 20, không dependency ngoài |
| **Tổng cộng** | **885** | **0** | **0** | — | Thời gian chạy toàn bộ Backend suite: `265.6s` |

**Phân tích phần chưa được kiểm thử tự động:** (1) Tương tác DOM trên phiên đăng nhập Portal UET thật (do chính sách không lưu thông tin đăng nhập thật vào repo — mới kiểm chứng qua DOM fixture và test thủ công); (2) Tải lớn đồng thời trực tiếp vào Gemini API thật (do giới hạn RPM/TPM của Free Tier).

### 3.2. Kiểm thử Tải thực tế bằng Locust `2.32.6` (Waitress 4 threads + PostgreSQL 17/`pgvector`)
Toàn bộ số liệu kiểm thử tải HTTP cũ (chạy vòng lặp script nhỏ 1–4 client) đã được thay thế hoàn toàn bằng phép đo thực tế xuất trực tiếp từ công cụ chuẩn **Locust `2.32.6`** ([báo cáo chi tiết & biểu đồ](testing/load-test-report.md), kịch bản [locustfile.py](../tests/load/locustfile.py)). Hệ thống chạy trên stack Docker thật **Waitress `--threads=4` + PostgreSQL 17/`pgvector 0.8.7` + Stub AI có độ trễ kiểm soát** (`embed 15ms`, `chat 60ms`, `jitter ±10ms`) mô phỏng đầy đủ hành vi người dùng: tạo phiên Bearer JWT → cấp consent → đồng bộ tài liệu → gọi `GET /api/v2/documents`, `GET /api/v1/documents` (deprecated RFC 8594), `GET /api/v1/documents/search`, `POST /api/v1/grade-goals/{id}/calculate`, `GET /api/v1/consents`, `POST /api/v1/chat/sessions/{id}/messages` (`RAG` & `GENERAL`) và `GET /api/v2/chat/sessions/{id}/messages`.

| Kịch bản Locust | Cấu hình tải | Thời lượng | Tổng Req | Tỷ lệ lỗi | Throughput (RPS) | `p50` (ms) | `p90` (ms) | `p95` (ms) | `p99` (ms) | Báo cáo gốc |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | --- |
| **Tải thường (`normal_10vu`)** | `full` · 10 VU (2/s) | `59.80s` | `632` | `0.00%` | `10.63` | `9` | `150` | `160` | `170` | [HTML](test-results/load/normal_10vu_report.html) · [JSON](test-results/load/normal_10vu_summary.json) |
| **Tải cao (`high_50vu`)** | `full` · 50 VU (10/s) | `59.91s` | `3,116` | `0.00%` | `52.08` | `71` | `210` | `260` | `370` | [HTML](test-results/load/high_50vu_report.html) · [JSON](test-results/load/high_50vu_summary.json) |
| **Stress Test (`stress_100vu`)** | `full` · 100 VU (20/s) | `60.65s` | `4,273` | `0.00%` | `70.54` | `520` | `910` | `1,000` | `1,200` | [HTML](test-results/load/stress_100vu_report.html) · [JSON](test-results/load/stress_100vu_summary.json) |
| **Spike Test (`spike_10_to_100vu`)** | `full` · 10→100→10 VU | `80.45s` | `4,503` | `0.00%` | `56.05` | `360` | `720` | `930` | `1,300` | [HTML](test-results/load/spike_10_to_100vu_report.html) · [JSON](test-results/load/spike_10_to_100vu_summary.json) |
| **Thuần DB (`db_only_50vu`)** | `db_only` · 50 VU (10/s) | `59.83s` | `3,058` | `0.00%` | `51.18` | `7` | `21` | `66` | `99` | [HTML](test-results/load/db_only_50vu_report.html) · [JSON](test-results/load/db_only_50vu_summary.json) |

**Điểm đáng chú ý từ phép đo Locust thực tế:**
- **Tách riêng chi phí DB và AI ở mức 50 VU:** Kịch bản thuần PostgreSQL (`db_only_50vu`) đạt **P50 = `7 ms`**, **P95 = `66 ms`** (`51.18 RPS`, `0%` lỗi), trong khi kịch bản đầy đủ có gọi Stub AI (`high_50vu`) có **P50 = `71 ms`**, **P95 = `260 ms`**.
- **Ngưỡng bão hòa của Waitress 4 threads:** Ở mức **100 VU (`stress_100vu`)**, hệ thống đạt đỉnh **~70.54 RPS** với **0.00% lỗi**, nhưng hàng đợi đẩy **P95 chạm đúng `1,000 ms`** (khớp ngưỡng cảnh báo `P95 > 1s`).
- **Phát hiện lỗi production trên Waitress:** Lần chạy đầu bằng Locust phát hiện `GET /api/v1/documents` trả `HTTP 500` do header `Warning` (RFC 8594) chứa ký tự tiếng Việt vi phạm chuẩn `latin-1` của WSGI; đã sửa sang ASCII trong `shared/deprecation.py` và kiểm chứng 0% lỗi trên toàn bộ 5 kịch bản.

### 3.3. Phân tích Bottleneck `pgvector` & Thực nghiệm Chỉ mục ANN (10.000 vector × 1.536 chiều)
Để nhận diện điểm nghẽn hiệu năng khi dữ liệu tăng trưởng, nhóm đo truy vấn cosine top-10 trên bảng tổng hợp **10.000 vector 1.536 chiều** (`60` lượt đo sau `8` warm-up):

| Kịch bản truy vấn (`pgvector 0.8.7`) | Execution Plan | `p50` (ms) | `p95` (ms) | `recall@10` | Chi phí Index |
| --- | --- | :---: | :---: | :---: | --- |
| **Exact scan toàn bảng (`TRUE`)** | `Seq Scan` | `40.93` | `80.16` | `1.000` | 0 |
| **Exact + Lọc phạm vi (`scope_id = 7`)** | `Bitmap Index Scan` | **`2.41`** | **`5.09`** | **`1.000`** | B-Tree nhỏ |
| **HNSW toàn bảng (`TRUE`)** | `Index Scan (HNSW)` | `7.99` | `10.78` | `0.312` *(dữ liệu đều ngẫu nhiên)* | Build `16.26s`, ~78 MiB |
| **IVFFlat toàn bảng (`TRUE`)** | `Index Scan (IVFFlat)` | `7.11` | `8.30` | `0.337` *(dữ liệu đều ngẫu nhiên)* | Build `0.86s`, ~78 MiB |
| **HNSW + Lọc phạm vi (`scope_id = 7`)** | `Bitmap Index Scan` | **`1.70`** | **`3.05`** | **`1.000`** | ~78 MiB |

**Nhận diện vấn đề hiệu năng & Giải pháp cải tiến:**
1. **Bottleneck 1 — Quét tuần tự `pgvector` khi không lọc phạm vi hẹp:** Khi số lượng chunk trong cùng một phạm vi vượt ngưỡng lớn, `Seq Scan` đẩy `p95` lên `80.16 ms`. **Giải pháp:** Kiến trúc hiện tại luôn ép lọc theo `owner + course + document_ids` (nhờ đó B-Tree `Bitmap Index Scan` giảm `p50` xuống còn **`2.41 ms`** với độ chính xác tuyệt đối `recall@10 = 1.0`). Khi mở rộng quy mô toàn trường và chốt cố định chiều embedding (`1536`), nhóm đã kiểm chứng thành công lệnh `CREATE INDEX CONCURRENTLY` cho **Partial HNSW Index** (`WHERE embedding_model = ... AND vector_dims(embedding) = 1536`) không khóa ghi bảng chính.
2. **Bottleneck 2 — I/O đồng bộ khi gọi AI Provider trên Waitress 4 threads:** Thực nghiệm Locust cho thấy ở `50 VU`, API thuần DB chỉ có `p95 = 66 ms`, nhưng khi thêm luồng AI (kể cả với Stub AI 15–60 ms) và tăng lên `100 VU`, Waitress `--threads=4` bão hòa quanh `~70.5 RPS` và đẩy `p95` lên `1,000 ms` (với AI provider thật có độ trễ 1–5 giây, thread sẽ nghẽn sớm hơn nhiều). **Giải pháp:** Tách tác vụ sync/embedding lớn sang hàng đợi bất đồng bộ (Celery/RQ) hoặc nâng số worker/chuyển ASGI (FastAPI/Uvicorn) kèm streaming SSE ở phiên bản tiếp theo.

---

## 4. Hạn chế còn tồn tại & Bài học Kinh nghiệm

### 4.1. Hạn chế kỹ thuật còn lại
1. **Xác minh ghi danh Portal thật (`PORTAL_ACCESS`):** Chưa có API/OAuth2 chính thức từ nhà trường nên môi trường demo local dùng `LocalDemoPortalAccess` (`LOCAL_DEMO_ENABLED=true` trên `127.0.0.1`). Cần thay bằng verifier chính thức trước khi mở cho nhiều người dùng.
2. **Rate Limiter lưu trên RAM (Single-process):** `shared/rate_limit.py` đáp ứng tốt kiến trúc 1 container Waitress hiện tại, nhưng khi mở rộng nhiều replica cần chuyển kho đếm sang **Redis** (`Flask-Limiter` + Nginx).
3. **Đồng bộ 2 route mở rộng trong OpenAPI:** `route_audit` ghi nhận 2 route danh sách phục vụ Sidebar Extension (`GET /api/v1/quiz-reviews`, `GET /api/v1/learning-analyses`) và mã lỗi `413` ở `POST /documents/sync` đã triển khai ổn định trong code, cần đồng bộ bổ sung vào file OpenAPI ở bản vá `v1.0.1`.
4. **Tự động hóa CI/CD & Độ bền DOM Portal:** Repo chưa gắn GitHub Actions CI để tự chạy `pytest` + `npm test` + `bundle_openapi.py` trên mỗi PR; ngoài ra bộ trích xuất nội dung của Extension phụ thuộc vào cấu trúc DOM Canvas của UET Portal.

### 4.2. Bài học Kinh nghiệm
- **Contract-first giảm tối đa xung đột tích hợp:** Chốt sớm bộ OpenAPI modular (`openapi_modular/`) và script `bundle_openapi.py` giúp 5 thành viên làm song song Backend, Extension và Postman mà không lệch schema.
- **Bảo mật phải thực thi ở tầng dữ liệu, không tin client:** Gắn kiểm tra `revoked_at`, `expires_at` và `consent_clause` trực tiếp vào câu SQL (`EXISTS`) giúp loại bỏ hoàn toàn rủi ro JWT còn hạn vẫn đọc được dữ liệu sau khi thu hồi.
- **Đo đạc thực nghiệm trước khi tối ưu hóa sớm:** Thử nghiệm `pgvector` chứng minh việc thiết kế bộ lọc phạm vi B-Tree chặt theo `owner/course/document_ids` mang lại tốc độ `2.41 ms` (`recall = 100%`) mà không cần gánh chi phí bộ nhớ 78 MiB của HNSW index khi dữ liệu còn ở quy mô vừa.

---

## 5. Lịch sử Phát triển & Đóng góp Cá nhân (Git Contributions)

### 5.1. Các mốc tiến hóa chính của Repository (`16` Pull Requests, `86` Commits)
- **Tuần 10–12 (Thiết kế):** Chốt ERD 18 bảng, thiết kế OpenAPI modular 19 paths, chia module & hợp đồng message Extension (`docs/architecture.md`, `docs/modules.md`).
- **Tuần 13 (MVP — PR #3 → #10):** Dựng Docker Compose + PostgreSQL/`pgvector`, migration `0001_initial`, hoàn thiện Auth/Consent, Documents/Embedding, Chat RAG và Grade Planning (`641` tests PASS).
- **Tuần 14 (Tích hợp đầy đủ — PR #11 → #14):** Tích hợp Gemini 1 API key (LLM + Embedding), hoàn thiện `QuizReviews`, `Comments`, `Recommendations`, ghép `DocumentChatAdapter` cho Summary, hoàn thiện Chrome Extension MV3 đọc Portal & đồng bộ PDF thật (`745+` tests PASS).
- **Tuần 15 (Bảo đảm chất lượng & Final Release `v1.0.0` — PR #15 → #16):** Hoàn thiện & siết bảo mật Bearer JWT + refresh endpoint + Extension auto-refresh; bổ sung Sliding-Window Rate Limiter (`429`), Security Headers, Structured Audit Logging & Security Review; hoàn thiện OpenAPI/Postman examples cho đủ 7 nhóm API; đo đạc Coverage (`88.24%`) & hiệu năng `pgvector`/HTTP; hoàn thiện **API Lifecycle Plan**, **Quickstart/DX Guide** và **Báo cáo cuối kỳ**.

### 5.2. Thống kê Đóng góp Cá nhân (`git shortlog -sn --all`)

| Thành viên | Tài khoản Git | Số commit | Phạm vi kỹ thuật trực tiếp phụ trách |
| --- | --- | :---: | --- |
| **Quân** *(Trưởng nhóm)* | `Lquan925` | **40** | Điều phối kiến trúc & hợp đồng OpenAPI; triển khai Chat/RAG & client AI chung (Gemini/OpenAI/Ollama); hoàn thiện & bảo mật hóa JWT (`jwt.py`, refresh endpoint, Chrome Extension Bearer + proactive refresh); soạn **API Lifecycle Plan**, **Quickstart/DX Guide**, **Báo cáo cuối kỳ** và đóng gói Final Release `v1.0.0`. |
| **Kiên** | `dinhkien0701` | **19** | Thiết kế ERD & database 18 bảng, migration Alembic `0001_initial`, triển khai Auth/Consent & Bearer JWT lõi; hoàn thiện **Security Hardening** (Sliding-Window Rate Limiter `429`, Security Headers, Structured Audit Logging + Secret Redaction, Input Validation), viết [Security Review Report](security-review.md) và script demo bảo mật (`demo_security.py`). |
| **Nam** | `Quách Nhật Nam` | **14** | Đối chiếu hợp đồng API ([api_contract_audit.md](api_contract_audit.md)), xây dựng & chạy bộ kiểm thử hệ thống / E2E trên PostgreSQL, kiểm thử Postman và tổng hợp bằng chứng kiểm thử. |
| **Hưng** | `Hung` | **8** | Triển khai module Documents/Vector (`pgvector`, embedding, search, summary), cập nhật [docs/backlog.md](backlog.md), đo đạc & phân tích hiệu năng HTTP/`pgvector` HNSW/IVFFlat (`evidence.json`) và thiết kế slide bảo vệ. |
| **Tấn** | `tantung6` | **5** | Thiết kế & triển khai nghiệp vụ Grade Planning, Quiz Reviews & Comment Suggestions; bổ sung bộ ví dụ request/response chuẩn cho đủ 7 nhóm API trên OpenAPI & Postman (PR #16) và phối hợp minh họa thay đổi API ảnh hưởng consumer. |
