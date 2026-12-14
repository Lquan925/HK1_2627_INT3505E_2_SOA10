# AI Student Assistant API — Quickstart & Developer Experience Guide

Tài liệu này định vị **AI Student Assistant API** như một sản phẩm dịch vụ (API as a Product) và hướng dẫn nhà phát triển tích hợp thành công từ con số 0 trong vòng **5 phút**.

---

## 1. API as a Product: Giá trị, Consumer & Chỉ số thành công

### 1.1. Giá trị mang lại cho API Consumers
**AI Student Assistant API** cung cấp lớp dịch vụ AI học tập chuẩn REST giúp các ứng dụng phía client tích hợp nhanh các năng lực hỏi đáp tài liệu (RAG), tóm tắt, đánh giá tham khảo quiz, gợi ý phản hồi giảng viên, tính toán kế hoạch điểm và phân tích điểm yếu học tập mà **không cần tự xây hạ tầng AI/pgvector**:
- **Consent-first & Privacy-by-Design**: Không thu thập mật khẩu hay cookie đăng nhập LMS/Portal; mọi truy xuất dữ liệu đều kiểm tra quyền rõ ràng theo từng cặp `(data_category, purpose, scope)`.
- **Chống bịa đặt có kiểm chứng (Grounded RAG)**: Mọi câu trả lời từ tài liệu và bản tóm tắt đều bắt buộc đi kèm trích dẫn nguyên văn (`citations`) khớp 100% với đoạn nguồn trong database, hoặc trả về `INSUFFICIENT_CONTEXT`.
- **Độc lập nhà cung cấp AI (Provider-agnostic)**: Client gọi cùng một hợp đồng REST duy nhất bất kể backend đang chạy **Google Gemini**, **OpenAI** hay **Ollama local**.

### 1.2. Đối tượng Consumer & Trường hợp sử dụng chính
| Nhóm Consumer | Trường hợp sử dụng tiêu biểu | Nhóm Endpoint chính |
| --- | --- | --- |
| **Chrome Extension (`UET StudyMate`)** | Đọc trực tiếp PDF/Modules/Quiz/Điểm trên Canvas/UET Portal và tương tác ngay tại Side Panel. | Toàn bộ 7 nhóm (`ClientSessions`, `Consents`, `Documents`, `Chat`, `QuizReviews`, `GradePlanning`, `Recommendations`) |
| **Ứng dụng Web / Mobile học tập** | Tích hợp trợ lý ôn thi, lập mục tiêu điểm GPA và hỏi đáp giáo trình riêng cho sinh viên. | `ClientSessions`, `Consents`, `Documents`, `Chat`, `GradePlanning` |
| **Công cụ nội bộ / LMS Plugin của trường** | Tích hợp trực tiếp vào cổng đào tạo với verifier `PORTAL_ACCESS` xác thực ghi danh chính thức. | `Documents`, `QuizReviews`, `Recommendations` |

### 1.3. Chỉ số đánh giá thành công (Success Metrics / KPIs)
| Nhóm chỉ số | Chỉ số cụ thể | Mục tiêu |
| --- | --- | --- |
| **Developer Experience (DX)** | Time to First Successful API Call (TTFC) | ≤ 5 phút từ lúc clone repo |
| **Developer Experience (DX)** | Độ phủ đặc tả OpenAPI + Swagger UI thử trực tiếp | 100% endpoint (23/23 operations) |
| **Hiệu năng & Ổn định** | Latency `p95` nhóm API thuần DB (Auth, Consent, Grade) | ≤ 200 ms |
| **Hiệu năng & Ổn định** | Error rate `5xx` trên các request hợp lệ | < 1% |
| **Chất lượng AI & Bảo mật** | Tỷ lệ trích dẫn khớp nguyên văn nguồn trên RAG/Summary | 100% (ép kiểm tra ở backend) |
| **Chất lượng AI & Bảo mật** | Số ca rò rỉ dữ liệu chéo phiên hoặc vượt consent | 0 |

---

## 2. Quickstart Guide (Chạy trong 5 phút)

