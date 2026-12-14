# Báo cáo Rà soát Bảo mật (Security Review Report) — AI Student Assistant (`v1.0.0`)

- **Học phần:** Kiến trúc Hướng dịch vụ (INT3505E) — Nhóm SOA10 (Tuần 15 — Mục 2)
- **Phạm vi đánh giá:** Backend REST API (`/api/v1`, 7 module nghiệp vụ), PostgreSQL/`pgvector` schema (18 bảng), tầng tích hợp AI/Portal (`integrations/`) và Chrome Extension MV3 (`UET StudyMate`).
- **Tài liệu & mã nguồn đối chiếu:**
  - Xác thực & JWT: [`shared/auth.py`](../backend/src/student_assistant/shared/auth.py) · [`shared/jwt.py`](../backend/src/student_assistant/shared/jwt.py) · [`modules/auth/`](../backend/src/student_assistant/modules/auth/)
  - Rate Limiting & Security Headers: [`shared/rate_limit.py`](../backend/src/student_assistant/shared/rate_limit.py) · [`shared/security.py`](../backend/src/student_assistant/shared/security.py)
  - Audit Logging & Ẩn bí mật: [`logging.py`](../backend/src/student_assistant/logging.py)
  - Kiểm tra đầu vào & Ranh giới Portal: [`shared/validation.py`](../backend/src/student_assistant/shared/validation.py) · [`integrations/portal.py`](../backend/src/student_assistant/integrations/portal.py)
  - Kịch bản Demo & Kiểm thử tự động: [`scripts/demo_security.py`](../scripts/demo_security.py) · [`tests/unit/test_security_hardening.py`](../backend/tests/unit/test_security_hardening.py) · [`tests/integration/test_security_review.py`](../backend/tests/integration/test_security_review.py)

---

## 1. Tổng quan Kiến trúc Bảo mật Đa lớp (Defense-in-Depth)

Hệ thống xử lý dữ liệu học tập cá nhân của sinh viên (tài liệu môn học, bài làm quiz, bảng điểm, lịch sử hỏi đáp) nên được thiết kế theo nguyên tắc **Privacy & Security by Design**: không thu thập thông tin đăng nhập LMS/Portal của nhà trường, mặc định từ chối truy cập (*fail-closed*), và kiểm chứng quyền ở mọi lớp từ biên HTTP xuống câu lệnh SQL và ràng buộc cơ sở dữ liệu.

```mermaid
flowchart LR
    Ext["Chrome Extension MV3<br/>(Origin & Route Allowlist)"] -->|"Bearer JWT (15m)<br/>hoặc X-Session-Token"| RL["Lớp 1: Biên HTTP<br/>Rate Limiter (429) +<br/>Security Headers + Max Size (413)"]
    RL --> Auth["Lớp 2: Authentication<br/>HMAC-HS256 JWT / SHA-256 Hash<br/>+ Đối chiếu phiên sống trong DB"]
    Auth --> Authz["Lớp 3: Authorization<br/>Owner Isolation (client_session_id)<br/>+ Consent SQL EXISTS + PORTAL_ACCESS"]
    Authz --> Val["Lớp 4: Input & Output Guard<br/>Schema Validation, Chặn NUL/Overflow,<br/>Chống Prompt Injection & Kiểm tra Citation"]
    Val --> DB[("PostgreSQL 17 + pgvector<br/>CHECK Constraints &<br/>Deferred Triggers")]
    Val --> AI["AI Providers (Gemini/OpenAI/Ollama)<br/>Giữ API Key ở Backend, Redact lỗi"]
    RL -.->|"Metadata-only JSON<br/>(SecretRedactingFilter)"| Audit["Audit Logger<br/>(X-Request-ID)"]
```

---

## 2. Đánh giá Cơ chế Xác thực (Authentication)

### 2.1. Phiên ẩn danh & Lưu trữ Băm một chiều (`SHA-256`)
- **Sinh token ngẫu nhiên mật mã:** Khi gọi `POST /api/v1/client-sessions`, backend sinh chuỗi opaque token bằng `secrets.token_urlsafe(32)` (`256-bit` entropy), đủ sức chống vét cạn (brute-force) hoặc đoán định danh phiên.
- **Không lưu plaintext token:** Database chỉ lưu giá trị băm `SHA-256` (`hash_token` trong [`shared/auth.py`](../backend/src/student_assistant/shared/auth.py)) tại cột `client_sessions.token_hash` (có `UNIQUE` constraint và `CHECK length(btrim(token_hash)) > 0`). Ngay cả khi lộ bản sao lưu bảng `client_sessions`, kẻ tấn công không thể khôi phục `session_token` gốc để mạo danh phiên.

