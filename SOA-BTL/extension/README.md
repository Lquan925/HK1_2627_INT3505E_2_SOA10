# Chrome Extension

Extension Manifest V3 cho Chrome/Edge, dùng HTML/CSS/JavaScript thuần, không cần build hoặc cài thư viện. Sidebar dùng nhận diện xanh UET và gọi API qua service worker; không dùng dữ liệu chat giả.

## Cài và chạy

1. Khởi động backend và migration theo [README gốc](../README.md). Chat GENERAL cần cấu hình LLM hợp lệ ở backend; tài liệu cần thêm embedding và PostgreSQL/pgvector.
2. Mở `chrome://extensions` (hoặc `edge://extensions`), bật **Developer mode**, chọn **Load unpacked**, chọn thư mục `C:\SOA\SOA-BTL\extension` chứa `manifest.json`.
3. Ghim **UET StudyMate** lên toolbar, bấm biểu tượng để mở sidebar.
4. Trong **Cài đặt kết nối**, chọn URL API, mặc định `http://127.0.0.1:8000/api/v1`. Demo Python dùng `http://127.0.0.1:8001/api/v1`. Chỉ hỗ trợ hai cổng 8000/8001 trên localhost/127.0.0.1.
5. Nếu đã có phiên demo hoặc dữ liệu trên backend, nhập **session_token ứng dụng của đúng phiên đó**. Nếu chưa có, để trống và bấm **Lưu & kết nối** để tạo phiên. Không nhập token/cookie/mật khẩu Portal.
6. Gửi câu hỏi ở **Kiến thức chung**. Mở **Lịch sử**, đóng/mở sidebar hoặc khởi động lại Chrome để kiểm tra hội thoại vẫn còn trên backend và phiên đã chọn được khôi phục.

Token lưu trong `chrome.storage.local`, chỉ dành cho ngữ cảnh extension tin cậy, không đưa vào content script. Không xoá dữ liệu extension nếu cần giữ token để truy cập lịch sử cũ. Khi hết hạn/thu hồi, UI báo 401; không âm thầm tạo owner mới. Tạo phiên mới không chuyển dữ liệu của phiên cũ sang phiên mới.

## Hỏi đáp theo tài liệu và citation

1. Vào **Tài liệu & nguồn**, nhập mã môn: ví dụ `SOA` cho dữ liệu demo; course thật trong URL `/courses/7040` dùng `7040`.
2. Tải danh sách tài liệu. Trong phần quyền, chủ động chọn **Hỏi đáp theo tài liệu**; nếu muốn xem toàn bộ đoạn trích, cấp thêm **Tìm kiếm và xem toàn bộ đoạn nguồn**. Bấm **Lưu quyền**.
3. Chọn nguồn có `index_status=INDEXED`, bấm **Hỏi từ nguồn đã chọn**. Hội thoại gắn với một môn; đổi môn cần tạo hội thoại mới.
4. Citation hiển thị snapshot `document_title`, `location_label`, `quoted_snippet` do backend lưu. **Xem đoạn nguồn** gọi API chunk và kiểm tra quyền hiện hành; link nguồn chỉ có khi backend cung cấp URL hợp lệ. Không tự đoán vị trí hoặc URL từ tên file.

API chunk dùng consent `KNOWLEDGE_SEARCH`; consent `KNOWLEDGE_QA` một mình chưa đủ cho thao tác xem toàn bộ chunk. Khi lịch sử bị 403, sidebar xoá nội dung/citation đang hiển thị. Lịch sử được tải tuần tự từng 100 message theo thứ tự cũ đến mới; danh sách hội thoại có nút tải tiếp mỗi 50 phiên.

Không tự retry request gửi câu hỏi: lỗi mạng/timeout có thể xảy ra sau khi backend đã lưu. UI giữ câu hỏi và yêu cầu tải lại lịch sử để kiểm tra trước khi tự gửi lại. Backend hiện chưa có idempotency key. Không chuyển hội thoại trong lúc đang gửi; có thể chuyển màn hình chức năng để xem tài liệu.

