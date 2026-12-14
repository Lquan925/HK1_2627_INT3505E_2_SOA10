# Báo cáo Cuối kỳ — Dự án AI Student Assistant (SOA-BTL)

- **Phiên bản phát hành (Final Release):** `v1.0.0`
- **Đặc tả API:** OpenAPI `3.0.3` ([openapi.yaml](../backend/openapi/openapi_modular/openapi_modular/openapi.yaml) | [openapi.bundled.yaml](../backend/openapi/openapi.bundled.yaml)) — `19` paths, `23` operations
- **Tài liệu đi kèm Tuần 15:** [API Lifecycle Plan](lifecycle-plan.md) · [Quickstart & DX Guide](quickstart.md) · [Security Review Report](security-review.md) · [Database ERD](database.md) · [API Contract Audit](api_contract_audit.md)

---

## 1. So sánh Yêu cầu ban đầu, Phạm vi MVP và Kết quả cuối cùng

| Hạng mục / Use Case | Phạm vi MVP ban đầu | Kết quả đạt được cuối kỳ (`v1.0.0`) | Trạng thái |
| --- | --- | --- | --- |
| **UC01 — Extension & Phiên ẩn danh** | Sidebar bật/tắt trên Portal, phiên ẩn danh qua `X-Session-Token` | Hoàn thiện Chrome Extension MV3 (`UET StudyMate`), bổ sung **Bearer JWT HS256 (15 phút)** + endpoint gia hạn `POST /client-sessions/current/token` + tự động refresh trong Service Worker, vẫn giữ tương thích ngược `X-Session-Token`. | **Vượt mục tiêu** |
| **UC02 — Quản lý Consent** | Cấp/sửa/thu hồi quyền theo `(data_category, purpose, scope)` | Triển khai đầy đủ `GET/PUT /consents`, ràng buộc SQL `EXISTS` + CHECK constraint DB, thu hồi có hiệu lực tức thì trên toàn bộ API đọc/ghi. | **Hoàn thành 100%** |
| **UC03 — Hỏi đáp kiến thức (Chat & RAG)** | Chat `GENERAL` và `COURSE_CONTEXT` có trích dẫn nguồn | Triển khai đầy đủ 4 endpoint Chat, lưu lịch sử + snapshot `ChatCitation`, chống bịa đặt (`INSUFFICIENT_CONTEXT`), hỗ trợ **Gemini / OpenAI / Ollama**. | **Hoàn thành 100%** |
| **UC04 — Đồng bộ & Tìm kiếm tài liệu** | Sync text/PDF, tạo embedding, tìm kiếm ngữ nghĩa, xem chunk | Hoàn thiện `POST /documents/sync` (JSON + multipart `.txt`/`.pdf` ≤ 8 MiB qua `pypdf`), `GET /documents`, `GET /documents/search`, `GET /documents/{id}/chunks/{cid}`, lưu vector `pgvector` theo `active_index_generation`. | **Hoàn thành 100%** |
| **UC05 — Tóm tắt tài liệu** | Tóm tắt theo mức `SHORT`/`DETAILED` và `topic` | Hoàn thiện `POST /documents/summarize`, ghép `DocumentChatAdapter` lưu lịch sử tóm tắt kèm kiểm tra trích dẫn khớp nguyên văn chunk nguồn. | **Hoàn thành 100%** |
| **UC06 — Đánh giá tham khảo Quiz** | Đánh giá bài quiz đã chấm, không bịa điểm khi thiếu rubric | Hoàn thiện `GET/POST /quiz-reviews`, `GET /quiz-reviews/{id}`, ép `ai_estimated_points = null` khi thiếu đáp án/rubric, hiển thị disclaimer rõ ràng. | **Hoàn thành 100%** |
| **UC07 — Gợi ý Comment** | Sinh nháp comment lịch sự (stateless), sinh viên tự gửi | Hoàn thiện `POST /quiz-reviews/{id}/comment-suggestions` theo `purpose` & `tone`, không tự động gửi lên Portal. | **Hoàn thành 100%** |
| **UC08 & UC09 — Mục tiêu & Tính điểm** | Thiết lập mục tiêu điểm và tính điểm cần đạt theo trọng số | Hoàn thiện 4 endpoint `grade-goals` + `calculate` dùng `Decimal` chính xác, bắt lỗi tổng trọng số ≠ 100 (`422`) và mục tiêu bất khả thi (`is_feasible: false`). | **Hoàn thành 100%** |
| **UC10 — Phân tích & Gợi ý ôn tập** | Phân tích điểm yếu từ bài làm & tài liệu, tách bằng chứng và suy luận | Hoàn thiện `GET/POST /learning-analyses`, `GET /learning-analyses/{id}`, tách bạch `observed_evidence` và `ai_inference`, gắn tài liệu nguồn hợp lệ. | **Hoàn thành 100%** |
| **Hạ tầng & Kiểm thử** | Docker Compose, PostgreSQL/pgvector, bộ test tự động | 18 bảng ERD + migration Alembic `0001_initial`, **>745 test Backend (Unit/Integration/E2E)** + **67 test Chrome Extension**, Swagger UI & OpenAPI bundle tự động. | **Hoàn thành 100%** |

