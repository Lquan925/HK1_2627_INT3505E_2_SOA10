# Student Assistant API

Backend Flask tổ chức theo module nghiệp vụ tại `src/student_assistant/modules/`:

| Thư mục | Use case |
| --- | --- |
| `auth/` | Danh tính ứng dụng và quyền dữ liệu (UC02) |
| `chat/` | RAG, hỏi đáp, tìm kiếm (UC03–04) |
| `documents/` | Nhập, chia đoạn, lập chỉ mục và tóm tắt (UC02,04,05) |
| `quiz_review/` | Đánh giá quiz đã chấm (UC06) |
| `grade_planning/` | Mục tiêu và tính điểm (UC08–09) |
| `comments/` | Gợi ý phản hồi (UC07) |
| `recommendations/` | Gợi ý ôn tập (UC10) |

Trong từng module: `api.py` nhận HTTP; `schemas.py` kiểm tra request/response; `service.py` xử lý nghiệp vụ; `repository.py` và `models.py` quản lý dữ liệu nếu module sở hữu dữ liệu. Document có thêm `vector_repository.py`. Recommendation có model phân tích, bằng chứng, chủ đề và đề xuất; Comment tái sử dụng dữ liệu Quiz Review và không lưu bảng riêng.

`api/__init__.py` đăng ký Blueprint; `factory.py` nạp model từ từng module để SQLAlchemy/Migrate thấy metadata. Các URL `/api/v1/...` giữ nguyên. `shared/validation.py` dành cho validation dùng chung; `integrations/` chứa client AI. Model dùng `db` từ `extensions.py`.

Phần database đã có 18 model theo ERD, revision `0001_initial` và lệnh seed phát triển. Tất cả các module nghiệp vụ (`auth`, `documents` kèm tóm tắt qua `DOCUMENT_CHAT`, `chat` GENERAL/RAG, `grade_planning`, `quiz_review`, `comments`, `recommendations`) và client AI (`gemini` mặc định, `openai`, `ollama`) đã được triển khai và nối trong `factory.py`. Quyền môn/nguồn Portal chính thức vẫn cần `PORTAL_ACCESS` (khi demo cục bộ trên `127.0.0.1` có thể bật `LOCAL_DEMO_ENABLED=true`): xem [Chat và Auth](src/student_assistant/modules/chat/README.md) và [client AI](src/student_assistant/integrations/README.md). Xem [OpenAPI](openapi/openapi_modular/openapi_modular/openapi.yaml), [hướng dẫn bundle/lint](openapi/openapi_modular/openapi_modular/README.md), [database](../docs/database.md) và [bảng chia việc](../docs/modules.md).

## Chạy bằng Docker

Factory đã ghép Documents với token/consent thật, `DOCUMENT_CHAT` cho tóm tắt và client AI dùng chung với Chat. Xem [hướng dẫn nhập tài liệu → hỏi đáp RAG](src/student_assistant/modules/documents/README.md) và mục **Dùng Gemini với một API key** bên dưới để cấu hình AI, quyền demo local và chạy thử toàn bộ luồng.

Từ thư mục gốc repo, chạy `docker compose up --build -d`, sau đó mở `http://localhost:8000/docs/`. Compose khởi động backend bằng Waitress và PostgreSQL có pgvector. Không cần tạo môi trường Python trên máy. Xem [hướng dẫn Docker](../infrastructure/docker/README.md) để đổi cổng, chạy test và quản lý database.

Áp dụng schema và tùy chọn thêm fixture phát triển từ thư mục gốc:

```sh
docker compose exec backend python -m flask --app wsgi:app db upgrade
docker compose exec backend python -m flask --app wsgi:app db current
docker compose exec backend python -m flask --app wsgi:app db-seed-demo
```

Seed chạy lại không ghi đè bản ghi hiện có. Dữ liệu mẫu gồm hai phiên/hai môn, consent, tài liệu `PENDING`, mục tiêu điểm và tin nhắn người dùng; không tạo embedding hoặc câu trả lời AI giả, không cung cấp token đăng nhập. Các ID mẫu cố định để thuận tiện kiểm thử database.

## Cài và khởi động Flask trực tiếp bằng Python