## Đọc trang Portal và chọn PDF

1. Mở trang môn học, Modules, bài học, syllabus hoặc trang xem file trên `https://portal.uet.vnu.edu.vn/courses/<id>`.
2. Khi mở sidebar hoặc chuyển sang tab Portal hợp lệ, extension **tự động đọc** mã môn, nội dung chữ và danh sách liên kết file (cũng có thể bấm **Đọc trang** bất cứ lúc nào để quét lại ngay). Extension nhận cả liên kết Canvas `modules/items/<id>`, trang file `files/<id>`, danh mục `files` và viewer `files?preview=<id>`. Bước đọc trang chưa gửi nội dung lên backend; danh sách vừa đọc vẫn hiển thị nếu bước tải danh sách backend bị lỗi.
3. Sidebar hiện file tìm thấy ngay trong tab **Tài liệu & nguồn**. Bấm **Đồng bộ** bên cạnh PDF (hoặc **Đồng bộ trang**) và xác nhận gửi đúng mục đó tới backend; nếu phiên/môn hiện tại chưa có consent tài liệu, extension tự động cấp consent phạm vi tất cả môn (`ALL_AUTHORIZED_COURSES`) khi bạn xác nhận gửi (bạn vẫn có thể bật/tắt hoặc thu hồi quyền bất cứ lúc nào trong khung *Quyền dữ liệu theo mục đích*).
4. PDF được tải bằng phiên trình duyệt hiện có, tối đa 8 MiB. Portal UET chuyển file sang `s3.evgcloud.net`; lần đầu đồng bộ, Chrome hỏi quyền truy cập đúng máy chủ này. Đây là quyền tùy chọn, chỉ cấp khi người dùng chấp nhận. Service worker luôn bắt đầu từ URL Portal của đúng môn/file đã chọn và chỉ nhận chuyển hướng vào kho `/uet/account_<id>/attachments/<id>/...` trên máy chủ đó. ID đối tượng lưu trữ có thể khác ID file Canvas khi dùng tài liệu chia sẻ. URL có chữ ký không được đưa vào sidebar hoặc backend. Không thu thập mật khẩu hay giá trị cookie/token Portal. Backend trích xuất PDF và lập chỉ mục; chỉ sau khi `INDEXED` mới chọn để RAG.
5. **Ngừng đọc / quên dữ liệu trang** xoá grant/cache tạm và huỷ fetch/upload đang chờ. Dữ liệu đã gửi/đã commit phía server không thể thu hồi bằng cách huỷ request; quyền backend quản lý riêng bằng consent.

Grant trang tạm có hạn 15 phút, gắn với tab/URL/môn. Chuyển trang hoặc tab cần đọc lại. Danh sách file được suy ra từ DOM trong vùng nội dung; chưa kiểm chứng trên DOM Portal đăng nhập thật. Không đọc trang quiz, bảng điểm, đăng nhập hoặc toàn bộ body khi thiếu vùng nội dung được hỗ trợ. File đổi hướng tải về CDN sẽ báo lỗi có giải thích.

Nếu **Đọc trang** chưa hiện tài liệu:

- Sau khi sửa mã nguồn, vào `chrome://extensions`, bấm **Tải lại** UET StudyMate, đóng/mở lại sidebar rồi thử lại.
- Chờ trang Portal tải xong; thử mở **Modules**, **Files** hoặc trực tiếp một PDF. Sidebar hiển thị tiến trình đọc và cảnh báo nếu Portal từ chối API, trả trang đăng nhập hoặc hết thời gian tìm file.
- Tên file xuất hiện mới xác nhận tìm thấy liên kết. Để chatbot đọc nội dung, cần kết nối backend, cấp quyền, đồng bộ tới `INDEXED`, chọn nguồn rồi dùng **Từ tài liệu**.
- Nếu backend chạy bằng Docker, cấu hình embedding trong `.env` **ở thư mục gốc** theo `compose.yaml`; `backend/.env` chỉ dành cho Python chạy cục bộ. Đồng thời cần verifier `PORTAL_ACCESS`; backend mặc định chưa có, nên riêng việc sửa extension chưa hoàn tất luồng Portal thật.