---

## 2. Tổng kết Kiến trúc & Chất lượng Kỹ thuật

1. **Kiến trúc hướng dịch vụ (SOA) & tách biệt trách nhiệm**:
   - Backend Flask tổ chức theo 7 module nghiệp vụ độc lập (`auth`, `documents`, `chat`, `quiz_review`, `comments`, `grade_planning`, `recommendations`), giao tiếp qua hợp đồng REST `/api/v1` thống nhất và định dạng lỗi chung `ErrorResponse`.
   - Tầng `integrations/` cô lập hoàn toàn kết nối tới nhà cung cấp AI (`gemini`, `openai`, `ollama`) và bộ kiểm tra quyền Portal (`PORTAL_ACCESS`), giúp thay đổi model AI chỉ qua biến môi trường mà không sửa code nghiệp vụ.
2. **An toàn & Quyền riêng tư đa lớp (Defense-in-Depth — chi tiết tại [Security Review Report](security-review.md))**:
   - Không lưu plaintext token (chỉ lưu SHA-256 hash trong `client_sessions`) và không thu thập mật khẩu/cookie của UET Portal.
   - Bearer JWT HS256 kiểm tra chặt chữ ký (`hmac.compare_digest`), chặn `alg: none`, kiểm tra `iss`/`sub`/`exp`/`iat`, xử lý an toàn ký tự non-ASCII, và luôn đối chiếu DB nên thu hồi phiên chặn ngay JWT còn hạn.
   - Cô lập dữ liệu theo `client_session_id` (trả `404`/`403` không tiết lộ tồn tại tài nguyên của phiên khác) và kiểm tra consent sống (`EXISTS`) ở mọi truy vấn + chống TOCTOU quanh lời gọi AI.
   - **Bảo vệ biên HTTP & Audit Logging**: Đã tích hợp **Sliding-Window Rate Limiter** (`shared/rate_limit.py`, 4 tầng hạn mức trả chuẩn `429` + `Retry-After` theo OpenAPI), **HTTP Security Headers** (`Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`), **Input Validation Hardening** (giới hạn `max_content_length`, chặn NUL byte `\x00`, chặn overflow số), và **Structured Audit Logging** (`X-Request-ID` + `SecretRedactingFilter` tự che token/API key).
3. **Chất lượng kiểm thử & Đánh giá hiệu năng**:
   - **Security Review & Live Security Demo**: Đã hoàn thiện báo cáo [docs/security-review.md](security-review.md), kịch bản demo tái hiện [backend/scripts/demo_security.py](../backend/scripts/demo_security.py) và bằng chứng [security-demo-evidence.json](test-results/security-demo-evidence.json).
   - **Backend Unit & Integration Tests**: Chạy pass toàn bộ suite (bao gồm `test_jwt.py`, `test_security_hardening.py`, `test_security_review.py`, `test_api_docs.py`, `test_chat_auth.py`, `test_documents_auth_ai.py`) cùng `19/19` E2E tests trên PostgreSQL/pgvector.
   - **Chrome Extension Tests (`node --test`)**: `67 passed, 0 failed` (bao gồm Bearer JWT, tự động refresh token single-flight, allowlist route, bảo mật tải PDF từ `s3.evgcloud.net`).
   - *(Đang chờ bổ sung từ Nam)*: Liên kết báo cáo Test Coverage (`docs/test-results/test-report.md`) và Performance/Load test p50/p95 (`docs/test-results/performance-evidence.md`).

---

## 3. Hạn chế còn lại & Bài học kinh nghiệm

### 3.1. Hạn chế kỹ thuật còn tồn tại
1. **Xác minh ghi danh Portal thật (`PORTAL_ACCESS`)**: Do chưa có API/OAuth2 chính thức từ hệ thống đào tạo của trường, môi trường demo cục bộ phải dùng `LOCAL_DEMO_ENABLED=true` trên `127.0.0.1`. Cần thay bằng verifier chính thức trước khi triển khai nhiều người dùng.
2. **Chỉ mục ANN cho `pgvector`**: Cột `document_chunks.embedding` hiện giữ dạng `vector` không cố định chiều để linh hoạt đổi model (Gemini 1536 / Ollama 768), chưa tạo HNSW/IVFFlat index. Khi dữ liệu lớn hàng chục nghìn chunk, cần chốt cố định chiều và thêm index ANN.
3. **Mở rộng Rate Limiting phân tán & CI/CD**: Bộ Rate Limiter hiện tại (`shared/rate_limit.py`) dùng sliding-window trên RAM (phù hợp mô hình 1 container Waitress); khi mở rộng production nhiều replica cần chuyển kho đếm sang Redis (`Flask-Limiter` + Nginx) và bổ sung GitHub Actions CI tự động chạy test trên mỗi Pull Request.
4. **Phụ thuộc cấu trúc DOM Portal**: Bộ trích xuất nội dung của Chrome Extension dựa trên DOM Canvas/UET Portal; nếu cổng đào tạo thay đổi cấu trúc HTML, cần cập nhật `portal-adapters/`.