### 2.2. Lớp vận chuyển Bearer JWT (`HS256`) & Gia hạn Phiên
- **Thiết kế JWT chặt chẽ ([`shared/jwt.py`](../backend/src/student_assistant/shared/jwt.py)):**
  - **Độ dài khóa tối thiểu:** Chỉ kích hoạt cấp và xác minh JWT khi `JWT_SECRET` đạt tối thiểu **32 byte** (`256-bit`, khớp kích thước khối đầu ra của HMAC-SHA256 theo RFC 7518).
  - **Xác minh chữ ký trước khi giải mã JSON:** `jwt.decode()` kiểm tra định dạng ASCII 3 phần, giới hạn độ dài `≤ 4096` ký tự và so sánh chữ ký bằng `hmac.compare_digest` (thời gian hằng, chống timing side-channel) **trước** khi gọi `base64.urlsafe_b64decode` và `json.loads`, loại bỏ bề mặt tấn công giải mã payload giả mạo.
  - **Chặn hạ cấp thuật toán & sai kiểu dữ liệu:** Kiểm tra tường minh `header == {"alg": "HS256", "typ": "JWT"}` (chặn tuyệt đối `alg: "none"`), kiểm tra `iss == "ai-student-assistant"`, ép `sub` là UUID hợp lệ và chặn bẫy kiểu Python `isinstance(True, int)` trên các trường `exp`, `iat`.
  - **Xử lý an toàn ký tự lạ:** Mọi chuỗi Bearer chứa ký tự Unicode ngoài bảng mã ASCII (ví dụ `Bearer ü.b.c`) đều được bắt gọn và trả `401 UNAUTHORIZED` thay vì gây ngoại lệ `UnicodeEncodeError` (`500`).
- **Chống nhập nhằng thông tin xác thực (`AMBIGUOUS_SESSION_TOKEN`):** Nếu client gửi đồng thời `Authorization: Bearer ...` và `X-Session-Token` với hai giá trị khác nhau (hoặc `Authorization` sai cú pháp kèm `X-Session-Token`), `read_session_token()` từ chối ngay với `400 BAD_REQUEST` thay vì đoán ý client (chống lỗ hổng bất đồng bộ xác thực qua proxy).
- **Thu hồi phiên có hiệu lực tức thì trên cả JWT còn hạn:** JWT trong hệ thống đóng vai trò *short-lived transport credential* (`15 phút`), **không** thay thế trạng thái phiên trong PostgreSQL. Sau khi chữ ký JWT hợp lệ, `find_active_session_by_id()` luôn truy vấn lại DB với `.execution_options(populate_existing=True)` kiểm tra `revoked_at IS NULL AND expires_at > NOW()`. Khi sinh viên gọi `DELETE /api/v1/client-sessions/current` (`204`), mọi Bearer JWT đã cấp trước đó lập tức bị chặn với `401` và endpoint làm mới `POST /api/v1/client-sessions/current/token` cũng từ chối cấp lại token.

---

## 3. Đánh giá Cơ chế Phân quyền & Cô lập Dữ liệu (Authorization)

### 3.1. Cô lập Chủ sở hữu theo Phiên (Owner Isolation — Chống IDOR)
- Mọi bảng nghiệp vụ gốc (`data_consents`, `documents`, `chat_sessions`, `quiz_reviews`, `grade_goals`, `knowledge_topics`, `learning_analyses`) đều gắn khóa ngoại `client_session_id` (`ON DELETE CASCADE`) tới `client_sessions.id`.
- Toàn bộ truy vấn repository lọc trực tiếp theo `client_session_id == current_owner_id()`. Khi Phiên B cố truy cập, chỉnh sửa hoặc tính toán trên UUID tài nguyên của Phiên A (ví dụ `PATCH /api/v1/grade-goals/{goal_a_id}`, `GET /api/v1/documents/{doc_a_id}/chunks/{chunk_id}`, `GET /api/v1/quiz-reviews/{review_a_id}`), hệ thống trả `404 NOT_FOUND` (hoặc `403`), không tiết lộ tài nguyên đó có tồn tại trên hệ thống hay không.