**Phụ thuộc bắt buộc cho dữ liệu Portal thật:** backend phải có `PORTAL_ACCESS` xác minh quyền owner/môn/nguồn. Consent và khả năng nhìn thấy file trên trình duyệt không thay thế verifier đó. `backend/demo_server.py` chỉ cho owner demo cấu hình sẵn, môn `SOA`, nguồn `demo-soa-01`; không cho course `7040` và file ID thật. Không đổi các ID thành ID demo để vượt kiểm tra. Extension sẽ hiển thị lỗi 403/503 từ backend. Xem [Chat integration](../backend/src/student_assistant/modules/chat/README.md).

### Demo local với tài liệu môn thật trên Portal

Chế độ này là cấp quyền thủ công để trình diễn trên máy cá nhân, không xác minh qua API của trường. Docker chỉ publish backend ở `127.0.0.1`.

Trong `.env` gốc (nếu chạy Docker) hoặc `backend/.env` (nếu chạy Python trực tiếp), cấu hình:

```dotenv
LOCAL_DEMO_ENABLED=true
LOCAL_DEMO_OWNER_ID=*
LOCAL_DEMO_COURSE_IDS=*
```

- `LOCAL_DEMO_OWNER_ID=*` chấp nhận tự động mọi phiên ứng dụng (`client_session_id` dạng UUID) tạo mới trên máy local mà không phải sửa `.env` lại; nếu muốn giới hạn đúng một phiên duy nhất, thay `*` bằng UUID trong **Cài đặt kết nối → Phiên ứng dụng** (không dùng session token).
- `LOCAL_DEMO_COURSE_IDS=*` cho phép tất cả mã môn số trên Portal; nếu chỉ cần một vài môn, dùng danh sách như `7040,6870`.
- Token phiên và consent vẫn bắt buộc; chế độ này mặc định tắt và không dùng cho triển khai nhiều người dùng.

Chạy `docker compose up --build -d backend` (hoặc khởi động lại `flask run`) để áp dụng. Cấu hình Gemini (`GEMINI_API_KEY`) trong cùng file `.env`. Khi đồng bộ PDF, chấp nhận quyền tùy chọn tới `s3.evgcloud.net` do Chrome hỏi. Tài liệu cần trạng thái `INDEXED`, sau đó chọn nguồn và bấm **Hỏi từ nguồn đã chọn**.

## Phạm vi hiện tại

- Đã nối đầy đủ các luồng trong sidebar và backend:
  - Kết nối phiên ứng dụng, Chat `GENERAL` / `COURSE_CONTEXT`, lịch sử hội thoại, citation và xem chi tiết chunk.
  - Quản lý consent (`COURSE_DOCUMENTS`, `QUIZ_SUBMISSIONS`, `GRADE_BOOK`).
  - Đọc trang Portal (`PORTAL_READ`) và đồng bộ cả **nội dung chữ trên trang (`PAGE_TEXT`)** lẫn **file PDF được chọn**.
  - **Tóm tắt tài liệu** (`POST /documents/summarize`) đã ghép adapter `DOCUMENT_CHAT` lưu vào lịch sử chat.
  - **Mục tiêu & dự tính điểm** (UC08–09: `GET/POST/PATCH /grade-goals`, `calculate`, hỗ trợ đọc bảng điểm Portal hoặc nhập tay).
  - **Review quiz & Gợi ý comment** (UC06–07: `GET/POST /quiz-reviews`, `comment-suggestions`, hỗ trợ đọc trang kết quả quiz Portal hoặc nhập tay; không tự sửa điểm hoặc tự gửi comment).
  - **Gợi ý ôn tập** (UC10: `GET/POST /learning-analyses`, tách bạch bằng chứng quan sát và suy luận AI).
