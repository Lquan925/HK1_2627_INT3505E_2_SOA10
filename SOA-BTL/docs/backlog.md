# Backlog AI Student Assistant

## Tuần 14 · Hoàn thiện MVP (02–07/12/2026)

Mốc bàn giao là `main` tại `7aeb123`. Phân công kế thừa [bảng module tuần 13](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/docs/modules.md) và được đối chiếu với commit của từng thành viên. P0 là việc phục vụ nghiệm thu tuần 14. P1 là phần cần tích hợp hoặc xác minh tiếp. Tiêu chí bám theo mục A–E của yêu cầu *Technical Evaluation – Giai đoạn 1*.

| Mã | Ưu tiên | Hạng mục | Phụ trách | Trạng thái | Tiêu chí nghiệm thu và minh chứng |
| --- | --- | --- | --- | --- | --- |
| T14-01 | P0 | API Quiz Review, Comment Suggestions và Learning Analyses (UC06, UC07, UC10) | Quân triển khai, Nam kiểm thử | Đã tích hợp vào `main` | Tạo/xem review, hạ về `QUALITATIVE_ONLY` khi thiếu rubric, sinh nháp comment không lưu, lưu kết quả phân tích với bằng chứng quan sát và suy luận AI. [c613fe3](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/c613fe3), [kiểm thử](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/docs/test-results/README.md) |
| T14-02 | P0 | Hoàn thiện tóm tắt tài liệu (UC05) | Quân triển khai adapter, Hưng phụ trách Documents | Đã tích hợp vào `main` | `POST /documents/summarize` trả tóm tắt có trích dẫn và lưu lịch sử `SUMMARY`. Kiểm tra cờ `is_partial_content` cho nguồn thiếu. [c613fe3](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/c613fe3), [phản hồi Postman](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/docs/test-results/09_postman_documents_summarize.png) |
| T14-03 | P0 | Gemini, RAG và cấu hình demo | Quân | Đã tích hợp vào `main` | Gọi được LLM và embedding, đối chiếu đoạn trích với nguồn, trả `INSUFFICIENT_CONTEXT` khi thiếu căn cứ. Quyền demo được giới hạn theo phiên. [23562c0](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/23562c0), [phản hồi RAG](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/docs/test-results/06_postman_chat_rag.png) |
| T14-04 | P0 | Extension UET StudyMate và đồng bộ PDF | Quân | Đã tích hợp sidebar cơ bản | Kết nối phiên, đọc trang trong phạm vi người dùng cho phép, chọn PDF rồi đồng bộ, xem trạng thái lập chỉ mục và citation. Có kiểm thử trên fixture trình duyệt. [ae456a7](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/ae456a7), [hướng dẫn Extension](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/extension/README.md) |
| T14-05 | P0 | Kiểm thử hồi quy, Postman và bàn giao QA | Nam | Đã tích hợp bằng chứng vào `main` | Ghi nhận 745 unit/integration, 19 E2E và 65 test Extension đạt ở đợt kiểm thử của Nam. Đính kèm kết quả kiểm chứng lại tuần 14, gồm các lỗi phát hiện và lý do bỏ qua PostgreSQL. [5794fc7](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/5794fc7), [báo cáo test](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/docs/test-results/README.md), [JUnit tuần 14](week-14/evidence/pytest-main-7aeb123.xml) |
| T14-06 | P0 | Kiểm chứng lại Grade Planning (UC08, UC09) | Tấn phụ trách module, Nam phụ trách QA | Đã kiểm chứng mạch tạo/xem/sửa/tính trên `main` | Mục tiêu 8,5/10 với giữa kỳ 8,5 điểm và trọng số 40% cho kết quả cần 8,5 ở cuối kỳ. Trọng số sai trả `422`, thiếu phiên trả `401`, phiên khác trả `404`. Mã của Tấn bàn giao từ tuần 13. [f4f96e5](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/f4f96e5), [minh chứng HTTP](week-14/evidence/http-va-doi-chieu-openapi.json) |
| T14-07 | P0 | Ổn định thứ tự lịch sử Chat/RAG | Quân sửa, Nam xác nhận hồi quy, Hưng đối chiếu citation | Có hai ca SQLite lúc đạt lúc lỗi | Giữ `USER` trước `ASSISTANT` khi thời điểm lưu trùng nhau. Kiểm tra lịch sử, tin cuối và citation sau khi lập lại chỉ mục. Chạy lặp trên SQLite và kiểm tra PostgreSQL. [Kết quả chạy lặp](week-14/evidence/sqlite-kiem-tra-thu-tu-chat.json), [repository Chat](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/backend/src/student_assistant/modules/chat/repository.py) |
| T14-08 | P0 | Đồng bộ OpenAPI, ví dụ và README | Nam, Quân và Kiên | 22/22 thao tác khai báo khớp route. Còn phần mở rộng | Bổ sung contract cho `GET /quiz-reviews`, `GET /learning-analyses` và `413` khi sync file quá lớn. Cập nhật trạng thái MVP, cấu hình, lệnh migration/seed/test trong README. Gộp lại YAML sau khi duyệt thay đổi. [OpenAPI tuần 14](week-14/openapi-tuan-14.yaml), [đối chiếu](week-14/evidence/http-va-doi-chieu-openapi.json) |
| T14-09 | P0 | Chuẩn bị môi trường và demo có thể chạy lại | Quân điều phối, Kiên môi trường, Tấn kịch bản điểm, Nam kiểm thử | Có Compose, seed, Swagger và kịch bản. Cần diễn tập trên bản chốt | Áp migration, nạp dữ liệu mẫu, chạy test có PostgreSQL/pgvector và trình diễn một request thành công, một request lỗi. Dùng Grade Planning với dữ liệu nhập tay nếu Gemini hoặc Portal gián đoạn. [Kịch bản và lệnh chạy](week-14/README.md#demo-grade-planning) |
| T14-10 | P0 | Slide và hồ sơ nghiệm thu | Hưng và Nam chuẩn bị, Quân duyệt | Có backlog, báo cáo Word, OpenAPI và minh chứng. Slide chờ hoàn thiện | Chuẩn bị 7–10 slide về luồng MVP, kiến trúc, lý do thiết kế `POST /grade-goals/{goal_id}/calculate`, kết quả test, lỗi đang mở và demo. Cả nhóm chuẩn bị giải thích endpoint thuộc phạm vi mình. [Hồ sơ tuần 14](week-14/README.md) |
| T14-11 | P1 | Chia đoạn theo câu và đoạn văn | Hưng triển khai, Quân review | Có trên `Hung_branch`, 16 test Documents đạt | Review giới hạn độ dài, overlap và nhãn nguồn. Thử đồng bộ dữ liệu mẫu trên PostgreSQL và xác nhận citation cũ vẫn đọc được trước khi merge. [0bd9c76](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/0bd9c76), [JUnit Documents](week-14/evidence/pytest-hung-0bd9c76.xml) |
| T14-12 | P1 | JWT Bearer cho phiên client | Kiên triển khai, Nam kiểm thử, Quân review | Có trên `origin/Kien_branch`. 15 test JWT đạt, 21 test API PostgreSQL chờ môi trường chạy lại | Xác nhận cấp JWT ngắn hạn, duy trì `X-Session-Token`, thu hồi phiên chặn cả hai loại token. Gộp OpenAPI và kiểm tra Swagger sau tích hợp. [11f09d9](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/11f09d9), [Mã kiểm thử JWT](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/11f09d9/SOA-BTL/backend/tests/unit/test_jwt.py) |
| T14-13 | P1 | Bố cục sidebar và nội dung tiếng Việt | Nam triển khai, Quân review | Có trên `origin/frontend/extension-layout` | Rà soát giao diện điểm, quiz và ôn tập. Chạy lại `node --test` và thử Sidebar trên Chrome/Edge sau tích hợp. [97c35a4](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/97c35a4) |
| T14-14 | P1 | Xác minh quyền Portal trên môi trường thực | Quân, Kiên phối hợp | Chờ điều kiện tích hợp Portal thật | Có verifier `PORTAL_ACCESS` kiểm tra quyền môn/nguồn và xác minh luồng trên tài khoản được phép dùng. Chạy thử tài liệu chia sẻ, PDF chuyển hướng và trường hợp bị từ chối. [Phụ thuộc Portal](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/extension/README.md#đọc-trang-portal-và-chọn-pdf) |

## Cập nhật tuần 13 (01/12/2026)

| Công việc | Trạng thái | Phụ trách |
| --- | --- | --- |
| Auth/Consent và owner isolation | Đã triển khai và có test | Kiên |
| Sync/search/chunk và vector | Đã triển khai; demo bằng nguồn mẫu giới hạn | Hưng |
| Chat/RAG, lịch sử, citation và AI client | Đã triển khai; Portal thật còn thiếu | Quân |
| Grade Planning | Đã triển khai và test với PostgreSQL | Tấn |
| Sửa cleanup và dữ liệu test RAG trên PostgreSQL | Hoàn thành; toàn suite 641 PASS, 0 SKIP | Quân, phối hợp Nam/nhóm |
| Ghép `DOCUMENT_CHAT` cho tóm tắt | Chưa xong | Hưng, Quân |
| Đối chiếu contract với implementation, đóng gói bằng chứng | 17 route khớp 22 thao tác theo method/path; có [bảng sản phẩm và bằng chứng](week-13/README.md#đối-chiếu-sản-phẩm-bắt-buộc) | Nam, Quân |
| Slide, báo cáo tiến độ và demo tuần 13 | Có [gói trình bày](week-13/README.md) gồm 7 slide, báo cáo 2 trang và bằng chứng Swagger Grade Planning; chờ xác nhận góp ý tuần 12 | Nam, Quân phối hợp nhóm |
| Quiz Review, Comment, Recommendation, Extension | Chưa triển khai luồng hoàn chỉnh; cần phân công | Nhóm cần chốt |

Bằng chứng test: [JUnit XML](../tests/evidence/week13-junit.xml). Demo gọi provider AI thật tách khỏi test nghiệp vụ dùng provider giả lập. Các mục thiết kế ở bảng cũ bên dưới là lịch sử backlog; không dùng để suy ra mọi module hiện vẫn là khung.

## Backlog giai đoạn thiết kế

**Phụ trách cập nhật** · Hưng. **Điều phối và duyệt bàn giao** · Quân.

P0 là hạng mục cần cho bài nộp. P1 là công việc triển khai tiếp theo. Trạng thái «Có bản nháp» ghi nhận tài liệu hoặc mã khung đã có trong repo. Tiêu chí nghiệm thu mô tả phần cần kiểm tra trước khi đóng việc.

| Mã | Ưu tiên | Công việc | Phụ trách | Trạng thái | Phụ thuộc | Tiêu chí nghiệm thu |
| --- | --- | --- | --- | --- | --- | --- |
| B01 | P0 | Chốt project brief | Quân | Cần hoàn thiện | — | Tài liệu 1–2 trang mô tả bài toán, người dùng và ứng dụng tiêu thụ API, use case và phạm vi MVP. |
| B02 | P0 | Chốt resource model và sơ đồ kiến trúc | Quân | Có bản nháp | B01 | Sơ đồ thể hiện Portal, Extension, Flask, PostgreSQL/pgvector và dịch vụ AI. Tài nguyên chính được đối chiếu với API và ERD. |
| B03 | P0 | Hoàn thiện thiết kế cơ sở dữ liệu và ERD | Kiên | Có bản nháp | B01, B04–B06 | ERD ghi cardinality, PK/FK, chủ sở hữu dữ liệu và phạm vi consent. Nêu rõ dữ liệu lưu lâu dài và hai thao tác stateless. |
| B04 | P0 | Rà soát đặc tả Consents và Documents | Nam | Có bản nháp | B01 | Sáu thao tác theo phân công có schema và ví dụ. Mô tả opt-in/out, trạng thái chỉ mục, `SHORT`/`DETAILED` và `is_partial_content`. |
| B05 | P0 | Rà soát đặc tả Chat và Recommendations | Hưng | Có bản nháp | B01 | Sáu thao tác theo phân công có schema và ví dụ. Mô tả ngữ cảnh môn học, citation, kiến thức ngoài nguồn và trường hợp thiếu dữ liệu. |
| B06 | P0 | Rà soát đặc tả QuizReviews và GradePlanning | Tấn | Có bản nháp | B01 | Bảy thao tác theo phân công có schema và ví dụ. Mô tả rubric, thang điểm, trọng số và tính chất stateless của gợi ý bình luận và phép tính điểm. |
| B07 | P0 | Tích hợp đặc tả và chuẩn bị Swagger UI | Quân | Có bản nháp | B04–B06 | `$ref` phân giải được; thống nhất phiên client, xác thực và lỗi chung. Swagger UI mở được bằng hướng dẫn trong README. |
| B08 | P0 | Rà soát repo, README và phân công | Quân | Có bản nháp | B02, B03, B07 | README có lệnh khởi động, địa chỉ Swagger UI và liên kết đến tài liệu thiết kế, phân công và backlog. |
| B09 | P0 | Chuẩn bị slide thuyết trình | Hưng | Có bản nháp | B02, B03, B07 | Bộ slide có 6–8 trang, trình bày bài toán, kiến trúc, tài nguyên, ERD, API và các đánh đổi. |
| B10 | P0 | Duy trì backlog và đối chiếu bài nộp | Hưng | Có bản nháp | — | Mỗi mục có người phụ trách, ưu tiên, trạng thái và tiêu chí nghiệm thu. Cập nhật trạng thái sau khi nhóm duyệt. |
| B11 | P1 | Chuẩn bị migration PostgreSQL | Kiên | Đã triển khai và kiểm thử | B03 | Có migration/seed và test migration trên schema tạm. Cột vector chưa cố định chiều; chốt cấu hình trước khi thêm ANN index. |

Tham chiếu [bảng phân công](modules.md), [kiến trúc](architecture.md), [use case](use-cases.md), [đặc tả OpenAPI](../backend/openapi/openapi_modular/openapi_modular/openapi.yaml) và [slide thuyết trình](AI_Student_Assistant_redesign.pptx).
