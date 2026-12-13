# Kế hoạch Quản lý Vòng đời API (API Lifecycle Plan)

Tài liệu này mô tả chiến lược quản lý phiên bản, tương thích ngược, kịch bản nâng cấp `v1 → v2`, kế hoạch deprecation/migration và quy trình release–vận hành cho **AI Student Assistant API** (`SOA-BTL`).

---

## 1. Chiến lược quản lý phiên bản (Versioning Strategy)

### 1.1. Mô hình kết hợp URI Path + Semantic Versioning
Hệ thống áp dụng song song hai lớp phiên bản:
1. **URI Path Versioning cho HTTP API**: Tiền tố phiên bản chính nằm trực tiếp trong đường dẫn: `/api/v1/...`, `/api/v2/...`.
2. **Semantic Versioning (`MAJOR.MINOR.PATCH`) cho mã nguồn, release tag và OpenAPI**:
   - **Git Release Tag**: `v1.0.0` (Final Release), tăng `MINOR` khi thêm tính năng tương thích ngược (ví dụ `v1.1.0`), tăng `PATCH` khi vá lỗi (`v1.0.1`).
   - **OpenAPI `info.version`**: Phản ánh phiên bản hợp đồng đang phục vụ tại `/openapi/openapi.yaml` và bản gộp [openapi.bundled.yaml](../backend/openapi/openapi.bundled.yaml).

### 1.2. Lý do chọn URI Path Versioning
- **Minh bạch với Consumer & Swagger UI**: Developer nhìn ngay được phiên bản API đang gọi (`http://127.0.0.1:8000/api/v1`), không cần cấu hình header ẩn (`Accept-Version`).
- **Tương thích với kiến trúc bảo mật của Chrome Extension**: File [api-client.js](../extension/src/background/api-client.js) kiểm tra allowlist cứng đường dẫn `/api/v1`; khi nâng cấp `v2`, Extension có thể chuyển đổi có kiểm soát giữa `/api/v1` và `/api/v2`.
- **Dễ định tuyến và giám sát ở tầng hạ tầng**: API Gateway / Nginx có thể tách lưu lượng, log và rate limit riêng cho `/api/v1/*` và `/api/v2/*` trong giai đoạn chạy song song.

---

## 2. Tương thích ngược (Backward Compatibility) & Breaking Changes

| Phân loại | Quy tắc áp dụng | Ví dụ thực tế trong dự án AI Student Assistant | Phiên bản API |
| --- | --- | --- | --- |
| **Non-breaking (Tương thích ngược)** | Không làm hỏng client cũ đang chạy đúng đặc tả `v1` | • Thêm trường tùy chọn `access_token`, `token_type` vào response `POST /api/v1/client-sessions` trong khi vẫn giữ `session_token`.<br>• Hỗ trợ thêm header `Authorization: Bearer <JWT>` song song với `X-Session-Token`.<br>• Thêm endpoint mới `POST /api/v1/client-sessions/current/token`. | Giữ nguyên `/api/v1` (tăng `MINOR`) |
| **Breaking Change (Phá vỡ tương thích)** | Buộc client cũ phải sửa code nếu gọi endpoint mới | • Bỏ hoàn toàn header `X-Session-Token`.<br>• Tách `refresh_token` riêng và bỏ trường `session_token`.<br>• Đổi cấu trúc response các API list từ mảng `[...]` sang object `{ "items": [...], "pagination": {...} }`.<br>• Đổi tên/kiểu trường bắt buộc hoặc thu hẹp giá trị enum đầu vào. | Bắt buộc nâng `/api/v2` (tăng `MAJOR`) |

**Cam kết tương thích của dự án:**
- Mọi thay đổi trong phạm vi `/api/v1` phải giữ nguyên tên trường, kiểu dữ liệu, mã trạng thái HTTP và ngữ nghĩa lỗi (`ErrorResponse`).
- Client cũ phải bỏ qua các trường JSON mới chưa biết (*tolerant reader pattern*).

---

## 3. Kịch bản thay đổi thực tế: `v1 → v2`

