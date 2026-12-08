# External Integration Layer

Chat, Documents, Quiz Review, Comments và Recommendations hỗ trợ 3 provider: **`gemini` (mặc định khuyến nghị)**, `openai`, và `ollama`.

- **Google Gemini (`gemini.py`)**: Dùng native Gemini REST (`generateContent` với Structured Outputs JSON Schema và `batchEmbedContents`). Chỉ cần một `GEMINI_API_KEY` cho cả LLM (`gemini-3.5-flash-lite`) và Embedding (`gemini-embedding-001`, 1536 chiều); xem hướng dẫn tại [backend/README.md](../../../README.md#dùng-gemini-với-một-api-key). `llm.py` tự chuẩn hóa khoảng trắng khi đối chiếu trích dẫn PDF về đúng chuỗi nguyên văn trong chunk nguồn và hỗ trợ thử lại tối đa 1 lần kèm `validation_feedback` nếu model trả sai schema/trích dẫn.
- **OpenAI (`llm.py`, `embeddings.py`)**: Dùng Responses API + Structured Outputs và `/v1/embeddings` (`text-embedding-3-small`/`large`).
- **Ollama local (`ollama.py`)**: Dùng native `/api/chat` (`think=false`, JSON Schema) và `/api/embed`; xem [cấu hình Qwen3 và EmbeddingGemma](../../../scripts/OLLAMA.md).
- **Portal access (`portal.py`, `local_demo.py`)**: `portal.py` giữ ranh giới xác minh quyền nguồn chính thức; `local_demo.py` cung cấp allowlist thủ công cho trình diễn cục bộ trên `127.0.0.1` (chỉ bật khi `LOCAL_DEMO_ENABLED=true`, hỗ trợ `LOCAL_DEMO_OWNER_ID=*` hoặc UUID cố định và `LOCAL_DEMO_COURSE_IDS=*` hoặc danh sách mã môn số).

Khi đổi embedding provider/model/số chiều, cần đồng bộ lại tài liệu. `llm.py` và `embeddings.py` đóng gói API provider, timeout, retry, rate limit và lỗi; API key chỉ đặt ở backend, việc đọc DOM thuộc Content Script.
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

**Client embedding chưa làm API Documents chạy trọn luồng.** `DocumentAI` cần cả
embedding và `summarize_excerpts()` của `LLMClient`. Chưa đăng ký
`EmbeddingClient` trực tiếp làm `DOCUMENT_AI` trong factory.
Khi viết adapter AI tổng hợp, adapter sẽ gọi hai client và chuyển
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

## LLM client

`LLMClient` trong `llm.py` dùng OpenAI Responses API với Structured Outputs
(JSON Schema). Model cấu hình phải hỗ trợ cả hai tính năng này; client không
duy trì danh sách model cố định. Dùng các biến đã có trong `get_config()`:

```dotenv
LLM_PROVIDER=openai
LLM_API_KEY=<key riêng của bạn>
LLM_MODEL=<tên model hỗ trợ Responses API và Structured Outputs>
AI_REQUEST_TIMEOUT_SECONDS=30
AI_MAX_RETRIES=2
```

Điền trong `backend/.env` khi chạy Python hoặc `.env` ở gốc khi chạy Docker.
Không dùng nguyên các giá trị trong dấu `<...>`. Không cần thêm dependency.
`LLMClient(get_config())` hoặc `LLMClient(app.config)` khởi tạo client; không
tự nạp `.env`. Compose đã truyền các biến này vào backend.

### Hàm và dữ liệu bàn giao

- `answer_question(question, excerpts, *, history=None, mode="COURSE_CONTEXT")`
  trả `content`, `answer_status` (`ANSWERED`/`INSUFFICIENT_CONTEXT`),
  `has_external_knowledge`, `external_knowledge_note` và `citations`.
- `summarize_excerpts(excerpts, detail_level, topic=None)` nhận `SHORT` hoặc
  `DETAILED`, trả `summary` và `citations`, đúng giao diện phần LLM của
  `DocumentAI` hiện có.
- `close()` đóng kết nối HTTP khi ứng dụng ngừng dùng client; không đóng sau
  từng request nếu tái sử dụng client.

Mỗi excerpt là `{"chunk_id": "ID chunk", "text": "nội dung thật",
"location_label": "Slide 1"}`; `location_label` có thể bỏ qua hoặc là `None`.
Chỉ gửi các đoạn đã được service kiểm tra quyền. Tối đa 100 đoạn, tổng text
24.000 ký tự; vượt giới hạn bị từ chối, không tự cắt nội dung. Câu hỏi/chủ đề
tối đa 4.000 ký tự. `history` là danh sách `{"role": "user" hoặc "assistant",
"content": "..."}`, tối đa 20 tin, tổng 24.000 ký tự, mỗi tin tối đa 12.000 ký
tự; không nhận role system/developer. Service chỉ gửi lịch sử còn được phép dùng.

`COURSE_CONTEXT` chỉ dùng nguồn đã cấp. Không có excerpt thì trả
`INSUFFICIENT_CONTEXT` ngay, không gọi provider. Có nguồn nhưng không trả lời
được thì model phải báo thiếu căn cứ. `GENERAL` yêu cầu `excerpts=[]`, trả cờ
kiến thức ngoài nguồn và ghi chú không dựa trên tài liệu Portal; không có citation.

Citation trả về có dạng `{"chunk_id": "ID chunk", "quote": "trích nguyên văn"}`.
Client kiểm tra ID thuộc đầu vào, quote khớp nguyên văn và dài tối đa 300 ký tự.
Tóm tắt/câu trả lời dựa trên nguồn cần 1–10 citation. Service bổ sung metadata
tin cậy (document ID, tiêu đề, vị trí), không lấy chúng từ model. Kiểm tra này
xác nhận trích dẫn tồn tại; chất lượng lập luận vẫn cần được đánh giá bằng dữ
liệu và câu hỏi thực tế.

Ví dụ gọi độc lập trong Python từ `backend/` (sẽ gọi API thật khi có key):

```python
from dotenv import load_dotenv
from student_assistant.config import get_config
from student_assistant.integrations.llm import LLMClient

load_dotenv(".env")
client = LLMClient(get_config())
excerpts = [{
    "chunk_id": "chunk-demo-1",
    "text": "SOA tổ chức hệ thống theo các dịch vụ.",
    "location_label": "Slide 1",
}]
try:
    answer = client.answer_question("SOA tổ chức hệ thống như thế nào?", excerpts)
    summary = client.summarize_excerpts(excerpts, "SHORT")
finally:
    client.close()
```

SDK dùng timeout/retry như EmbeddingClient. Mỗi request giới hạn 4.096 output
token (gồm cả reasoning token nếu model dùng), không tự retry khi output sai
schema, bị từ chối hoặc chưa hoàn tất. Gửi `store=False`, không dùng conversation
ID của provider; lịch sử do backend quản lý. Không tự cắt input khi vượt context
window của model. Kết quả bị cắt/chưa hoàn tất bị từ chối thay vì trả phần dở dang.

| Trường hợp | Status | Code |
| --- | --- | --- |
| Thiếu key/model, sai provider hoặc cấu hình timeout/retry | 503 | `LLM_CONFIG_INVALID` |
| Input sai/vượt giới hạn hoặc HTTP 400/413/422 từ provider | 422 | `LLM_INPUT_INVALID` |
| Hết thời gian sau các lần thử | 504 | `LLM_TIMEOUT` |
| Mất kết nối, lỗi key, rate limit hoặc provider lỗi | 503 | `LLM_UNAVAILABLE` |
| JSON/schema/citation sai hoặc phản hồi lỗi | 503 | `LLM_RESPONSE_INVALID` |
| Phản hồi chưa hoàn tất | 503 | `LLM_RESPONSE_INCOMPLETE` |
| Model từ chối yêu cầu | 422 | `LLM_REFUSED` |

`LLMError` có `status`, `code`, thông báo tiếng Việt; không chứa key, văn bản
đầu vào hoặc body lỗi provider. Adapter cần bắt lỗi này và đổi sang lỗi nghiệp
vụ tương ứng. Không trả exception SDK trực tiếp qua API.

Chat đã tích hợp `LLMClient` cho API gửi câu hỏi GENERAL và lưu USER/ASSISTANT.
Client mặc định được tạo khi gửi câu hỏi và đóng sau request; thiếu cấu hình
không ảnh hưởng các API tạo/liệt kê phiên hoặc đọc lịch sử. Xem
[hướng dẫn Chat](../modules/chat/README.md). Chat đã nối embedding và truy xuất RAG cho COURSE_CONTEXT.
Factory đã ghép `DOCUMENT_AUTH` với Auth thật và `DOCUMENT_AI` với cùng client AI,
cho phép sync tài liệu rồi hỏi bằng Chat. Xem [ghép Documents/Auth/AI](../modules/documents/README.md).
Endpoint tóm tắt còn cần adapter `DOCUMENT_CHAT` để lưu SUMMARY; Portal thật vẫn
cần đối tượng xác minh `PORTAL_ACCESS`.

Chạy test không gọi API thật từ `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/test_llm.py -q
```

Tham chiếu: [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses)
và [SDK Python](https://github.com/openai/openai-python).
