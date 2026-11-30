# Chạy AI local qua Ollama

Chat và Documents chọn provider theo cấu hình chung. Provider OpenAI vẫn được
giữ; Ollama dùng native `/api/chat` và `/api/embed`, không cần API key.
Qwen3 được gọi với `think=false`, JSON Schema, temperature 0 và tối đa 1024 token
đầu ra. Backend vẫn kiểm tra nội dung, trạng thái, citation ID và quote nguyên văn.
Không chấp nhận câu trả lời bị cắt. Embedding đặt `truncate=false` và kiểm tra
đúng số chiều, số lượng vector và giá trị hữu hạn.

Chạy Flask trực tiếp trên Windows và Ollama trên cùng máy. Cấu hình backend/.env:

```dotenv
LLM_PROVIDER=ollama
LLM_MODEL=qwen3:4b
EMBEDDING_PROVIDER=ollama
EMBEDDING_MODEL=embeddinggemma
EMBEDDING_DIMENSIONS=768
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_CONTEXT_LENGTH=8192
AI_REQUEST_TIMEOUT_SECONDS=180
```

Các API key OpenAI không được gửi cho Ollama. Địa chỉ Ollama chỉ đọc từ cấu hình
backend, không lấy từ request người dùng. Không mở cổng Ollama ra Internet.

Từ gốc repo:

```powershell
ollama list
.\backend\.venv\Scripts\python.exe .\backend\scripts\check_ai.py --check-only
.\backend\.venv\Scripts\python.exe .\backend\scripts\check_ai.py --general --embedding --grounded
```

`--grounded` kiểm tra LLM với nguồn mẫu, không chứng minh truy vấn database RAG.
Sau đó áp migration PostgreSQL, cấu hình PORTAL_ACCESS, sync lại tài liệu với
embeddinggemma và gọi API Chat như hướng dẫn Documents. Vector OpenAI cũ không
được dùng lẫn với model mới.

Với CPU, ngữ cảnh lớn có thể chậm; adapter dùng ngân sách byte bảo thủ để từ chối
ngữ cảnh quá dài bằng 422 OLLAMA_CONTEXT_TOO_LARGE thay vì tự cắt. Hãy giảm nguồn/
lịch sử hoặc tăng context cùng RAM phù hợp. Nhận câu hỏi ngắn và ít tài liệu để
thử ban đầu. Nếu chạy backend trong Docker, localhost là container: dùng
host.docker.internal và cấu hình mạng Ollama phù hợp; ưu tiên chạy Flask trên
Windows trong bước demo đầu tiên.

Tài liệu: [Chat](https://docs.ollama.com/api/chat),
[Embedding](https://docs.ollama.com/api/embed),
[Structured outputs](https://docs.ollama.com/capabilities/structured-outputs).