### 3.2. Kiểm soát Consent Thời gian thực (`SQL EXISTS` & Chống Race Condition TOCTOU)
- **Kiểm tra theo bộ 3 `(data_category, purpose, course_id)`:** Hàm `consent_clause()` trong [`shared/auth.py`](../backend/src/student_assistant/shared/auth.py) dựng biểu thức SQL `EXISTS` trực tiếp vào câu truy vấn dữ liệu, yêu cầu đồng thời:
  1. `client_session_id == owner_id`
  2. `data_category` và `purpose` khớp đúng mục đích xử lý (ràng buộc kép ở cả Python `CATEGORY_PURPOSES` và PostgreSQL `ck_data_consents_category_purpose`)
  3. `is_granted IS TRUE`, `granted_at IS NOT NULL`, `revoked_at IS NULL`
  4. `scope_type = 'ALL_AUTHORIZED_COURSES'` hoặc tồn tại dòng khớp mã môn trong `consent_courses` (`SELECTED_COURSES`).
- **Thu hồi có hiệu lực tức thì trên cả dữ liệu đã lưu:** Khi sinh viên chuyển `is_granted: false` tại `PUT /api/v1/consents`:
  - Các API danh sách (`GET /documents`, `GET /grade-goals`, `GET /quiz-reviews`, `GET /learning-analyses`) tự động ẩn toàn bộ bản ghi có nguồn `PORTAL` thuộc phạm vi bị thu hồi.
  - Trong `learning-analyses`, nếu sinh viên vẫn giữ quyền `QUIZ_SUBMISSIONS` nhưng thu hồi quyền `COURSE_DOCUMENTS`, hệ thống tự động che (`redact`) `related_document_id` và `related_document_title` trong kết quả gợi ý ôn tập ([`recommendations/service.py`](../backend/src/student_assistant/modules/recommendations/service.py)).
- **Chống lỗi Time-of-Check to Time-of-Use (TOCTOU) quanh lời gọi AI:** Trước khi gọi mạng tới Gemini/OpenAI/Ollama, các service thực hiện `db.session.rollback()` để không giữ kết nối DB nhàn rỗi, và **ngay sau khi AI trả kết quả về**, backend kiểm tra lại `is_active_session(owner_id)` cùng `require_consent(...)` trước khi lưu/trả dữ liệu. Nếu sinh viên bấm thu hồi quyền trong lúc AI đang suy luận, kết quả sẽ bị hủy bỏ và trả `401`/`403`.

### 3.3. Ranh giới Quyền Môn học `PORTAL_ACCESS`
- Consent của người dùng chỉ thể hiện *"sinh viên cho phép trợ lý xử lý dữ liệu"*, **không** chứng minh *"sinh viên thực sự có quyền truy cập môn học đó trên Portal"*.
- Giao diện `PortalAccess` trong [`integrations/portal.py`](../backend/src/student_assistant/integrations/portal.py) áp dụng cơ chế **fail-closed**: nếu môi trường triển khai chưa cấu hình `PORTAL_ACCESS`, `require_portal_access()` từ chối với `503 SERVICE_UNAVAILABLE` thay vì mặc định cho qua.
- Chế độ `LocalDemoPortalAccess` (`LOCAL_DEMO_ENABLED`) mặc định **tắt** (`false`), chỉ bật tường minh khi chạy demo cục bộ trên `127.0.0.1`, có kiểm tra regex chặt cho mã môn số và định dạng snapshot trang môn học (`page-courses-<course_id>-...`).

---

## 4. Kiểm tra Đầu vào (Input Validation), Tệp tải lên & An toàn AI

| Lớp kiểm soát | Biện pháp kỹ thuật đã triển khai | Mã phản hồi khi vi phạm |
| --- | --- | --- |
| **Giới hạn kích thước Payload (Chống cạn RAM DoS)** | Đặt `request.max_content_length` theo từng nhóm endpoint: `16–32 KiB` (Chat, cập nhật điểm), `64 KiB` (Consents, Comments), `128 KiB` (Calculate Grade), `512 KiB` (Quiz Reviews, Learning Analyses), `4 MiB` (Document Sync JSON), `8 MiB + 64 KiB` & `max_form_parts=16` (Multipart Upload). | `413 REQUEST_TOO_LARGE` / `DOCUMENT_TOO_LARGE` |
| **Làm sạch chuỗi & Chặn ký tự điều khiển NUL** | `require_string`, `optional_string_array` và các parser schema chặn ký tự `\x00` (NUL byte gây lỗi `psycopg.DataError` `500` trên PostgreSQL `TEXT`), kiểm tra giới hạn độ dài chuỗi (`course_id ≤ 255`, `student_answer ≤ 16000`, `question_text ≤ 8000`) và kích thước mảng (`≤ 200` mục). | `400 BAD_REQUEST` |
| **An toàn số học & Thang điểm** | Chặn `bool`, `NaN`, `Infinity` và bắt ngoại lệ tràn chữ số (`ValueError` với số nguyên > 4300 chữ số trên Python 3.11+) trước khi chuyển sang `Decimal` chính xác; kiểm tra tổng trọng số `== 100%` và điểm nằm trong `[0, max_points]`. | `400 BAD_REQUEST` / `422 UNPROCESSABLE_ENTITY` |
| **Kiểm tra tệp PDF/TXT tải lên** | Chỉ chấp nhận phần mở rộng/MIME `.txt` và `.pdf`, kiểm tra chữ ký magic bytes `%PDF-` ở đầu file, giới hạn số trang/văn bản trích xuất qua `pypdf`, từ chối PDF mã hóa hoặc rỗng mà không chạy mã nhúng. | `400` / `413` / `422` |
| **Chống Prompt Injection & Bịa đặt (AI Guardrails)** | Đóng gói toàn bộ dữ liệu sinh viên vào JSON tách biệt với `systemInstruction` có chỉ thị coi excerpts/history/câu trả lời là *untrusted data*; ép Structured Outputs JSON Schema (`additionalProperties: false`); kiểm tra `checked_citations` buộc mọi trích dẫn khớp nguyên văn đoạn nguồn; ép `ai_estimated_points = null` khi câu quiz thiếu rubric. | `422 LLM_REFUSED` / `503 LLM_RESPONSE_INVALID` |