### 3.2. Bài học kinh nghiệm
- **Contract-first giúp giảm xung đột khi làm việc nhóm 5 người**: Việc chốt sớm bộ OpenAPI modular (`openapi_modular/`) và script `bundle_openapi.py` giúp Backend, Extension và Postman bám cùng một chuẩn schema, tránh lệch tên trường.
- **Bảo mật phải kiểm tra ở tầng dữ liệu, không tin phía client**: Tích hợp kiểm tra `revoked_at`, `expires_at` và `consent_clause` ngay trong câu SQL giúp tránh hoàn toàn lỗ hổng JWT còn hạn vẫn truy cập được sau khi thu hồi.
- **Tách rạch ròi môi trường cấu hình**: Phân biệt rõ `.env` gốc (Docker Compose) và `backend/.env` (chạy Python cục bộ) giúp tránh lỗi nhầm cổng DB (`5433` vs `5432`) hoặc thiếu `SECRET_KEY`.

---

## 4. Lịch sử thay đổi quan trọng & Đóng góp cá nhân (Git Contributions)

### 4.1. Các mốc phát triển chính trên nhánh `main`
- **Giai đoạn Thiết kế (Tuần 10–12)**: Chốt ERD 18 bảng, thiết kế OpenAPI modular cho 19 paths, chia module cho 5 thành viên (`docs/modules.md`, `docs/architecture.md`).
- **Giai đoạn MVP (Tuần 13 — PR #3 → #10)**: Dựng nền tảng Docker + PostgreSQL/pgvector, migration `0001_initial`, hoàn thiện Auth/Consent, Documents/Embedding, Chat RAG và Grade Planning (`641` tests PASS).
- **Giai đoạn Tích hợp đầy đủ (Tuần 14 — PR #11 → #14)**: Chuyển AI mặc định sang Gemini 1 API key, hoàn thiện `QuizReviews`, `Comments`, `Recommendations`, ghép `DocumentChatAdapter` cho Summary, hoàn thiện Chrome Extension MV3 đọc Portal & tải PDF thật (`745+` tests PASS).
- **Giai đoạn Bảo đảm chất lượng & Final Defense (Tuần 15 — PR #15 & Release `v1.0.0`)**: Hoàn thiện Bearer JWT HS256 trên toàn bộ module, vá lỗi bảo mật non-ASCII & header mập mờ, bổ sung endpoint refresh `POST /client-sessions/current/token`, nối Bearer JWT + tự động refresh trên Chrome Extension, hoàn thiện tài liệu Lifecycle, Quickstart/DX, Security, Performance và báo cáo cuối kỳ.

### 4.2. Thống kê Git Contributions & Đóng góp theo thành viên
*(Số liệu trích từ `git shortlog -sn --all` và lịch sử 15 Pull Requests tính đến mốc chuẩn bị Release `v1.0.0`)*

| Thành viên | Tài khoản Git | Số commit | Phạm vi kỹ thuật trực tiếp phụ trách |
| --- | --- | :---: | --- |
| **Quân** *(Trưởng nhóm)* | `Lquan925` | **39** | Điều phối kiến trúc & hợp đồng OpenAPI; triển khai Chat/RAG & client AI chung (Gemini/OpenAI/Ollama); hoàn thiện & bảo mật hóa JWT (`jwt.py`, refresh endpoint, Chrome Extension Bearer + auto-refresh); soạn **API Lifecycle Plan**, **Quickstart/DX Guide**, **Báo cáo cuối kỳ** và đóng gói Final Release `v1.0.0`. |
| **Kiên** | `dinhkien0701` | **19** | Thiết kế ERD & database 18 bảng, migration Alembic `0001_initial`, triển khai nền tảng Auth/Consent & Bearer JWT lõi; hoàn thiện **Security Hardening** (Sliding-Window Rate Limiter `429`, Security Headers, Structured Audit Logging + Secret Redaction, Input Validation), viết [Security Review Report](security-review.md) và script demo bảo mật. |
| **Nam** | `Quách Nhật Nam` | **14** | Đối chiếu hợp đồng API ([api_contract_audit.md](api_contract_audit.md)), kiểm thử hệ thống & E2E trên PostgreSQL, xuất báo cáo Test Coverage và thực hiện Performance/Load testing (p50/p95, bottleneck). |
| **Hưng** | `Hung` | **7** | Triển khai module Documents/Vector (`pgvector`, embedding, search, summary), cập nhật `docs/backlog.md`, thiết kế slide bảo vệ và phân tích tối ưu hóa truy vấn vector. |
| **Tấn** | `tantung6` | **3** | Thiết kế & triển khai nghiệp vụ Grade Planning, Quiz Reviews & Comment Suggestions, hoàn thiện ví dụ OpenAPI/Postman và phối hợp minh họa thay đổi API ảnh hưởng consumer. |
