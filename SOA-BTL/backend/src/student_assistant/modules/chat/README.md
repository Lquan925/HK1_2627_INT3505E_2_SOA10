# Chat: phiên hội thoại và lịch sử

Đã triển khai ba API, dùng các bảng PostgreSQL hiện có; không cần migration mới:

| Method | URL | Kết quả |
| --- | --- | --- |
| POST | `/api/v1/chat/sessions` | Tạo và commit phiên; trả `201` |
| GET | `/api/v1/chat/sessions` | Danh sách phiên của owner; trả `200` |
| GET | `/api/v1/chat/sessions/{session_id}/messages` | Lịch sử từ database; trả `200` |

API gửi câu hỏi `POST .../messages` chưa triển khai và chưa gọi LLM. Phiên mới
có lịch sử `[]`. `repository.add_message()` là hàm ghi nội bộ để service gửi tin
nhắn/tóm tắt ở bước tiếp theo sử dụng; không có API cho client tự ghi câu trả lời AI.

## Xác thực: đã ghép với Kiên

Gửi token ứng dụng bằng `X-Session-Token`. Không gửi owner ID trong request.
Factory tự đăng ký `ChatAuthAdapter` trong `CHAT_AUTH`. Adapter dùng
`shared.auth.find_active_session()` của Kiên để tra token qua hash SHA-256 và
kiểm tra hết hạn/thu hồi trong DB. Consent được kiểm tra bằng SQL EXISTS dùng
chung với `shared.auth.has_consent()`, đúng owner/category/purpose/phạm vi môn.
Không cần cấu hình adapter thủ công cho GENERAL.

Có thể thay adapter rõ ràng trong test hoặc khi tích hợp khác:

```python
app = create_app({"CHAT_AUTH": auth_adapter})
# Hoặc gán app.config["CHAT_AUTH"] trước khi phục vụ request.
```

Adapter thực hiện giao diện `ChatAuth` trong `dependencies.py`:

- `authenticate(token) -> UUID | None`: kiểm tra token và trả UUID của
  `ClientSession`; không coi token hoặc ID gửi từ client là bằng chứng sở hữu.
- `can_access_course(owner_id, course_id) -> bool`: kiểm tra quyền môn Portal.
  Dùng khi chọn môn hoặc đọc lịch sử của phiên COURSE_CONTEXT; khác với consent.
- `consent_clause(owner_id, course_id, purpose)`: biểu thức boolean SQLAlchemy
  kiểm tra consent `COURSE_DOCUMENTS` hiện hành đúng owner/môn/mục đích;
  cùng ý nghĩa với giao diện `DocumentAuth` của Hưng.
- `can_access_source(owner_id, course_id, external_doc_id) -> bool`: kiểm tra
  quyền nguồn Portal hiện tại, cùng giao diện `DocumentAuth`.

Chat kiểm tra thêm bản ghi `ClientSession` trong DB: tồn tại, chưa hết hạn và
chưa thu hồi. Thiếu/sai token trả `401 INVALID_SESSION`. Token do
`POST /api/v1/client-sessions` cấp dùng ngay cho Chat; gọi
`DELETE /api/v1/client-sessions/current` thu hồi thì Chat chặn ở request tiếp theo.
Nếu chủ động xóa/đặt `CHAT_AUTH=None` thì trả `503 CHAT_DEPENDENCY_UNAVAILABLE`.
Không có cơ chế bỏ qua auth hoặc token demo trong runtime.

### Quyền Portal vẫn là dependency riêng

Auth của Kiên cung cấp token và consent, chưa có xác minh quyền Portal. Adapter
mặc định chuyển hai hàm `can_access_course`/`can_access_source` tới
`app.config["PORTAL_ACCESS"]`. Giao diện nằm trong `integrations/portal.py`;
cần cung cấp bộ xác minh quyền nguồn phía server khi tích hợp Portal.
`PORTAL_ACCESS` là đối tượng Python, không phải token hay biến môi trường.

- GENERAL và liệt kê phiên không cần Portal verifier.
- Chọn môn/đọc lịch sử COURSE_CONTEXT cần xác minh quyền môn.
- Đọc lịch sử đã dùng tài liệu còn cần consent đúng mục đích và xác minh quyền nguồn.
- Chưa cấu hình verifier thì trả `503 SERVICE_UNAVAILABLE` khi cần kiểm tra
  Portal; verifier trả false thì `403 CHAT_ACCESS_DENIED`.

Consent kể cả `ALL_AUTHORIZED_COURSES` và bản ghi `DocumentAccess=ALLOWED` không
thay thế xác minh quyền Portal hiện tại. Không có verifier luôn cho phép trong
runtime; test chỉ giả lập Portal, vẫn dùng Auth và consent thật.

### Thử GENERAL bằng token thật

Khởi động backend và chạy migration trước. Sau đó chạy trong PowerShell:

```powershell
$baseUrl = "http://127.0.0.1:8000/api/v1"
$identity = Invoke-RestMethod -Method Post -Uri "$baseUrl/client-sessions"
$chatHeaders = @{ "X-Session-Token" = $identity.session_token }
$chat = Invoke-RestMethod -Method Post -Uri "$baseUrl/chat/sessions" -Headers $chatHeaders -ContentType "application/json" -Body '{"mode":"GENERAL"}'
Invoke-RestMethod -Uri "$baseUrl/chat/sessions" -Headers $chatHeaders
Invoke-RestMethod -Uri "$baseUrl/chat/sessions/$($chat.id)/messages" -Headers $chatHeaders
Invoke-RestMethod -Method Delete -Uri "$baseUrl/client-sessions/current" -Headers $chatHeaders
# Gọi lại Chat với chatHeaders sẽ nhận 401 vì token đã thu hồi.
```