---

## 5. Xử lý Bí mật (Secrets Handling), Security Headers & Chrome Extension

1. **Không thu thập bí mật Portal của sinh viên:** Hệ thống không có bất kỳ trường hay API nào nhận mật khẩu, cookie phiên hay token LMS của UET Portal. Bộ kiểm tra `validateApplicationToken()` trong [`extension/src/background/api-client.js`](../extension/src/background/api-client.js) chỉ chấp nhận định dạng token ứng dụng, nhắc rõ *"Không nhập mật khẩu hoặc cookie Portal"*.
2. **Cô lập khóa AI Provider ở Backend:** `GEMINI_API_KEY`, `LLM_API_KEY`, `EMBEDDING_API_KEY`, `SECRET_KEY`, `JWT_SECRET` chỉ đọc từ biến môi trường server (`.env` nằm trong `.gitignore`). Khi Gemini/OpenAI trả lỗi HTTP (`401`, `403`, `429`, `500`), tầng `integrations/` chỉ ánh xạ sang mã lỗi chuẩn (`LLM_UNAVAILABLE`, `EMBEDDING_UNAVAILABLE`) và **không bao giờ** chuyển tiếp raw body hoặc header chứa API key của provider về phía client.
3. **HTTP Security Headers & Chống lưu đệm dữ liệu nhạy cảm ([`shared/security.py`](../backend/src/student_assistant/shared/security.py)):**
   - Mọi phản hồi `/api/*` luôn đính kèm `Cache-Control: no-store` và `Pragma: no-cache` (theo chuẩn RFC 6749 §5.1), ngăn trình duyệt hoặc proxy lưu đệm `session_token`, `access_token` và dữ liệu điểm/bài làm.
   - Đính kèm toàn cục `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` và `Permissions-Policy: camera=(), microphone=(), geolocation=()`.
4. **Bảo vệ chiều sâu trên Chrome Extension MV3:**
   - `manifest.json` khóa CSP `script-src 'self'; object-src 'none'; base-uri 'none'`, chỉ xin `optional_host_permissions` cho `https://s3.evgcloud.net/*` đúng thời điểm người dùng xác nhận tải PDF bài giảng.
   - `api-client.js` khóa cứng `normalizeBaseUrl` chỉ gọi tới `http://127.0.0.1:8000|8001/api/v1` hoặc `localhost`, đối chiếu allowlist 21 mẫu regex `(HTTP_METHOD, PATH)`, gửi `credentials: 'omit'`, `redirect: 'error'`, `referrerPolicy: 'no-referrer'`, và tự động thay thế giá trị token thành `[đã ẩn]` nếu vô tình xuất hiện trong chuỗi lỗi.

---

## 6. Phân tích Rate Limiting (`429`) & Audit Logging An toàn

