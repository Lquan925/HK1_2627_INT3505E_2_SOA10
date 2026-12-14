# AI Student Assistant

## Tài liệu Sản phẩm & Bảo vệ Cuối kỳ (Final Release `v1.0.0`)

- **Bắt đầu nhanh & Developer Experience:** [Quickstart & DX Guide](docs/quickstart.md)
- **Quản lý vòng đời API (`v1 → v2`, deprecation, vận hành):** [API Lifecycle Plan](docs/lifecycle-plan.md)
- **Rà soát bảo mật & Kịch bản Demo Security:** [Security Review Report](docs/security-review.md) · [scripts/demo_security.py](scripts/demo_security.py)
- **Báo cáo cuối kỳ & đóng góp nhóm:** [Báo cáo cuối kỳ](docs/final-report.md)
- **Đặc tả API:** [OpenAPI modular](backend/openapi/openapi_modular/openapi_modular/openapi.yaml) · [OpenAPI gộp](backend/openapi/openapi.bundled.yaml) · Swagger UI tại `/docs/`

## Cập nhật hiện tại (05/12/2026)

- **AI mặc định dùng Google Gemini**: Chỉ cần 1 `GEMINI_API_KEY` (tạo miễn phí tại [Google AI Studio](https://aistudio.google.com/apikey)) cho cả LLM (`gemini-3.5-flash-lite`) và Embedding (`gemini-embedding-001`, 1536 chiều). Vẫn hỗ trợ chuyển sang `openai` hoặc `ollama` qua biến môi trường. Xem cấu hình chi tiết tại [backend/README.md](backend/README.md#dùng-gemini-với-một-api-key).
- **Backend hoàn chỉnh các module nghiệp vụ**: Auth/Consent (UC02), Documents sync/search/chunk/summarize đã ghép `DOCUMENT_CHAT` (UC04–05), Chat `GENERAL` & `COURSE_CONTEXT` RAG (UC03–04), Quiz Review (UC06), Comment Suggestion (UC07), Grade Planning (UC08–09) và Recommendations (UC10).
- **Chrome Extension MV3** ([extension/README.md](extension/README.md)): Sidebar UET StudyMate tự động đọc ngữ cảnh trang Portal (`Home/Modules`, `Modules Item`, `Files`, `Quiz`, `Grades`), tìm và tải PDF Portal qua `s3.evgcloud.net` sau khi người dùng xác nhận, tự động cấp consent phạm vi tất cả môn (`ALL_AUTHORIZED_COURSES`) khi đồng bộ, và nối đủ các màn hình Chat, Tài liệu, Tóm tắt, Review Quiz, Mục tiêu điểm, Gợi ý ôn tập.
- **Chế độ demo local với Portal thật**: Khi chạy trên `127.0.0.1`, bật `LOCAL_DEMO_ENABLED=true`, `LOCAL_DEMO_OWNER_ID=*`, `LOCAL_DEMO_COURSE_IDS=*` trong `.env` (gốc cho Docker, `backend/.env` cho Python) để tự động chấp nhận mọi phiên mới và mọi mã môn Portal mà không cần sửa `.env` lại. Mặc định tắt ở môi trường triển khai chung; không thay thế xác minh ghi danh từ hệ thống trường.

### Khởi chạy nhanh với Gemini (cho cả nhóm)

1. Lấy `GEMINI_API_KEY` tại [Google AI Studio](https://aistudio.google.com/apikey).
2. Sao chép `.env.docker.example` thành `.env` ở thư mục gốc (nếu chạy Docker) hoặc `backend/.env.example` thành `backend/.env` (nếu chạy Python trực tiếp), điền `GEMINI_API_KEY` (và đặt `LOCAL_DEMO_ENABLED=true`, `LOCAL_DEMO_OWNER_ID=*`, `LOCAL_DEMO_COURSE_IDS=*` để demo với Portal UET trên máy cá nhân). Không commit file `.env`.
3. Chạy backend + PostgreSQL/pgvector:
   ```powershell
   docker compose up --build -d
   docker compose exec backend python -m flask --app wsgi:app db upgrade
   ```
4. Kiểm tra AI trước khi dùng:
   ```powershell
   docker compose exec backend python scripts/check_ai.py --check-only
   docker compose exec backend python scripts/check_ai.py --general --embedding --grounded
   ```
5. Cài extension theo [extension/README.md](extension/README.md) (`chrome://extensions` → **Load unpacked** → thư mục `extension`), mở sidebar, kết nối `http://127.0.0.1:8000/api/v1` và bấm **Lưu & kết nối**.

## Snapshot tuần 13 (01/12/2026)

- Các số liệu tuần 13 dưới đây là snapshot lịch sử ngày 01/12/2026 (trước khi ghép Gemini, `DOCUMENT_CHAT`, Quiz Review, Comment, Recommendation và Extension):
  - Bộ test SQLite và PostgreSQL/pgvector: **641 passed, 0 failed, 0 errors, 0 skipped** ([JUnit XML](tests/evidence/week13-junit.xml)).
- [Phân công triển khai hiện tại](docs/modules.md) và [backlog](docs/backlog.md).

### Chạy demo Swagger với dữ liệu mẫu

1. Chạy PostgreSQL và backend theo hướng dẫn Docker bên dưới. Nếu Swagger mở được nhưng mọi API trả HTML 404, build lại backend: `docker compose up --build -d backend`.
2. Chạy migration: `docker compose exec backend python -m flask --app wsgi:app db upgrade`.
3. Tại `http://localhost:8000/docs/`, gọi `POST /client-sessions`. Lấy `client_session_id` và `session_token` trong **Server response 201**, không lấy Example Value.
4. Cài backend Python theo [hướng dẫn backend](backend/README.md). Cấu hình `backend/.env` để kết nối cùng database với Docker, dùng cổng PostgreSQL được publish trên máy (không nhầm cổng nội bộ 5432), và provider AI hợp lệ. Không commit file `.env`.
5. Mở PowerShell tại `backend/`, thay giá trị bên dưới bằng UUID phiên thật rồi chạy từng dòng:

```powershell
$env:DEMO_OWNER_ID = "<client_session_id dạng UUID>"
# Chỉ cần dòng dưới nếu dùng Ollama local thay cho Gemini:
# $env:OLLAMA_CONTEXT_LENGTH = "16384"
.\.venv\Scripts\python.exe demo_server.py
```

Mặc định `backend/.env` dùng Gemini (`GEMINI_API_KEY`); biến `OLLAMA_CONTEXT_LENGTH` chỉ áp dụng khi chạy Ollama local. Giữ terminal mở, truy cập `http://127.0.0.1:8001/docs/`, Authorize bằng **session_token của cùng phiên**, không thêm `Bearer`.

Demo server giới hạn một owner, môn `SOA`, nguồn `demo-soa-01`; đây là bộ quyền mẫu, không xác minh Portal thật. Không dùng cấu hình demo để triển khai production.

6. Gọi `PUT /consents` với body sau. Lặp lại cho purpose `KNOWLEDGE_SEARCH` để thử tìm kiếm:

```json
{
  "data_category": "COURSE_DOCUMENTS",
  "purpose": "KNOWLEDGE_QA",
  "is_granted": true,
  "scope": {"type": "SELECTED_COURSES", "course_ids": ["SOA"]}
}
```

7. Gọi `POST /documents/sync`, chọn `application/json`, dán toàn bộ [JSON mẫu 8 mục](docs/demo-data/soa-search-rag.sync.json). Response 200/201 phải có `index_status=INDEXED`; giữ UUID `id` tài liệu. [Bản TXT](docs/demo-data/soa-search-rag.txt) dùng để đọc nội dung. Đồng bộ lại cùng mã nguồn cập nhật tài liệu demo cũ.
8. Search: `GET /documents/search`, điền `query=versioning`, `course_id=SOA`, `document_id=<UUID tài liệu>`, `limit=3`; bỏ trống `document_ids`. Đổi query thành `quá hạn` rồi Execute lại. Search trả đoạn nguồn và điểm liên quan, không sinh câu trả lời mới.
9. Tạo chat: `POST /chat/sessions` với `{"mode":"COURSE_CONTEXT","course_id":"SOA"}`. Dùng `id` chat trả về làm `session_id` cho `POST /chat/sessions/{session_id}/messages`:

```json
{
  "content": "Theo tài liệu, thư viện hỗ trợ song song v1 và v2 bao nhiêu ngày?",
  "document_ids": ["<UUID tài liệu>"]
}
```

Kỳ vọng trả lời 45 ngày, có citation Mục 4. Có thể hỏi tiếp phí trễ 3 ngày với 2 cuốn (12.000 đồng, Mục 7), rồi GET lịch sử để kiểm tra USER/ASSISTANT và citation đã lưu. Hỏi tên người vận hành production để kiểm tra mô hình thông báo thiếu thông tin.

10. Đổi consent `KNOWLEDGE_QA` thành `is_granted=false`, gọi lại lịch sử có dùng tài liệu hoặc gửi câu hỏi dùng tài liệu: kỳ vọng 403. Cấp lại để tiếp tục demo. Token hết hạn/thu hồi trả 401. Không chụp token/API key vào bằng chứng nộp bài.

Nếu gặp lỗi `LLM_UNAVAILABLE` / `EMBEDDING_UNAVAILABLE` với Gemini, kiểm tra `GEMINI_API_KEY`, hạn mức Free Tier và chạy `scripts/check_ai.py`. (Nếu chuyển sang Ollama local và gặp `OLLAMA_CONTEXT_TOO_LARGE`, tạo chat mới để giảm lịch sử hoặc tăng `OLLAMA_CONTEXT_LENGTH`). Nếu timeout, kiểm tra mạng/model; không bấm Execute nhiều request cùng lúc.

### Chạy lại bộ test

```powershell
docker compose -f compose.yaml -f compose.database-tests.yaml run --build --rm tests
```

Các test dùng schema PostgreSQL riêng rồi tự dọn, không xóa bảng ứng dụng. Khi không cấu hình `TEST_DATABASE_URL` hoặc `TEST_DB_*`, các ca PostgreSQL sẽ SKIP. Trong lần kiểm tra đầy đủ ngày 01/12/2026, fixture cleanup đã được sửa để xóa citation trước liên kết nguồn; test RAG dựng generation/chunk hợp lệ thay vì vi phạm trigger database.

Collection dùng thử: [Postman Search/RAG](contracts/http/examples/AI-Student-Assistant.postman_collection.json). Điền `base_url=http://127.0.0.1:8001/api/v1`, `course_id=SOA`, token và document ID tại máy; không lưu token thật vào Git.

Khung Chrome Extension và backend Flask theo [tài liệu SOA](https://docs.google.com/document/d/1RdrPaiqRVWgo-E0XVKrm6I3uy3kMsrF4lWUEg6vdPHw/edit).

## Cấu trúc module

```text
backend/src/student_assistant/
├── modules/
│   ├── auth/               # Danh tính ứng dụng, cấp quyền (UC02)
│   ├── chat/               # RAG, hỏi đáp và tìm kiếm (UC03–04)
│   ├── documents/          # Nhập, lập chỉ mục, tóm tắt (UC02,04,05)
│   ├── quiz_review/        # Đánh giá tham khảo quiz (UC06)
│   ├── grade_planning/     # Mục tiêu và dự tính điểm (UC08–09)
│   ├── comments/           # Gợi ý comment (UC07)
│   └── recommendations/    # Gợi ý ôn tập (UC10)
├── api/                   # Đăng ký Blueprint của các module
├── shared/                # Validation dùng chung
├── integrations/          # LLM, embedding, API Portal được cho phép
├── factory.py             # Khởi tạo Flask và nạp model các module
├── extensions.py          # SQLAlchemy, Migrate dùng chung
├── config.py
├── errors.py
└── logging.py

extension/src/
├── sidebar/features/      # consent, chat, documents, quiz-review,
│                          # comments, grade-planning, recommendations
├── sidebar/components/
├── content/               # portal-adapters, extractors
├── background/            # messaging, storage
└── shared/                # constants, types, utils

contracts/                 # Hợp đồng REST và extension message
infrastructure/            # PostgreSQL + pgvector, container
backend/migrations/        # Migration chung cho ứng dụng
docs/                      # Kiến trúc, use case và bảng nhận module
tests/e2e/                 # Kiểm thử xuyên suốt
```

Mỗi thư mục nghiệp vụ chứa `api.py`, `service.py`, `schemas.py`; module có dữ liệu riêng có thêm `repository.py`, `models.py`. Document sở hữu `vector_repository.py` để Chat tái sử dụng. Recommendation sở hữu bảng phân tích, bằng chứng, chủ đề và đề xuất; Comment sinh kết quả tức thời nên không có bảng riêng. Các model hiện mô tả đủ 18 bảng theo ERD, kèm migration đầu tiên `0001_initial`.

Mỗi thành viên nhận một thư mục trong `modules/` và phần UI tương ứng. Backend vẫn là một ứng dụng Flask, các module dùng chung cơ sở dữ liệu và hạ tầng AI.

## Chạy nhanh cho cả nhóm bằng Docker

Cài Docker Desktop, bật chế độ Linux containers và mở terminal tại thư mục gốc của repo:

```sh
docker compose up --build -d
docker compose exec backend python -m flask --app wsgi:app db upgrade
docker compose exec backend python -m flask --app wsgi:app db current
# Tùy chọn: thêm dữ liệu phát triển mẫu, giữ nguyên bản ghi đã tồn tại.
docker compose exec backend python -m flask --app wsgi:app db-seed-demo
```

- Swagger UI: [http://localhost:8000/docs/](http://localhost:8000/docs/).
- Đặc tả OpenAPI: [http://localhost:8000/openapi/openapi.yaml](http://localhost:8000/openapi/openapi.yaml).
- PostgreSQL có pgvector: `localhost:5432`; database và tài khoản mặc định là `ai_student_assistant`, mật khẩu phát triển là `student_assistant_local`.

Không cần cài Python, PostgreSQL hoặc Node.js trên máy khi chạy bằng Docker. Lần đầu Docker tải image và cài phụ thuộc. Backend chờ PostgreSQL sẵn sàng rồi khởi động; cần chạy `db upgrade` để tạo bảng. Dữ liệu database được giữ trong volume khi dừng container. Seed chỉ là fixture phát triển: tài liệu ở trạng thái `PENDING`, không có vector hay câu trả lời AI giả và không cung cấp token đăng nhập.

Nếu cổng 8000 hoặc 5432 đang được sử dụng, sao chép `.env.docker.example` thành `.env` ở thư mục gốc rồi đổi `API_PORT` hoặc `POSTGRES_PORT`. Ví dụ `API_PORT=8001` thì mở `http://localhost:8001/docs/`. File `backend/.env` dành cho chạy Python cục bộ, không được dùng làm cấu hình Docker.

Xem [hướng dẫn Docker](infrastructure/docker/README.md) để đọc log, chạy test, quản lý database và cập nhật mã nguồn. Documents và [Chat](backend/src/student_assistant/modules/chat/README.md) đã có route. Chat hỗ trợ gửi câu hỏi GENERAL và COURSE_CONTEXT với RAG, lưu USER/ASSISTANT và đã ghép token/consent Auth thật; các luồng dùng nguồn Portal cần bộ xác minh quyền `PORTAL_ACCESS`.

Xem [thiết kế database](docs/database.md) để biết bảng của từng module, khóa ngoại và cách đổi schema. Cột embedding dùng `vector` chưa cố định chiều; nhóm cần chốt model/kích thước trước khi thêm chỉ mục ANN và luôn lọc cùng model/chiều khi truy vấn.

## Phối hợp phát triển

Documents đã dùng chung Auth và cấu hình AI với Chat qua adapter mặc định trong
factory. Xem [hướng dẫn ghép và thử sync → RAG](backend/src/student_assistant/modules/documents/README.md).
Các luồng sử dụng nguồn vẫn cần `PORTAL_ACCESS` để xác minh quyền hiện hành.

1. Nhận module tại [bảng chia việc](docs/modules.md), xem [kiến trúc](docs/architecture.md) và [UC01–UC10](docs/use-cases.md).
2. Cài và chạy theo [backend/README.md](backend/README.md).
3. Chốt request/response tại [OpenAPI](backend/openapi/openapi_modular/openapi_modular/openapi.yaml) và message tại `contracts/extension-messages/` trước khi ghép UI/backend. Xem [hướng dẫn bundle/lint](backend/openapi/openapi_modular/openapi_modular/README.md).
4. Thêm nghiệp vụ và kiểm thử trong module mình nhận; phối hợp khi đổi cấu hình chung, đăng ký Blueprint hoặc migration.

Backend đã hoàn thiện các module Auth/Consent, Documents (sync/search/chunk/summarize với `DOCUMENT_CHAT`), Chat (`GENERAL` và `COURSE_CONTEXT` RAG), Grade Planning, Quiz Review, Comments, Recommendations cùng các client AI (`gemini`, `openai`, `ollama`) và Chrome Extension MV3. Xác minh ghi danh chính thức từ hệ thống nhà trường vẫn chờ API chính thức của Portal (`PORTAL_ACCESS`); chế độ `LOCAL_DEMO_ENABLED` chỉ dành cho demo cục bộ trên `127.0.0.1`. Consent không thay thế quyền truy cập nguồn Portal; không thu mật khẩu/token Portal, không tự sửa điểm hay gửi comment; API key AI chỉ đặt ở backend. RAG luôn giới hạn theo người dùng/môn và trích dẫn nguồn nguyên văn có thật; tính điểm dùng công thức và trọng số thực tế.