Để minh họa cách quản lý breaking change mà không gây gián đoạn cho Chrome Extension và các consumer khác, dự án xây dựng kịch bản nâng cấp **`v1 → v2`** gồm hai thay đổi kiến trúc quan trọng:

### 3.1. Thay đổi 1: Chuẩn hóa OAuth2-style Bearer JWT & Refresh Token Rotation
- **Hiện trạng ở `v1`**: `POST /api/v1/client-sessions` trả đồng thời `session_token` (opaque 30 ngày, dùng được cho cả `X-Session-Token` lẫn làm mới JWT tại `POST /api/v1/client-sessions/current/token`) và `access_token` (JWT 15 phút).
- **Mục tiêu ở `v2`**:
  - Bỏ hoàn toàn header `X-Session-Token` (chỉ nhận `Authorization: Bearer <JWT>`).
  - Tách riêng `refresh_token` (chỉ dùng tại `POST /api/v2/client-sessions/refresh`, không gọi được API nghiệp vụ) và áp dụng **Refresh Token Rotation** (mỗi lần refresh cấp cặp mới và thu hồi `refresh_token` cũ để phát hiện tái sử dụng bất thường).

**So sánh Response tạo phiên:**
```json
// v1 — POST /api/v1/client-sessions (201)
{
  "client_session_id": "21833ba6-2eb2-48dc-9b05-a46bd12f3a2e",
  "session_token": "Ctei9Te4sObpLFCBairo1ux7ittcF9A-kbg15hX2FwA",
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "token_type": "Bearer",
  "expires_at": "2027-01-07T16:27:05+00:00"
}
```
```json
// v2 — POST /api/v2/client-sessions (201) — BREAKING
{
  "client_session_id": "21833ba6-2eb2-48dc-9b05-a46bd12f3a2e",
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "refresh_token": "rt_9f8a7b6c5d4e3f2a1b0c...",
  "token_type": "Bearer",
  "expires_in": 900,
  "refresh_expires_at": "2027-01-07T16:27:05+00:00"
}
```

### 3.2. Thay đổi 2: Chuẩn hóa Envelope phân trang cho các API danh sách
- **Hiện trạng ở `v1`**: `GET /api/v1/documents`, `GET /api/v1/chat/sessions`, `GET /api/v1/chat/sessions/{id}/messages` trả về mảng JSON gốc `[...]`. Chrome Extension phải đoán trang cuối khi `items.length < limit`.
- **Mục tiêu ở `v2`**: Trả về object chuẩn có siêu dữ liệu phân trang:
```json
// v2 — GET /api/v2/documents?course_id=7040&limit=50&offset=0 (200) — BREAKING
{
  "items": [
    { "id": "8777ae85-...", "title": "Chuong 1 - SOA", "index_status": "INDEXED" }
  ],
  "pagination": {
    "limit": 50,
    "offset": 0,
    "total": 1,
    "has_more": false
  }
}
```

### 3.3. Tác động tới Consumer (Chrome Extension & Postman/Web Clients)
- **`extension/src/background/api-client.js`**: Cần cập nhật allowlist `normalizeBaseUrl` sang `/api/v2`, gỡ nhánh gửi `X-Session-Token`, và đọc `data.items` + `data.pagination.has_more` thay vì đọc trực tiếp mảng.
- **`extension/src/background/service-worker.js`**: Lưu `refreshToken` thay vì `token` opaque và cập nhật token xoay vòng sau mỗi lần gọi `POST /api/v2/client-sessions/refresh`.
- **Consumer cũ đang dùng `v1`**: Không bị vỡ ngay lập tức vì `/api/v1` vẫn chạy song song trong suốt thời gian chuyển tiếp (90 ngày).

---

## 4. Kế hoạch Deprecation, Thông báo Consumer & Migration

### 4.1. Lộ trình 4 giai đoạn (90 ngày)