- Chưa xác nhận gọi AI thật hoặc DOM Portal đăng nhập thật trên máy người dùng; kiểm thử tự động dùng transport/DOM fixture. Để dùng tài liệu/RAG Portal thật trên backend mặc định (`create_app()`), vẫn cần cấu hình verifier `PORTAL_ACCESS` phía server.

## Kiểm tra

Node.js 20 trở lên; không có dependency cần cài:

```powershell
cd C:\SOA\SOA-BTL\extension
npm.cmd test
```

`npm.cmd` tránh lỗi PowerShell chặn `npm.ps1`. Tests kiểm tra allowlist, sender, token, lỗi/timeout, không gửi lại POST, worker restart, pagination, consent scope, escaping và Portal scope/revocation/PDF.

Browser fixtures trong `tests/fixtures/` phải mở qua HTTP, không bằng file trực tiếp, vì dùng ES modules. `portal-browser-test.html` dùng DOM giả lập Portal và `sidebar-browser-test.html` dùng runtime/backend giả lập; không truy cập Portal thật. Các fixture không được khai báo `web_accessible_resources` và không được service worker tin cậy để gọi API.

Tài liệu Chrome: [Side Panel API](https://developer.chrome.com/docs/extensions/reference/api/sidePanel), [Storage access](https://developer.chrome.com/docs/extensions/reference/api/storage), [Service worker lifecycle](https://developer.chrome.com/docs/extensions/develop/concepts/service-workers/lifecycle).

| Thư mục | Trách nhiệm |
| --- | --- |
| `public/` | Tài nguyên tĩnh và biểu tượng extension. |
| `src/sidebar/components/` | Thành phần giao diện dùng chung. |
| `src/sidebar/features/consent/` | Cấp, từ chối và thu hồi quyền sử dụng từng loại dữ liệu (UC02). |
| `src/sidebar/features/chat/` | Hỏi đáp kiến thức và hiển thị nguồn (UC03). |
| `src/sidebar/features/documents/` | Tìm kiếm, chọn tài liệu và tóm tắt (UC04, UC05). |
| `src/sidebar/features/quiz-review/` | Hiển thị đánh giá tham khảo, điểm khác biệt và giới hạn dữ liệu (UC06). |
| `src/sidebar/features/comments/` | Xem, sửa và sao chép comment; sinh viên tự gửi (UC07). |
| `src/sidebar/features/grade-planning/` | Thiết lập mục tiêu, bổ sung dữ liệu và xem dự tính điểm (UC08, UC09). |
| `src/sidebar/features/recommendations/` | Nội dung nên ôn tập cùng tài liệu có căn cứ (UC10). |
| `src/content/portal-adapters/` | Kiểm tra Portal được hỗ trợ, đọc cấu trúc trang qua adapter riêng cho từng Portal. |
| `src/content/extractors/` | Trích xuất môn học, tài liệu, quiz và điểm trong phạm vi quyền đã cấp. |
| `src/background/messaging/` | Service worker điều phối message giữa sidebar/content script và request đến backend. |
| `src/background/storage/` | Lưu cấu hình, trạng thái consent và xử lý thu hồi quyền. |
| `src/shared/` | `constants/`, `types/`, `utils/` chỉ dùng trong extension. |
| `tests/unit/`, `tests/integration/` | Dành cho kiểm thử khi có mã nguồn. |

Việc mở/đóng sidebar và kiểm tra trang được hỗ trợ thuộc UC01, cần phối hợp sidebar, content script và service worker.

Khi triển khai, dùng allowlist cho URL Portal và backend, khai báo quyền Chrome tối thiểu cần thiết. Chỉ trích xuất sau consent; không đọc thông tin đăng nhập hoặc làm thay đổi dữ liệu chính thức trên Portal. Thu hồi quyền phải chặn lần lấy dữ liệu tiếp theo và ngừng xử lý đang phụ thuộc quyền đó.

Hợp đồng message nằm tại [`../contracts/extension-messages/`](../contracts/extension-messages/README.md); hợp đồng REST nằm tại [`../contracts/http/`](../contracts/http/README.md). API key của nhà cung cấp AI không được đưa vào extension.