Cần Python 3.11 trở lên. Chạy từ thư mục gốc repository trong PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
# Điền DATABASE_URL và các giá trị cục bộ trong .env.
.\.venv\Scripts\python.exe -m flask --app wsgi:app run
```

CLI mặc định nghe tại `127.0.0.1:8000` khi dùng `.env` mẫu. Factory nạp `.env` từ thư mục làm việc, vì vậy chạy các lệnh trong `backend/`. Khởi tạo app chưa truy vấn PostgreSQL; thao tác dữ liệu và migration cần PostgreSQL đã được cấu hình.

Trên Linux/macOS, thay `.\.venv\Scripts\python.exe` bằng `.venv/bin/python` và dùng `cp .env.example .env` để sao chép cấu hình.

`requirements.txt` cài ứng dụng cùng phụ thuộc chạy; `requirements-dev.txt` cài thêm công cụ kiểm thử. Cả hai đọc danh sách phụ thuộc từ `pyproject.toml`, tránh duy trì nhiều danh sách riêng. Chạy các lệnh `pip` từ thư mục `backend/`. Khi thêm thư viện, sửa `pyproject.toml` rồi cài lại requirements hoặc build lại image.

Để chạy bằng cùng máy chủ WSGI như Docker, từ thư mục `backend/` dùng `.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 wsgi:app` trên Windows hoặc `.venv/bin/waitress-serve --listen=127.0.0.1:8000 wsgi:app` trên Linux/macOS.

## Xem và thử API bằng Swagger UI

Sau khi khởi động Flask, mở [Swagger UI](http://127.0.0.1:8000/docs/). Trang tài liệu đọc trực tiếp [đặc tả OpenAPI](http://127.0.0.1:8000/openapi/openapi.yaml) và các tệp YAML được tham chiếu; không cần gộp đặc tả hoặc cài Node.js để xem tài liệu. Các tệp giao diện được phục vụ cùng Flask, không tải từ CDN.

Nếu đã cài backend trước khi thêm Swagger UI, chạy lại `python -m pip install -r requirements-dev.txt` trong môi trường ảo, từ thư mục `backend/`, để cài các phụ thuộc mới.

Nút **Try it out** gửi yêu cầu tới `/api/v1` trên cùng máy chủ đang phục vụ đặc tả, kể cả khi thay đổi cổng chạy Flask. Dùng `POST /client-sessions` để lấy `session_token`, rồi bấm **Authorize** và nhập token để gửi header `X-Session-Token`. Token chỉ được giữ trong bộ nhớ của trang, không lưu qua lần tải lại. Token thật dùng được cho tạo/liệt kê phiên và đọc lịch sử Chat GENERAL. Chat trả `401` nếu token thiếu/sai/hết hạn/thu hồi; COURSE_CONTEXT cần thêm verifier `PORTAL_ACCESS` (thiếu trả `503`). Các API chưa triển khai vẫn trả `404` hoặc `405`.

Mặc định, Flask tìm bộ đặc tả trong `backend/openapi/openapi_modular/openapi_modular/` dựa trên vị trí mã nguồn. Khi triển khai bằng gói wheel, cần sao chép toàn bộ thư mục này vào máy chủ và đặt biến `OPENAPI_SPEC_DIR` thành đường dẫn tuyệt đối tới thư mục chứa `openapi.yaml`; giữ nguyên các thư mục `paths`, `schemas` và `common` bên trong.

Kiểm tra phần tích hợp bằng lệnh sau từ thư mục `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Hướng dẫn migration tại [`migrations/README.md`](migrations/README.md). Chỉ thêm thông tin xác thực riêng của ứng dụng/AI provider vào `.env`; không thêm thông tin đăng nhập Portal.

Khi chạy Python trực tiếp, dùng cùng các lệnh `python -m flask --app wsgi:app db upgrade`, `db current` và `db-seed-demo` từ `backend/` với môi trường ảo đã kích hoạt. PostgreSQL cần có pgvector trước khi dùng cột embedding. Chiều embedding chưa chốt nên hiện dùng `vector` không cố định D và chưa có ANN index; truy xuất phải lọc đúng model/chiều.

UUID mặc định được SQLAlchemy sinh khi insert; SQL trực tiếp phải cung cấp ID. ORM cập nhật `updated_at` qua `onupdate`, còn SQL trực tiếp phải tự cập nhật trường này.