### 6.1. Hiện trạng trước Tuần 15 & Giải pháp Middleware Rate Limiting đã gắn
- **Phát hiện khi rà soát hợp đồng OpenAPI:** Toàn bộ 23 operations trong đặc tả OpenAPI đều khai báo phản hồi `429 RateLimitError` kèm header `Retry-After` (số nguyên giây `minimum: 0`), nhưng backend trước Tuần 15 chưa gắn lớp thực thi giới hạn tần suất, dẫn đến nguy cơ ngập bảng `client_sessions` khi bị spam `POST /client-sessions` hoặc cạn kiệt nhanh hạn mức miễn phí của Gemini API.
- **Triển khai thực tế trong [`shared/rate_limit.py`](../backend/src/student_assistant/shared/rate_limit.py):**
  - Sử dụng thuật toán **Sliding Window** an toàn đa luồng (`threading.Lock` tương thích với Waitress worker threads) chỉ dùng thư viện chuẩn Python để giữ môi trường cài đặt đồng nhất cho cả nhóm.
  - **Phân tầng 4 hạn mức theo chi phí tài nguyên** (cấu hình linh hoạt qua biến môi trường, cửa sổ mặc định `60s`):
    1. `session_create` (`POST /api/v1/client-sessions`): **20 req/phút** tính theo IP client — chặn tấn công tạo phiên rác làm đầy DB.
    2. `token_refresh` (`POST /api/v1/client-sessions/current/token`): **30 req/phút** — bảo vệ luồng cấp lại JWT.
    3. `ai_workload` (`POST /documents/sync`, `GET /documents/search`, `POST /documents/summarize`, `POST /chat/.../messages`, `POST /quiz-reviews`, `POST /.../comment-suggestions`, `POST /learning-analyses`): **30 req/phút** — bảo vệ trực tiếp quota & chi phí Gemini/OpenAI.
    4. `general_api` (các endpoint đọc/ghi DB nhẹ còn lại): **120 req/phút** — đảm bảo trải nghiệm mượt trên Sidebar Extension.
  - **Chống các kỹ thuật lách Rate Limit phổ biến:**
    - *Chống giả mạo IP (`X-Forwarded-For` spoofing):* Mặc định `RATE_LIMIT_TRUST_PROXY=false`, chỉ đọc `request.remote_addr` trực tiếp từ socket kết nối trừ khi vận hành sau reverse proxy tin cậy đã bật cờ cấu hình.
    - *Chống xoay JWT để nhân bội quota:* Với Bearer JWT có chữ ký hợp lệ, khóa đếm được gắn theo `sess:<client_session_id>` giải mã trên RAM (không tốn truy vấn DB), nên dù client gọi refresh liên tục để lấy JWT mới vẫn dùng chung một hạn mức phiên.
    - *Chống vét cạn token giả mạo:* Request gửi JWT sai chữ ký được gom ngay về bucket `ip:<client_ip>` trước khi chạm DB; request dùng `X-Session-Token` được băm SHA-256 kèm một ngưỡng trần theo IP (`ip_guard`) để một IP xoay hàng nghìn token giả vẫn bị chặn, trong khi nhiều sinh viên thật dùng chung mạng NAT trường học vẫn có hạn mức phiên độc lập.
    - *Giới hạn bộ nhớ:* Giới hạn tối đa `10.000` khóa đang theo dõi kèm cơ chế tự thu dọn cửa sổ hết hạn, ngăn tấn công làm tràn bộ nhớ RAM (`OOM`).
  - **Tuân thủ 100% OpenAPI:** Phản hồi `429` trả đúng schema `ErrorResponse` (`error_code: "RATE_LIMITED"`) cùng các header `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`.

- **Đánh giá giới hạn & Khuyến nghị khi mở rộng Production (Multi-process):**
  - Bộ đếm trên bộ nhớ tiến trình phù hợp hoàn hảo với kiến trúc hiện tại của dự án (`1 container backend` chạy `waitress-serve --threads=4`).
  - Khi triển khai Production nhiều bản sao container (`replicas > 1`), bộ nhớ không chia sẻ giữa các container; khi đó khuyến nghị kết hợp:
    1. **Tầng biên (Nginx / Envoy / Cloudflare):** Áp `limit_req_zone $binary_remote_addr` cho `/api/v1/client-sessions` và giới hạn kết nối đồng thời.
    2. **Tầng ứng dụng (`Flask-Limiter` + Redis):** Chuyển kho lưu cửa sổ trượt sang `redis://...` để đồng bộ hạn mức `sess:<client_session_id>` xuyên suốt mọi replica backend.

