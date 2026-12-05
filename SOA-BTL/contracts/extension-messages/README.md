# Sidebar ↔ Service Worker

Mọi request là object gửi qua `chrome.runtime.sendMessage`. Chỉ sender có cùng extension ID và URL chính xác `/src/sidebar/index.html` được chấp nhận. Content script và website không được gọi API helper.

Response chung: `{ok:true,data}` hoặc `{ok:false,error:{status,error_code,message,uncertain}}`. `uncertain=true` nghĩa là mutation có thể đã được server thực hiện; không tự retry.

| type | Fields | Result |
|---|---|---|
| `GET_STATE` | — | `{baseUrl,hasToken,ownerId,expiresAt,selectedSessionId}`; không trả token |
| `CONFIGURE` | `baseUrl`, `token?` | State mới; bỏ token giữ identity nếu URL không đổi; token rỗng xoá identity |
| `CONNECT` | — | Giữ identity hiện có hoặc gọi POST client-sessions nếu chưa có |
| `SELECT_SESSION` | `sessionId: UUID|null` | Lưu hội thoại sẽ khôi phục khi mở sidebar |
| `API_REQUEST` | `request:{path,method?,body?,query?}` | JSON API; worker tự gắn X-Session-Token |
| `PORTAL_READ` | `consent:true` | `{courseId,courseName,pageTitle,url,sections,documents,isPartialContent}` từ tab đang mở |
| `PORTAL_READ_QUIZ` | `consent:true` | `{courseId,externalQuizId,quizTitle,url,items}` từ trang kết quả Quiz Portal |
| `PORTAL_READ_GRADES` | `consent:true` | `{courseId,url,components}` từ trang bảng điểm Portal |
| `PORTAL_SYNC` | `consent:true,courseId,purpose` + (`document:{externalDocId}` hoặc `syncKind:'PAGE_TEXT'`) | Metadata tài liệu từ API sync; chỉ nhận file hoặc nội dung trang trong cache đọc đã cấp quyền |
| `PORTAL_FORGET` | — | Xoá grant/cache và abort các bước fetch/upload đang chờ |

API allowlist gồm chat, documents, consents, grade-goals, quiz-reviews (kèm comment-suggestions) và learning-analyses. Base URL chỉ HTTP localhost/127.0.0.1:8000–8001 dưới `/api/v1`. Không nhận full URL, headers/token tuỳ ý, cookie hay API key. `query.document_ids` là mảng, encode thành query lặp. Request multipart chỉ được tạo nội bộ trong Portal sync PDF; sync nội dung chữ trên trang (`PAGE_TEXT`) gửi JSON `sections`.

`PORTAL_READ` không tự sync dữ liệu lên server. `PORTAL_SYNC` yêu cầu cache cùng tab/môn/URL còn hạn 15 phút, PDF <=8MiB, cùng Portal. Backend kiểm tra consent và `PORTAL_ACCESS` độc lập. Không có message tự gửi comment, sửa điểm hoặc đọc thông tin đăng nhập.