Phiên mới chưa có message nên lịch sử trả `[]`; chưa có API gửi câu hỏi.
Không commit token thật vào source hoặc ghi token vào log.

## Tạo và liệt kê phiên

Body GENERAL:

```json
{"mode": "GENERAL"}
```

Không dùng dữ liệu Portal nên không cần consent tài liệu. `course_id` và
`course_name` phải bỏ trống hoặc null. Với COURSE_CONTEXT:

```json
{"mode": "COURSE_CONTEXT", "course_id": "INT3306", "course_name": "SOA"}
```

`course_id` bắt buộc, `course_name` tùy chọn; tối đa 255 ký tự mỗi trường,
không nhận chuỗi trắng. Chọn môn chỉ kiểm tra quyền môn, chưa đọc tài liệu;
consent theo mục đích được kiểm tra khi đọc nội dung nguồn. Không nhận các
trường ngoài schema. Body tối đa 16 KiB. `MULTI_COURSE_SUMMARY` chỉ dành cho
luồng tóm tắt, không tạo qua API này.

GET danh sách hỗ trợ `course_id`, `mode`, `limit` (1–100, mặc định 50) và
`offset` (0–2147483647, mặc định 0). Thứ tự phiên là `created_at DESC, id ASC`;
lịch sử là `created_at ASC, id ASC`. UUID dùng để phân định khi thời gian bằng
nhau. Phân trang offset ổn định khi dữ liệu không đổi; nếu có thêm/xóa dữ liệu
giữa hai request, vị trí trang có thể thay đổi.

## Lịch sử và quyền nguồn

Lịch sử chỉ hỗ trợ `limit`/`offset`. Phiên không tồn tại và phiên của người khác
đều trả cùng `404 CHAT_SESSION_NOT_FOUND`. Không nhận query lặp hoặc sai giới hạn.

Serializer trả đủ trường theo OpenAPI, gồm USER/ASSISTANT, trạng thái câu trả
lời, cờ kiến thức ngoài, citation và thông tin SUMMARY. Tiêu đề/vị trí trích dẫn
lấy từ snapshot đã lưu, không thay bằng tiêu đề tài liệu hiện tại. ID tài liệu
được lấy qua chunk trong DB. Các timestamp trả về UTC dạng ISO 8601.

Trước khi trả nội dung, kiểm tra **toàn bộ tài liệu trong `message_documents`
của phiên**, không chỉ citation hoặc trang đang lấy: owner, môn, DocumentAccess,
consent đúng `used_purpose` và quyền nguồn hiện hành. Nếu một nguồn mất quyền,
trả `403 CHAT_ACCESS_DENIED` cho lịch sử của cả phiên; không trả lại nội dung
đã mất quyền qua các tin nhắn tiếp nối hoặc trang sau. Metadata trong danh sách
phiên vẫn có thể liệt kê để người dùng nhận biết hội thoại của mình.

Service gửi tin nhắn/tóm tắt sau này phải ghi đầy đủ `message_documents` cho
mọi tài liệu đã dùng, kể cả không được trích dẫn. Ghi message, phạm vi nguồn và
citation trong cùng transaction. Migration PostgreSQL đã có trigger kiểm tra
owner/môn/mục đích của các liên kết.

`repository.add_message()` kiểm tra owner của phiên, thêm và `flush()` message,
không tự commit. Caller chịu trách nhiệm validation nghiệp vụ, quyền hiện hành,
liên kết nguồn/citation và commit/rollback toàn bộ transaction. Hàm nhận các
trường SUMMARY để giữ `is_partial_content`/`coverage_note`. Đây là API nội bộ,
không truyền trực tiếp JSON của người dùng vào hàm này.

## Kiểm thử

Từ thư mục `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/integration/test_chat.py -v -p no:cacheprovider
```

Test SQLite dùng database tạm trên đĩa, kiểm tra lưu/đọc qua các request độc lập,
rollback, phân trang, validation, owner, hết hạn/thu hồi phiên, snapshot SUMMARY
và mất quyền nguồn. `test_chat.py` vẫn kiểm tra riêng module bằng adapter Auth giả.
`test_chat_auth.py` kiểm tra tích hợp: cấp token qua API thật → tạo/đọc Chat →
thu hồi/hết hạn; consent đúng purpose/môn/owner và thu hẹp phạm vi; chỉ quyền
Portal được giả lập. Không gọi OpenAI hoặc Portal thật.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/integration/test_chat_auth.py tests/unit/test_auth_consent_sql.py -v -p no:cacheprovider
```

Cùng bộ test có chế độ PostgreSQL, chạy migration trong schema ngẫu nhiên
`chat_test_<uuid>`, rồi xóa đúng schema đó khi kết thúc. Đặt `TEST_DATABASE_URL`
trỏ đến DB test với role có quyền tạo schema và pgvector, hoặc dùng
`TEST_DB_HOST/PORT/NAME/USER/PASSWORD`. Không có cấu hình thì các test PostgreSQL
được bỏ qua. Không tự dùng `DATABASE_URL` của ứng dụng để chạy test.

Chạy cùng cấu hình Docker test database đã có từ gốc repo:

```powershell
docker compose -f compose.yaml -f compose.database-tests.yaml run --build --rm tests python -m pytest tests/integration/test_chat.py -q -p no:cacheprovider
```