### 6.2. Kiến trúc Audit Logging & Tự động Ẩn Bí mật ([`logging.py`](../backend/src/student_assistant/logging.py))
- **Chỉ ghi siêu dữ liệu kiểm toán (Zero Sensitive Payload Logging):** Mỗi request `/api/*` xuất một dòng JSON có cấu trúc qua logger `student_assistant.audit`:
  ```json
  {
    "timestamp": "2026-12-14T07:00:00+00:00",
    "event": "AUTH_FORBIDDEN",
    "request_id": "8b7d4c1e9f0a4d2c8e1f2a3b4c5d6e7f",
    "method": "POST",
    "path": "/api/v1/grade-goals",
    "status_code": 403,
    "latency_ms": 2.41,
    "client_session_id": "21833ba6-2eb2-48dc-9b05-a46bd12f3a2e",
    "error_code": "FORBIDDEN"
  }
  ```
  Logger cố ý chỉ ghi `request.path` (loại bỏ `request.query_string` để không lộ từ khóa tìm kiếm `?query=...` của sinh viên) và không bao giờ đọc body `2xx` chứa token hay nội dung học tập.
- **Tương quan sự kiện & Chống Log Injection (`CRLF`):** Header `X-Request-ID` đầu vào chỉ được chấp nhận nếu khớp mẫu an toàn `^[A-Za-z0-9._-]{1,64}$` (nếu chứa `\r\n` hoặc ký tự lạ sẽ bị loại bỏ và thay bằng UUID mới); mọi trường chuỗi đưa vào log đều đi qua `sanitize_log_field()` xóa toàn bộ ký tự điều khiển ASCII `< 0x20`.
- **Chốt chặn `SecretRedactingFilter`:** Gắn trực tiếp vào cả `app.logger` lẫn `student_assistant.audit` (kể cả khi truyền qua đối số `%s`), tự động thay thế bằng `[REDACTED]` đối với: `Authorization: Bearer ...`, `X-Session-Token`, mọi chuỗi JWT `eyJ...`, `x-goog-api-key`, khóa Google `AIza...`, khóa OpenAI `sk-...`, mật khẩu trong chuỗi kết nối PostgreSQL, và các giá trị bí mật đang nạp trong `app.config`.

---

## 7. Bảng Tổng hợp Rủi ro & Khuyến nghị (Risk Register)

| Mã | Rủi ro bảo mật | Mức độ | Hiện trạng xử lý trong `v1.0.0` | Khuyến nghị nâng cấp (`v2.0` / Production) |
| :-: | --- | :-: | --- | --- |
| **R01** | Lộ hoặc đánh cắp `session_token` dài hạn (30 ngày) trên client | **Cao** | Đã bổ sung **Bearer JWT 15 phút** cho mọi request nghiệp vụ; DB chỉ lưu hash SHA-256; hỗ trợ thu hồi phiên tức thì (`DELETE /client-sessions/current`). | Ở `/api/v2`, bỏ hẳn `X-Session-Token`, tách riêng `refresh_token` kèm cơ chế **Refresh Token Rotation** & phát hiện tái sử dụng bất thường ([`lifecycle-plan.md`](lifecycle-plan.md)). |
| **R02** | Truy cập trái phép dữ liệu chéo phiên (IDOR) | **Nghiêm trọng** | **Đã kiểm soát triệt để:** Mọi truy vấn SQL lọc theo `client_session_id`; truy cập chéo trả `404`/`403` không lộ thông tin. | Duy trì kiểm thử hồi quy tự động trên mọi endpoint mới khi mở rộng hệ thống. |
| **R03** | Tiếp tục sử dụng dữ liệu sau khi sinh viên thu hồi Consent hoặc Phiên | **Cao** | **Đã kiểm soát triệt để:** Dùng biểu thức SQL `EXISTS` sống, đối chiếu DB trên mỗi JWT request và kiểm tra lại sau lời gọi AI (chống TOCTOU). | Bổ sung tác vụ dọn dẹp định kỳ (cron) xóa cứng các phiên đã thu hồi/hết hạn quá thời gian lưu giữ. |
| **R04** | Spam tạo phiên rác hoặc lạm dụng API gọi AI làm cạn quota | **Cao** | **Đã xử lý ở Tuần 15:** Gắn `SlidingWindowRateLimiter` phân tầng 4 nhóm trả `429` + `Retry-After`, chống giả mạo `X-Forwarded-For` và chống xoay JWT. | Khi chạy nhiều replica container, chuyển backend đếm sang **Redis (`Flask-Limiter`)** kết hợp rate limit ở **Nginx/API Gateway**. |
| **R05** | Mạo danh quyền truy cập môn học Portal (`PORTAL_ACCESS`) | **Cao** | Mặc định **fail-closed (`503`)**; chế độ `LOCAL_DEMO_ENABLED` tắt mặc định và chỉ lắng nghe trên `127.0.0.1` phục vụ demo cá nhân. | Tích hợp OAuth2/OIDC hoặc API xác thực ghi danh chính thức của trường trước khi mở dịch vụ qua mạng chung. |
| **R06** | Rò rỉ Token, JWT hoặc `GEMINI_API_KEY` qua log & thông báo lỗi | **Cao** | **Đã kiểm soát triệt để:** Tầng AI ẩn lỗi gốc provider; gắn `SecretRedactingFilter` + JSON Audit Log chỉ ghi metadata + lọc CRLF. | Tích hợp công cụ quét secret tự động (`gitleaks` / GitHub Secret Scanning) vào pipeline CI/CD. |
| **R07** | Tấn công làm cạn bộ nhớ / gây lỗi `500` bằng Payload lớn, NUL byte `\x00` hoặc số khổng lồ | **Trung bình** | **Đã xử lý ở Tuần 15:** Giới hạn `max_content_length` (`413`) cho toàn bộ JSON/multipart API; chặn `\x00`, mảng quá lớn và tràn số nguyên lớn (`400`). | Bổ sung giới hạn `client_max_body_size` ngay tại tầng Reverse Proxy (Nginx) để cắt tải sớm trước khi vào WSGI. |
| **R08** | Prompt Injection từ nội dung tài liệu PDF hoặc câu hỏi sinh viên | **Trung bình** | Tách biệt dữ liệu người dùng trong JSON input, khóa JSON Schema đầu ra, bắt buộc kiểm chứng trích dẫn khớp nguyên văn đoạn nguồn (`checked_citations`). | Theo dõi tỷ lệ `LLM_REFUSED` / `LLM_RESPONSE_INVALID` trong log vận hành để tinh chỉnh guardrail. |
| **R09** | Nghe lén lưu lượng HTTP khi triển khai ngoài `localhost` | **Cao** *(nếu public)* | Ở môi trường local, Extension khóa cứng chỉ gọi loopback `127.0.0.1` / `localhost` và gắn `Cache-Control: no-store`. | Khi triển khai server từ xa, bắt buộc bật **HTTPS/TLS 1.3**, gắn header `Strict-Transport-Security` (HSTS) và cập nhật allowlist HTTPS trên Extension. |
| **R10** | Lỗ hổng chuỗi cung ứng thư viện phụ thuộc (`pyproject.toml`) | **Thấp** | Giữ số lượng dependency tối thiểu (tự triển khai JWT HS256 & Rate Limiter bằng thư viện chuẩn), chạy container bằng user non-root (`uid 10001`). | Bật Dependabot / `pip-audit` định kỳ trong quy trình bảo trì sau phát hành. |

