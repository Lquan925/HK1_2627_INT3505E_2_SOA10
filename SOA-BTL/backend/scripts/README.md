# Kiểm tra cấu hình và AI thật

Hỗ trợ `openai` và `ollama`. Ollama không cần API key; xem
[hướng dẫn local](OLLAMA.md). Các kiểm tra mặc định không gọi provider.

`check_ai.py` dùng chính `EmbeddingClient` và `LLMClient` của backend. Script đọc
`backend/.env` bằng đường dẫn tuyệt đối, nên có thể chạy từ thư mục bất kỳ.
Biến môi trường đã đặt sẵn được ưu tiên. Script không đọc/ghi database và không
gọi Portal; không thay thế kiểm thử API Chat hay truy vấn RAG qua PostgreSQL.

Điền key và model trong `backend/.env` trên máy của bạn; không gửi key vào chat,
không commit `.env`. Script chỉ hỗ trợ các biến `LLM_*`, `EMBEDDING_*` hiện có;
không tự lấy key từ biến `OPENAI_API_KEY` khác.

Từ thư mục gốc repo, kiểm tra cấu hình trước (không gọi API):

```powershell
.\backend\.venv\Scripts\python.exe .\backend\scripts\check_ai.py --check-only
```

Không có cờ cũng chỉ kiểm tra cấu hình. Kết quả `ok=true` ở bước này chỉ xác
nhận các trường hợp lệ, chưa chứng minh key có quyền sử dụng hoặc kết nối được.

Các cờ sau gọi API thật và có thể sử dụng hạn mức của tài khoản:

```powershell
.\backend\.venv\Scripts\python.exe .\backend\scripts\check_ai.py --general
.\backend\.venv\Scripts\python.exe .\backend\scripts\check_ai.py --embedding
.\backend\.venv\Scripts\python.exe .\backend\scripts\check_ai.py --grounded
```

Có thể ghép ba cờ trong một lần chạy. `--grounded` chỉ kiểm tra LLM trả lời có
nguồn từ một excerpt SOA công khai được ghi trong script; không lập chỉ mục,
không tìm chunk từ database và không xác minh quyền Portal.

Script không in key, token, vector đầy đủ hoặc body lỗi provider. Mã thoát `0`
là kiểm tra đã thành công; `2` là thiếu/sai cấu hình; `1` là lỗi gọi AI hoặc lỗi
khi chạy kiểm tra. Sau kiểm tra provider, dùng hướng dẫn trong
`src/student_assistant/modules/documents/README.md` để thử sync → Chat RAG khi
đã có PostgreSQL/pgvector và `PORTAL_ACCESS` thực tế.