## Dùng Gemini với một API key

Vào [Google AI Studio](https://aistudio.google.com/apikey), đăng nhập tài khoản Google,
chọn **Create API key** và sao chép key vào file `.env` trên máy. Khi chạy Python,
sửa `backend/.env`; khi chạy Docker Compose, sửa `.env` ở thư mục gốc. Nếu file
đã tồn tại, sửa các dòng tương ứng, không chép đè toàn bộ cấu hình database.

```dotenv
GEMINI_API_KEY=<API key của bạn>
LLM_PROVIDER=gemini
LLM_API_KEY=
LLM_MODEL=gemini-3.5-flash-lite
EMBEDDING_PROVIDER=gemini
EMBEDDING_API_KEY=
EMBEDDING_MODEL=gemini-embedding-001
EMBEDDING_DIMENSIONS=1536
AI_REQUEST_TIMEOUT_SECONDS=60
AI_MAX_RETRIES=2
```

Một `GEMINI_API_KEY` dùng cho chat, tóm tắt và embedding. Để trống `LLM_API_KEY`
và `EMBEDDING_API_KEY` khi dùng key chung; nếu có giá trị, hai biến này được ưu
tiên cho client tương ứng. Key chung chỉ được dùng khi provider là `gemini`.
Giữ key trong backend, không điền vào Extension hoặc commit lên Git.

`gemini-3.5-flash-lite` và `gemini-embedding-001` có Free Tier theo
[bảng giá Google](https://ai.google.dev/gemini-api/docs/pricing/), có giới hạn
theo model/project. Có thể đổi `LLM_MODEL` sang model Gemini hỗ trợ Structured
Outputs mà tài khoản được phép dùng. Khi đổi provider/model/số chiều embedding,
cần đồng bộ lại tài liệu để tạo vector cùng cấu hình mới.

Từ `backend/`, kiểm tra cấu hình trước; lệnh đầu không gọi API. Lệnh thứ hai
gửi hai câu hỏi và một văn bản SOA mẫu công khai để kiểm tra key, model và
embedding, không đọc database hay tài liệu Portal:

```powershell
.\.venv\Scripts\python.exe scripts/check_ai.py --check-only
.\.venv\Scripts\python.exe scripts/check_ai.py --general --embedding --grounded
```

Với Docker, chạy từ thư mục gốc sau khi sửa `.env`:

```sh
docker compose up --build -d backend
docker compose exec backend python scripts/check_ai.py --check-only
docker compose exec backend python scripts/check_ai.py --general --embedding --grounded
```

Nếu chạy Python trực tiếp, khởi động lại backend sau khi thay `.env`. Kiểm tra
cấu hình thành công chỉ xác nhận các trường đã đủ; cần chạy lệnh có cờ gọi API
để xác minh key và quyền sử dụng model. Script không in API key.

### Chế độ demo cục bộ với Portal UET (`LOCAL_DEMO_ENABLED`)

Khi chạy demo trên máy cá nhân (`127.0.0.1`), thêm 3 biến sau vào `.env` (ở thư mục gốc nếu dùng Docker, hoặc `backend/.env` nếu chạy Python trực tiếp):

```dotenv
LOCAL_DEMO_ENABLED=true
LOCAL_DEMO_OWNER_ID=*
LOCAL_DEMO_COURSE_IDS=*
```

- `LOCAL_DEMO_OWNER_ID=*` chấp nhận mọi phiên ứng dụng (`client_session_id` dạng UUID) tạo mới trên máy local mà không cần sửa `.env` lại; có thể đặt 1 UUID cố định nếu muốn khóa một phiên duy nhất.
- `LOCAL_DEMO_COURSE_IDS=*` chấp nhận mọi mã môn số trên Portal (hoặc liệt kê cụ thể như `7040,6870`).
- Mặc định `LOCAL_DEMO_ENABLED=false`; chỉ dùng cho trình diễn cục bộ, không bật ở môi trường dùng chung.

Mẫu factory/extension dựa trên [Flask Application Factories](https://flask.palletsprojects.com/en/stable/patterns/appfactories/) và [Flask-Migrate](https://flask-migrate.readthedocs.io/en/latest/).