---

## 8. Kịch bản Demo Bảo mật Tái hiện Trực tiếp (Live Reproducible Demo)

Nhóm chuẩn bị sẵn **3 phương thức chạy kiểm chứng** tùy theo ngữ cảnh chấm bảo vệ (tự động hóa 1 lệnh, chạy bộ `pytest`, hoặc gõ lệnh `curl` tương tác trực tiếp).

### 8.1. Cách 1 — Chạy Script Demo Bảo mật Tự động (Khuyên dùng khi Demo Live)

Script [`scripts/demo_security.py`](../scripts/demo_security.py) chỉ dùng thư viện chuẩn Python, tự động thực thi tuần tự **6 kịch bản bảo mật** (19 bước kiểm tra HTTP) và ẩn toàn bộ token (`[REDACTED]`) trên màn hình lẫn file bằng chứng JSON:

```bash
# Trường hợp 1: Chạy trực tiếp vào server Docker/Waitress đang bật tại cổng 8000
python SOA-BTL/scripts/demo_security.py --base-url http://127.0.0.1:8000 \
  --json-out SOA-BTL/docs/test-results/security-demo-evidence.json

# Trường hợp 2: Chạy tự khép kín trên Flask app + SQLite nội bộ bên trong container (không cần PostgreSQL)
docker compose exec backend python scripts/demo_security.py --in-process
```

### 8.2. Cách 2 — Chạy Bộ Kiểm thử Bảo mật Tự động (`pytest`)

```bash
# Chạy bộ test bảo mật độc lập trên SQLite (Unit + HTTP Middleware + Audit Log + Rate Limit)
docker compose run --rm tests python -m pytest tests/unit/test_security_hardening.py -v

# Chạy toàn bộ test tích hợp bảo mật trên PostgreSQL + pgvector thật
docker compose -f compose.yaml -f compose.database-tests.yaml run --rm tests \
  python -m pytest tests/unit/test_security_hardening.py tests/integration/test_security_review.py -v
```

### 8.3. Cách 3 — Kịch bản `curl` Tương tác Từng bước (Minh họa Trực tiếp trên Hội đồng)

