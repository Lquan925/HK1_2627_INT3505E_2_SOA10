# External Integration Layer

llm.py và embeddings.py đóng gói API provider, timeout, retry, rate limit và lỗi. API key chỉ ở backend. portal.py chỉ dành cho API chính thức được phép; việc đọc DOM thuộc Content Script.

`embeddings.py` đã triển khai client OpenAI. `llm.py` và `portal.py` còn là file khung.
Xem [bảng chia việc](../../../../docs/modules.md) và [kiến trúc](../../../../docs/architecture.md).

## Embedding client

Embedding biến văn bản thành một vector số để tìm nội dung gần nghĩa. Client này
không chia chunk, không lưu database và không kiểm tra quyền Portal; những việc
đó nằm trong Documents/Auth. Chỉ gọi client sau khi service đã kiểm tra quyền.

Hai nơi dùng chung client:

```text
Nhập tài liệu: chunk của Hưng → embed_texts() → vector → lưu PostgreSQL/pgvector
Tìm kiếm: câu hỏi → embed_texts() → vector → so sánh với vector của chunk
```

### Cấu hình

Cài lại dependency từ thư mục `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Điền các biến sau trong `backend/.env` nếu chạy Python trực tiếp, hoặc `.env`
ở thư mục gốc nếu chạy Docker Compose. Không chép đè file `.env` đã có.

```dotenv
EMBEDDING_PROVIDER=openai
EMBEDDING_API_KEY=<key riêng của bạn>
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIMENSIONS=1536
AI_REQUEST_TIMEOUT_SECONDS=30
AI_MAX_RETRIES=2
```

Hiện hỗ trợ `text-embedding-3-small` (tối đa 1536 chiều) và
`text-embedding-3-large` (tối đa 3072 chiều); có thể cấu hình số chiều nhỏ hơn.
Tên model và số chiều được lưu cùng vector, nên cả nhập tài liệu lẫn tìm kiếm
phải dùng cùng cấu hình. Khi đổi một trong hai, cần đồng bộ lại tài liệu.

Compose đã truyền biến số chiều vào container; sau khi sửa cấu hình/dependency,
chạy `docker compose up --build -d backend` từ thư mục gốc.

### Hai hàm chính

- `embedding_profile()` trả về `(model, dimensions)`, không gọi mạng.
- `embed_texts(texts, model, dimensions)` nhận danh sách văn bản không rỗng và
  trả về một vector cho mỗi văn bản, giữ nguyên thứ tự. Không cắt hoặc sửa nội
  dung văn bản đầu vào. Model/số chiều truyền vào phải khớp cấu hình client.

Hàm chia yêu cầu thành từng nhóm tối đa 32 văn bản. SDK gửi tới endpoint OpenAI
`/v1/embeddings` với `encoding_format="float"`. Khi nhận kết quả, client dùng
trường `index` để xếp đúng thứ tự, rồi kiểm tra số lượng vector, số chiều,
giá trị hữu hạn, giới hạn số và vector khác không trước khi trả về. Không trả
kết quả dở dang nếu một nhóm bị lỗi.

SDK xử lý retry cho lỗi kết nối, timeout và một số lỗi HTTP tạm thời theo
`AI_MAX_RETRIES` (0–10). Giá trị 2 nghĩa là tối đa 3 lần thử mỗi nhóm.
Timeout áp dụng cho từng lần gọi HTTP, không phải toàn bộ tác vụ đồng bộ.
Input vượt giới hạn token của provider bị từ chối, không âm thầm cắt tài liệu.

### Thử client riêng

Ví dụ chạy trong Python từ thư mục `backend/`. Đoạn này gọi API thật nếu chạy
với key hợp lệ; unit test bên dưới chỉ dùng HTTP giả lập.

```python
from dotenv import load_dotenv
from student_assistant.config import get_config
from student_assistant.integrations.embeddings import EmbeddingClient

load_dotenv(".env")
client = EmbeddingClient(get_config())
try:
    model, dimensions = client.embedding_profile()
    vectors = client.embed_texts(
        ["SOA tổ chức hệ thống theo các dịch vụ.", "Kiến trúc hướng dịch vụ là gì?"],
        model,
        dimensions,
    )
    print(len(vectors))     # 2 vector
    print(len(vectors[0]))  # 1536 chiều với cấu hình trên
finally:
    client.close()
```

### Lỗi và phạm vi tích hợp

Client trả `EmbeddingError` có `status`, `code` và thông báo an toàn:

| Trường hợp | Status | Code |
| --- | --- | --- |
| Thiếu key, provider/model/số chiều/cấu hình sai | 503 | `EMBEDDING_CONFIG_INVALID` |
| Model/số chiều yêu cầu khác cấu hình | 422 | `EMBEDDING_PROFILE_MISMATCH` |
| Input rỗng hoặc provider từ chối input | 422 | `EMBEDDING_INPUT_INVALID` |
| Hết thời gian sau các lần thử | 504 | `EMBEDDING_TIMEOUT` |
| Mất kết nối, key bị từ chối, rate limit hoặc provider lỗi | 503 | `EMBEDDING_UNAVAILABLE` |
| Provider trả vector sai cấu trúc/giá trị | 503 | `EMBEDDING_RESPONSE_INVALID` |

Không đưa key, văn bản đầu vào hoặc response lỗi gốc vào thông báo lỗi của
client. Lỗi không hợp lệ được phát hiện cục bộ không tạo request.

**Bước này chỉ hoàn thiện client embedding, chưa làm API Documents chạy trọn
luồng.** `DocumentAI` còn yêu cầu `summarize_excerpts()`, thuộc phần LLM ở bước 2.
Vì vậy chưa đăng ký `EmbeddingClient` trực tiếp làm `DOCUMENT_AI` trong factory.
Khi viết adapter AI tổng hợp ở bước 2, adapter sẽ gọi client này và chuyển
`EmbeddingError` sang `DocumentError` tại ranh giới Documents (hoặc lỗi miền của
Chat). `DOCUMENT_AUTH` vẫn cần phần xác thực của Kiên.

### Kiểm thử không gọi API thật

Từ thư mục `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/test_embeddings.py -q
.\.venv\Scripts\python.exe -m pytest -q
```

Test dùng `httpx.MockTransport` và key giả, không cần database hoặc API key thật.
Các test migration PostgreSQL trong bộ đầy đủ sẽ bỏ qua nếu chưa cấu hình DB test.

Tham chiếu: [OpenAI Embeddings API](https://developers.openai.com/api/reference/python/resources/embeddings/methods/create)
và [SDK Python: retry/timeout](https://github.com/openai/openai-python#retries).