### Bước 1: Chuẩn bị môi trường
- Cài đặt **Docker Desktop** (bật Linux containers).
- Chuẩn bị `GEMINI_API_KEY` miễn phí từ [Google AI Studio](https://aistudio.google.com/apikey) *(hoặc dùng Ollama local nếu không dùng cloud AI)*.

### Bước 2: Cấu hình biến môi trường
Tại thư mục gốc repo, sao chép file mẫu thành `.env`:
```powershell
Copy-Item .env.docker.example .env
```
Mở `.env` và điền tối thiểu các biến sau (không commit `.env` lên Git):
```dotenv
API_PORT=8000
POSTGRES_PORT=5433
SECRET_KEY=soa-local-demo-secret-key-at-least-32-chars
JWT_TTL_SECONDS=900
GEMINI_API_KEY=<your-gemini-api-key>
LLM_PROVIDER=gemini
LLM_MODEL=gemini-3.5-flash-lite
EMBEDDING_PROVIDER=gemini
EMBEDDING_MODEL=gemini-embedding-001
EMBEDDING_DIMENSIONS=1536
LOCAL_DEMO_ENABLED=true
LOCAL_DEMO_OWNER_ID=*
LOCAL_DEMO_COURSE_IDS=*
```

### Bước 3: Khởi động dịch vụ & tạo schema Database
```powershell
docker compose up --build -d
docker compose exec backend python -m flask --app wsgi:app db upgrade
```
- **Swagger UI (tài liệu tương tác):** [http://127.0.0.1:8000/docs/](http://127.0.0.1:8000/docs/)
- **Đặc tả OpenAPI gốc:** [http://127.0.0.1:8000/openapi/openapi.yaml](http://127.0.0.1:8000/openapi/openapi.yaml)
- **Bản gộp OpenAPI cho Postman/Codegen:** [backend/openapi/openapi.bundled.yaml](../backend/openapi/openapi.bundled.yaml)

---

## 3. Hướng dẫn Authentication

API hỗ trợ hai cơ chế vận chuyển song song cho cùng một phiên `client_sessions` trong database:

| Cơ chế | Header HTTP | Thời hạn | Khuyến nghị sử dụng |
| --- | --- | --- | --- |
| **Bearer JWT (Khuyên dùng)** | `Authorization: Bearer <access_token>` | 15 phút (`JWT_TTL_SECONDS=900`) | Mọi consumer mới (Chrome Extension, Web/Mobile, Swagger UI `bearerAuth`). |
| **Session Token (Legacy / Refresh)** | `X-Session-Token: <session_token>` | 30 ngày | Tương thích client cũ và dùng để gọi `POST /client-sessions/current/token` xin cấp lại Bearer JWT mới khi hết 15 phút. |

**Quy tắc quan trọng:**
1. **Chỉ gửi 1 trong 2 header** trên mỗi request; gửi đồng thời hai giá trị khác nhau sẽ bị từ chối với `400 BAD_REQUEST` (`AMBIGUOUS_SESSION_TOKEN`).
2. **Thu hồi tức thì:** Gọi `DELETE /api/v1/client-sessions/current` sẽ vô hiệu hóa ngay lập tức cả `session_token` lẫn mọi Bearer JWT còn hạn 15 phút.
3. **Định dạng lỗi thống nhất (`ErrorResponse`):** Mọi lỗi `4xx`/`5xx` đều trả cấu trúc:
   ```json
   {
     "error_code": "UNAUTHORIZED",
     "message": "Thiếu, sai, hết hạn hoặc bị thu hồi token phiên (Bearer hoặc X-Session-Token).",
     "details": null
   }
   ```

---

## 4. Ví dụ Request / Response nhanh

### 4.1. Tạo phiên & lấy Bearer JWT
```http
POST /api/v1/client-sessions
```
**Response `201 Created`:**
```json
{
  "client_session_id": "21833ba6-2eb2-48dc-9b05-a46bd12f3a2e",
  "session_token": "Ctei9Te4sObpLFCBairo1ux7ittcF9A-kbg15hX2FwA",
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "Bearer",
  "expires_at": "2027-01-07T16:27:05+00:00"
}
```

### 4.2. Cấp Consent cho tài liệu học tập
```http
PUT /api/v1/consents
Authorization: Bearer <access_token>
Content-Type: application/json

{
  "data_category": "COURSE_DOCUMENTS",
  "purpose": "KNOWLEDGE_QA",
  "is_granted": true,
  "scope": { "type": "ALL_AUTHORIZED_COURSES", "course_ids": [] }
}
```
**Response `200 OK`:** Trả đối tượng `DataConsent` với `"is_granted": true`.

### 4.3. Đồng bộ tài liệu & Lập chỉ mục vector
```http
POST /api/v1/documents/sync
Authorization: Bearer <access_token>
Content-Type: application/json

{
  "course_id": "7040",
  "external_doc_id": "90001",
  "title": "Chuong 1 - SOA",
  "purpose": "KNOWLEDGE_QA",
  "sections": [
    {
      "location_label": "Slide 1",
      "text": "SOA xây dựng hệ thống từ các dịch vụ liên kết lỏng lẻo (loose coupling) giao tiếp qua hợp đồng chuẩn REST hoặc SOAP."
    }
  ]
}
```
**Response `201 Created`:** Trả `DocumentMetadata` với `"index_status": "INDEXED"` và `id` (`document_id`).

---

## 5. Workflow tích hợp End-to-End mẫu (Python)

Đoạn mã Python sau minh họa trọn vẹn một luồng tích hợp thực tế cho developer: **Khởi tạo phiên JWT → Cấp Consent → Sync tài liệu → Hỏi đáp RAG có trích dẫn → Gia hạn JWT → Thu hồi phiên**.

```python
import httpx

BASE = "http://127.0.0.1:8000/api/v1"

with httpx.Client(base_url=BASE, timeout=60.0) as client:
    # 1. Tạo phiên ẩn danh & lấy Bearer JWT
    session = client.post("/client-sessions").json()
    jwt_headers = {"Authorization": f"Bearer {session['access_token']}"}
    session_headers = {"X-Session-Token": session["session_token"]}

    # 2. Cấp consent cho mục đích hỏi đáp theo tài liệu (KNOWLEDGE_QA)
    client.put(
        "/consents",
        headers=jwt_headers,
        json={
            "data_category": "COURSE_DOCUMENTS",
            "purpose": "KNOWLEDGE_QA",
            "is_granted": True,
            "scope": {"type": "ALL_AUTHORIZED_COURSES", "course_ids": []},
        },
    ).raise_for_status()

    # 3. Đồng bộ tài liệu để backend tạo chunk và vector embedding
    doc = client.post(
        "/documents/sync",
        headers=jwt_headers,
        json={
            "course_id": "7040",
            "external_doc_id": "90001",
            "title": "Bai giang SOA",
            "purpose": "KNOWLEDGE_QA",
            "sections": [
                {
                    "location_label": "Slide 1",
                    "text": "SOA xây dựng hệ thống từ các dịch vụ độc lập, loose coupling và giao tiếp qua REST hoặc SOAP.",
                }
            ],
        },
    ).json()

    # 4. Tạo phiên chat COURSE_CONTEXT và gửi câu hỏi RAG
    chat = client.post(
        "/chat/sessions",
        headers=jwt_headers,
        json={"mode": "COURSE_CONTEXT", "course_id": "7040", "course_name": "SOA"},
    ).json()

    answer = client.post(
        f"/chat/sessions/{chat['id']}/messages",
        headers=jwt_headers,
        json={
            "content": "SOA giao tiếp qua chuẩn nào?",
            "document_ids": [doc["id"]],
        },
    ).json()
    print("Trả lời:", answer["content"])
    print("Trích dẫn:", answer["citations"])

    # 5. Làm mới Bearer JWT (khi gần hết 15 phút) bằng session_token
    refreshed = client.post("/client-sessions/current/token", headers=session_headers).json()
    new_jwt_headers = {"Authorization": f"Bearer {refreshed['access_token']}"}

    # 6. Thu hồi phiên khi người dùng đăng xuất (chặn ngay cả JWT vừa cấp)
    client.delete("/client-sessions/current", headers=new_jwt_headers).raise_for_status()
```

---

## 6. Hướng phát triển tiếp theo & Mô hình cung cấp dịch vụ

### 6.1. Lộ trình nâng cấp kỹ thuật
1. **Tích hợp xác thực nhà trường (`PORTAL_ACCESS` thật)**: Kết nối OAuth2/LTI hoặc API ghi danh chính thức của UET Portal để thay thế `LOCAL_DEMO_ENABLED`.
2. **Tối ưu hiệu năng RAG & Streaming**: Chốt model embedding để tạo chỉ mục ANN (`HNSW`) trong `pgvector`, hỗ trợ phản hồi streaming (SSE) cho câu trả lời dài.
3. **Mở rộng Rate Limiting phân tán & CI/CD**: Chuyển kho lưu Rate Limiter từ in-memory ([`shared/rate_limit.py`](../backend/src/student_assistant/shared/rate_limit.py)) sang Redis (`Flask-Limiter` + Nginx) khi chạy nhiều replica ở production và thiết lập GitHub Actions CI tự động chạy test + coverage + OpenAPI lint.

### 6.2. Đề xuất mô hình cung cấp dịch vụ (Nếu mở rộng thành Public / Campus API)

| Gói dịch vụ | Đối tượng | Giới hạn Rate Limit | Hạ tầng AI & Lưu trữ | Hỗ trợ & SLA |
| --- | --- | --- | --- | --- |
| **Community / Local** | Sinh viên tự host cục bộ | Không giới hạn (BYOK — tự mang API key hoặc Ollama local) | Docker Compose + PostgreSQL local | Mã nguồn mở, tài liệu Quickstart |
| **University Campus** | Trường đại học (vd: UET–VNU) | 60 req/phút/phiên (10 req/phút cho AI) | Tích hợp SSO/LTI của trường, DB quản lý tập trung, HNSW index | SLA 99.5%, audit log tuân thủ quyền riêng tư |
| **LMS Partner API** | Nền tảng EdTech / LMS bên thứ 3 | 300+ req/phút theo tenant, quota token riêng | Multi-tenant isolation, `v2` Refresh Token Rotation, webhook sự kiện | SLA 99.9%, hỗ trợ kỹ thuật & migration |