| Giai đoạn | Thời điểm | Hành động phía Backend | Kênh thông báo Consumer |
| --- | --- | --- | --- |
| **1. Dual-Run (Chạy song song)** | `T0` | Triển khai `/api/v2` song song với `/api/v1`; cả hai dùng chung PostgreSQL schema (thêm bảng `refresh_tokens` bằng Alembic migration không phá hủy dữ liệu `v1`). | Release Notes trên GitHub, cập nhật Swagger UI (`/docs` có dropdown chọn spec `v1` và `v2`), gửi changelog cho nhóm phát triển Extension. |
| **2. Deprecation Notice** | `T0 + 30 ngày` | Mọi phản hồi từ `/api/v1/*` đính kèm chuẩn HTTP RFC 8594 / RFC 9745:<br>• `Deprecation: true`<br>• `Sunset: Wed, 07 Apr 2027 00:00:00 GMT`<br>• `Link: </openapi/v2/openapi.yaml>; rel="successor-version"` | Chrome Extension phát hiện header `Deprecation: true` và hiển thị thông báo nâng cấp nhẹ cho nhà phát triển; log đếm số request còn gọi `/api/v1`. |
| **3. Warning & Freeze** | `T0 + 60 ngày` | Đóng băng tính năng mới trên `v1` (chỉ vá lỗi bảo mật nghiêm trọng). Gửi nhắc nhở đến các consumer vẫn phát sinh lưu lượng trên `v1`. | Thông báo lần cuối trước 30 ngày ngừng hỗ trợ, kèm migration checklist. |
| **4. Sunset (Ngừng `v1`)** | `T0 + 90 ngày` | Gỡ route `/api/v1/*` và trả về `410 Gone` kèm `ErrorResponse` chỉ dẫn sang `/api/v2` và đường dẫn tài liệu migration. | Ghi nhận trong GitHub Release `v2.1.0`, lưu trữ bản đặc tả `v1` trong nhánh/tag `v1.x`. |

### 4.2. Hướng dẫn Migration nhanh (`v1 → v2`) cho Consumer
1. Đổi `baseUrl` từ `/api/v1` sang `/api/v2`.
2. Đổi luồng lưu phiên: đọc `refresh_token` thay vì `session_token`; mọi request nghiệp vụ chỉ gửi `Authorization: Bearer <access_token>`.
3. Đổi endpoint gia hạn token từ `POST /api/v1/client-sessions/current/token` sang `POST /api/v2/client-sessions/refresh` (gửi `{"refresh_token": "..."}` trong body và lưu đè `refresh_token` mới trả về).
4. Cập nhật bộ đọc dữ liệu list: đọc `response.items` và dùng `response.pagination.has_more` để điều khiển nút *Tải tiếp*.
5. Chạy lại bộ test tích hợp phía consumer (`npm.cmd test` trên Extension) trước khi phát hành bản cập nhật Extension lên Chrome Web Store.

---

## 5. Quy trình Release, Vận hành, Khắc phục sự cố & Bảo trì

### 5.1. Quy trình Release chuẩn
1. **Phát triển trên nhánh riêng**: Tạo nhánh từ `main` (`feat/...`, `fix/...`), mở Pull Request và yêu cầu ít nhất 1 thành viên review.
2. **Kiểm tra tự động trước khi merge**:
   - Backend unit + integration + E2E tests trên PostgreSQL/pgvector (`pytest`).
   - Chrome Extension unit tests (`cd extension && npm.cmd test`).
   - Đồng bộ và kiểm tra đặc tả OpenAPI: chạy `python backend/scripts/bundle_openapi.py` để đảm bảo 100% `$ref` hợp lệ và `openapi.bundled.yaml` khớp với `openapi_modular/`.
3. **Đóng gói & gắn Tag Release**:
   - Merge vào `main`, tạo annotated tag theo SemVer (`git tag -a v1.0.0 -m "Release v1.0.0"`), đẩy tag lên GitHub và tạo GitHub Release kèm changelog + đường dẫn tài liệu.
   - Build image kiểm chứng (`docker compose up --build -d`) và áp dụng migration (`flask db upgrade`).

