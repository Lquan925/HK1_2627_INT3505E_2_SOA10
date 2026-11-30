# Ghép Documents, Auth và Chat RAG

Factory tự đăng ký `DOCUMENT_AUTH=DocumentAuthAdapter()` và
`DOCUMENT_AI=DocumentAIAdapter()`. Không cần tự tạo adapter để nhập tài liệu,
liệt kê hoặc tìm kiếm bằng token do Auth cấp. Các giá trị được truyền rõ vào
`create_app({...})` vẫn được giữ nguyên; đặt adapter bằng `None` sẽ vô hiệu hóa
dependency đó và API cần nó trả `503`.

## Cấu hình dùng chung

Khi chạy Python trực tiếp, sửa `backend/.env`. Docker Compose dùng `.env` ở gốc
repo. Không ghi đè file cấu hình đã có và không commit API key.

```dotenv
EMBEDDING_PROVIDER=openai
EMBEDDING_API_KEY=<key cục bộ>
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIMENSIONS=1536
LLM_PROVIDER=openai
LLM_API_KEY=<key cục bộ>
LLM_MODEL=<model hỗ trợ Responses API và Structured Outputs>
```

Nhập tài liệu và Chat đều dùng `EmbeddingClient` với cùng `app.config`. Documents
không có cấu hình model riêng; các vector được ghi cùng model và số chiều.
Đổi cấu hình embedding cần đồng bộ lại tài liệu trước khi hỏi bằng Chat.

Adapter AI được khởi tạo khi tạo app nhưng chỉ mở client khi gọi chức năng AI;
client đóng sau mỗi thao tác, kể cả khi provider báo lỗi. Thiếu key không làm
hỏng API cấp token/consent hoặc khởi động app. Lỗi provider được đổi thành
`DocumentError` với mã HTTP và thông báo an toàn; lỗi xử lý tài liệu rollback
các thay đổi chưa commit.

## Quyền Portal

Chat và Documents cùng lấy đối tượng `app.config["PORTAL_ACCESS"]`. Đối tượng
này thực hiện giao diện trong `integrations/portal.py`:

```python
can_access_course(owner_id, course_id) -> bool
can_access_source(owner_id, course_id, external_doc_id) -> bool
```

Documents kiểm tra cả quyền môn và quyền nguồn. Consent `KNOWLEDGE_QA` chỉ cho
phép ứng dụng xử lý dữ liệu, không chứng minh quyền truy cập Portal. Một bản ghi
`DocumentAccess=ALLOWED` cũng không thay thế xác minh nguồn hiện hành.

Chưa có implementation Portal thật trong repo: cần cơ chế xác minh danh tính/
quyền do Portal hỗ trợ và ánh xạ với owner ứng dụng trước khi cung cấp đối tượng
này qua `create_app({"PORTAL_ACCESS": verifier})`. Không có biến `.env` nào tự
tạo được verifier. Thiếu verifier thì sync/Chat theo môn trả `503`, quyền bị
từ chối trả `403`. Backend không tự cấp quyền dựa trên request của client.

Test chỉ dùng bộ quyền Portal mẫu với danh sách owner/môn/nguồn được phép;
bộ mẫu không được đăng ký trong runtime mặc định.

## Thử luồng nhập tài liệu rồi hỏi đáp

Cần PostgreSQL/pgvector đã chạy migration, cấu hình AI hợp lệ và verifier đã
cho phép owner ứng dụng sử dụng môn/nguồn cụ thể. Dùng cùng token cho tất cả
bước; owner của tài liệu là phiên ứng dụng đã nhập tài liệu đó.

1. Gọi `POST /api/v1/client-sessions`, giữ `session_token` và
   `client_session_id`. Gửi header `X-Session-Token` ở các request sau.
2. Cấp consent bằng `PUT /api/v1/consents`:

```json
{
  "data_category": "COURSE_DOCUMENTS",
  "purpose": "KNOWLEDGE_QA",
  "is_granted": true,
  "scope": {"type": "SELECTED_COURSES", "course_ids": ["SOA"]}
}
```

3. Nhập nội dung đã được phép dùng bằng `POST /api/v1/documents/sync`:

```json
{
  "course_id": "SOA",
  "external_doc_id": "soa-lecture-01",
  "title": "Bài giảng SOA",
  "purpose": "KNOWLEDGE_QA",
  "source_revision": "v1",
  "sections": [
    {"text": "SOA tổ chức hệ thống thành các dịch vụ.", "location_label": "Slide 1"}
  ]
}
```

Thay mã môn/nguồn/nội dung bằng dữ liệu verifier đã xác minh. Response phải có
`index_status=INDEXED`; lưu `id` tài liệu. Sync lại cùng nội dung/revision/model
giữ document ID và không tạo lại embedding; nội dung đổi sẽ tạo index generation
mới, giữ các chunk cũ để citation lịch sử vẫn tham chiếu được.

4. Tạo phiên bằng `POST /api/v1/chat/sessions`:

```json
{"mode": "COURSE_CONTEXT", "course_id": "SOA"}
```

5. Gửi tới `POST /api/v1/chat/sessions/{session_id}/messages`:

```json
{
  "content": "Theo bài giảng, SOA tổ chức hệ thống thế nào?",
  "document_ids": ["<id tài liệu từ bước sync>"]
}
```

6. Kiểm tra `answer_status`, `citations` và GET lại lịch sử. Thu hồi consent hoặc
quyền nguồn phải chặn nội dung lịch sử và câu hỏi tiếp theo. Xem thêm
[hướng dẫn Chat](../chat/README.md).

Nhập và hỏi đáp chỉ cần hai adapter đã đăng ký. Endpoint tóm tắt Documents còn
cần `DOCUMENT_CHAT` để lưu SUMMARY và nguồn vào lịch sử; adapter này chưa được
triển khai trong lần ghép sync → RAG này. `DOCUMENT_AI` đã hỗ trợ phần gọi LLM
tóm tắt nhưng không tự thay thế dependency lưu SUMMARY.

## Kiểm thử

Từ thư mục `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/test_document_ai_adapter.py tests/integration/test_documents_auth_ai.py -q -p no:cacheprovider
```

Test dùng token/consent/API và ghi dữ liệu SQL thật, giả lập provider AI và
quyền Portal. SQLite thêm hàm SQL tương đương và phép tính vector cho test;
khi cấu hình `TEST_DATABASE_URL` hoặc `TEST_DB_*`, bộ tích hợp chạy thêm trên
PostgreSQL với migration và pgvector trong schema tạm riêng.