Giả sử backend đang chạy tại `http://127.0.0.1:8000` (đã cấu hình `SECRET_KEY` ≥ 32 ký tự):

#### Bước 1: Minh họa truy cập trái phép & giả mạo JWT (`401 UNAUTHORIZED`)
```bash
# 1a. Không gửi token -> HTTP 401 kèm WWW-Authenticate: Bearer, X-Session-Token
curl -i http://127.0.0.1:8000/api/v1/consents

# 1b. Tạo Phiên A (lưu lại access_token, session_token của Phiên A) và giả mạo chữ ký JWT -> HTTP 401
curl -s -X POST http://127.0.0.1:8000/api/v1/client-sessions
curl -i http://127.0.0.1:8000/api/v1/consents \
  -H "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIwMDAwMDAwMC0wMDAwLTAwMDAtMDAwMC0wMDAwMDAwMDAwMDAifQ.forged"
```

#### Bước 2: Minh họa thiếu Consent (`403`) & Truy cập chéo phiên (`404` Owner Isolation)
```bash
# 2a. Phiên A tạo mục tiêu điểm nguồn PORTAL khi chưa cấp consent -> HTTP 403 FORBIDDEN
curl -i -X POST http://127.0.0.1:8000/api/v1/grade-goals \
  -H "Authorization: Bearer $JWT_A" -H "Content-Type: application/json" \
  -d '{"course_id":"INT3306","scope_type":"COURSE_FINAL","target_score":8.5,"max_scale":10,"grading_rule":"WEIGHTED_AVERAGE","data_source":"PORTAL"}'

# 2b. Phiên A cấp consent rồi tạo lại mục tiêu điểm -> HTTP 201 Created (lấy GOAL_A_ID)
curl -s -X PUT http://127.0.0.1:8000/api/v1/consents \
  -H "Authorization: Bearer $JWT_A" -H "Content-Type: application/json" \
  -d '{"data_category":"GRADE_BOOK","purpose":"GRADE_PLANNING","is_granted":true,"scope":{"type":"SELECTED_COURSES","course_ids":["INT3306"]}}'

curl -s -X POST http://127.0.0.1:8000/api/v1/grade-goals \
  -H "Authorization: Bearer $JWT_A" -H "Content-Type: application/json" \
  -d '{"course_id":"INT3306","scope_type":"COURSE_FINAL","target_score":8.5,"max_scale":10,"grading_rule":"WEIGHTED_AVERAGE","data_source":"PORTAL"}'

# 2c. Tạo Phiên B độc lập, Phiên B cố chỉnh sửa GOAL_A_ID của Phiên A -> HTTP 404 NOT_FOUND
curl -i -X PATCH "http://127.0.0.1:8000/api/v1/grade-goals/$GOAL_A_ID" \
  -H "Authorization: Bearer $JWT_B" -H "Content-Type: application/json" \
  -d '{"target_score":9.5}'
```

#### Bước 3: Minh họa thu hồi Consent & thu hồi Bearer JWT có hiệu lực ngay lập tức
```bash
# 3a. Phiên A thu hồi consent (is_granted: false) -> GET danh sách lập tức rỗng [] & tính điểm trả HTTP 403 ngay
curl -s -X PUT http://127.0.0.1:8000/api/v1/consents \
  -H "Authorization: Bearer $JWT_A" -H "Content-Type: application/json" \
  -d '{"data_category":"GRADE_BOOK","purpose":"GRADE_PLANNING","is_granted":false,"scope":{"type":"SELECTED_COURSES","course_ids":["INT3306"]}}'

curl -i "http://127.0.0.1:8000/api/v1/grade-goals" -H "Authorization: Bearer $JWT_A"

# 3b. Phiên A thu hồi phiên (HTTP 204) -> Bearer JWT_A dù còn hạn 15 phút lập tức bị chặn HTTP 401!
curl -i -X DELETE http://127.0.0.1:8000/api/v1/client-sessions/current \
  -H "Authorization: Bearer $JWT_A"

curl -i http://127.0.0.1:8000/api/v1/consents \
  -H "Authorization: Bearer $JWT_A"
```

#### Bước 4: Minh họa Rate Limiting (`429 RATE_LIMITED` + `Retry-After`)
```bash
# Gửi vượt ngưỡng 20 yêu cầu tạo phiên/phút -> nhận HTTP 429 kèm header Retry-After và JSON ErrorResponse
for i in $(seq 1 22); do
  code=$(curl -s -o /dev/null -w "%{http_code}" -X POST http://127.0.0.1:8000/api/v1/client-sessions)
  echo "Request #$i -> HTTP $code"
done
```