### 5.2. Vận hành & Giám sát (Monitoring)
- **4 Golden Signals cần theo dõi khi triển khai**:
  - **Latency**: Theo dõi `p50`, `p95`, `p99` tách riêng cho nhóm API thuần DB (`/consents`, `/grade-goals/calculate`) và nhóm API gọi AI (`/documents/sync`, `/chat/sessions/{id}/messages`, `/quiz-reviews`).
  - **Traffic**: Số request/giây (RPS) theo từng endpoint và tỷ lệ lưu lượng giữa `v1` vs `v2`.
  - **Errors**: Tỷ lệ lỗi `4xx` (đặc biệt `401` tăng đột biến báo hiệu lỗi JWT secret/clock skew, `429` báo hiệu vượt rate limit) và `5xx` (`503` từ Gemini/OpenAI/Ollama).
  - **Saturation**: Kết nối PostgreSQL pool, bộ nhớ/CPU của container `db` (đặc biệt khi truy vấn vector `pgvector`), và hạn mức token/RPM của AI provider.
- **Chính sách Logging an toàn**:
  - Ghi log cấu trúc (JSON) gồm `timestamp`, `request_id`, `method`, `path`, `status_code`, `latency_ms`, `error_code`.
  - **Tuyệt đối không ghi log**: `Authorization`, `X-Session-Token`, `GEMINI_API_KEY`, `SECRET_KEY`, `JWT_SECRET`, nội dung file PDF hoặc bài làm quiz của sinh viên.

### 5.3. Quy trình Khắc phục sự cố (Incident Response & Rollback)

| Sự cố | Dấu hiệu nhận biết | Xử lý tức thời (Mitigation) | Khắc phục gốc rễ |
| --- | --- | --- | --- |
| **AI Provider quá tải / hết quota** | Tăng đột biến `503 LLM_UNAVAILABLE` / `EMBEDDING_UNAVAILABLE` | Chuyển biến môi trường `LLM_PROVIDER` / `EMBEDDING_PROVIDER` sang nhà cung cấp dự phòng (`openai` hoặc `ollama`) và restart container `backend`. | Thiết lập retry backoff có giới hạn, theo dõi quota và cảnh báo sớm khi đạt 80%. |
| **Lộ `JWT_SECRET` hoặc `SECRET_KEY`** | Phát hiện secret bị commit/lộ | Xoay ngay `JWT_SECRET` mới và restart `backend` → toàn bộ JWT cũ lập tức vô hiệu (`401`), Extension tự dùng `session_token` làm mới JWT mới. | Nếu lộ cả DB/token hash, thu hồi hàng loạt `client_sessions` (`UPDATE client_sessions SET revoked_at = NOW()`). |
| **Lỗi release gây crash `500`** | Lỗi tăng ngay sau khi deploy phiên bản mới | Rollback Docker image về tag ổn định trước đó (`v1.0.x`); nếu đã chạy migration schema lỗi, thực hiện `flask db downgrade -1` (chỉ dùng khi migration có kế hoạch rollback an toàn). | Bổ sung regression test cho ca lỗi trước khi release lại. |
| **Truy vấn vector chậm khi dữ liệu lớn** | Latency `p95` của `/documents/search` và RAG tăng mạnh | Giới hạn số chunk truy xuất (`RETRIEVAL_LIMIT`) và kiểm tra `EXPLAIN ANALYZE` trên bảng `document_chunks`. | Chốt cố định model/chiều embedding (ví dụ `1536`), tạo migration bổ sung chỉ mục ANN (`HNSW` hoặc `IVFFlat`) trên cột `embedding`. |

### 5.4. Kế hoạch Bảo trì sau triển khai
- **Dọn dữ liệu định kỳ**: Chạy cron job định kỳ xóa các `client_sessions` đã hết hạn quá thời gian lưu giữ (cascade tự dọn dữ liệu phụ thuộc theo thiết kế FK trong [database.md](database.md)).
- **Đổi mô hình Embedding**: Khi nâng cấp `EMBEDDING_MODEL` hoặc số chiều vector, tận dụng cơ chế `active_index_generation` để lập chỉ mục lại tài liệu theo thế hệ mới mà không làm hỏng trích dẫn lịch sử cũ.
- **Cập nhật bảo mật**: Rà soát định kỳ các gói Python trong `backend/pyproject.toml` (`Flask`, `SQLAlchemy`, `psycopg`, `pypdf`, `openai`, `httpx`) và quyền tối thiểu trong `extension/manifest.json`.
