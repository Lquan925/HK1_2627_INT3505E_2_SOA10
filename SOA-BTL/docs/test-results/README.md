# Kết quả kiểm thử tích hợp hệ thống (Sau khi merge `main`)

## I. Các phần đã đạt (PASS)

* **Kiểm tra dữ liệu mẫu (Database Seed):** Chạy kịch bản khởi tạo dữ liệu (`seed_integration.py`) 2 lần liên tiếp trên PostgreSQL đều thành công (`0 new records inserted`), không phát sinh trùng lặp dữ liệu (idempotent).
* **Kiểm thử đơn vị (Unit Tests):** Đạt **251/251** bài kiểm thử (`100% PASS` trong `6.47s`), các hàm xử lý logic độc lập hoạt động ổn định.
* **Kiểm thử luồng nghiệp vụ đầu-cuối (E2E Tests):** Đạt **14/14** kịch bản (`100% PASS` trong `5.33s`), toàn bộ 4 nhóm chức năng đã khớp chuẩn OpenAPI và thông suốt từ API xuống cơ sở dữ liệu PostgreSQL:
  * **Xác thực & Quản lý quyền (4/4 PASS):** Chặn truy cập khi thiếu token (`401`), tạo phiên làm việc mới (`201`), cấp và thu hồi quyền chia sẻ dữ liệu (`200`), đăng xuất và vô hiệu hóa token cũ (`204`), đảm bảo cô lập dữ liệu giữa các phiên người dùng.
  * **Đồng bộ & Quản lý tài liệu (3/3 PASS):** Chặn đồng bộ khi chưa cấp quyền (`403`), đồng bộ tài liệu mới và cập nhật tài liệu đã có (`201`/`200`), tìm kiếm, xem chi tiết từng đoạn nội dung (chunk) và tóm tắt tài liệu.
  * **Hỏi đáp AI theo ngữ cảnh tài liệu - RAG (3/3 PASS):** Tạo phiên hỏi đáp thông thường, hỏi đáp gắn với tài liệu môn học có trả về trích dẫn nguồn (citations) và lưu lịch sử hội thoại, tự động cảnh báo khi câu hỏi nằm ngoài phạm vi tài liệu (`INSUFFICIENT_CONTEXT`).
  * **Mục tiêu & Dự tính điểm (4/4 PASS):** Đã khắc phục lỗi prefix `/api/v1/grade-goals`; tạo, liệt kê và cập nhật mục tiêu điểm vào DB thật (`201`/`200`), bắt lỗi điểm vượt `max_scale` (`400`/`422`), bắt lỗi sai trọng số / thiếu điểm bài đã chấm (`422`), và tính toán phát hiện mục tiêu bất khả thi (`200`, `is_feasible=false`).

---

## II. Kiểm thử thủ công qua Postman (`http://localhost:8000`)

Đã xác minh trực tiếp qua HTTP server chạy trong Docker với header `X-Session-Token: integration-test-token-session-a`:

| Endpoint | Method | Kết quả | Tóm tắt phản hồi |
| --- | --- | --- | --- |
| `/api/v1/grade-goals` | `GET` | **200 OK** (`154 ms`) | Trả về mục tiêu điểm mẫu môn `INT3306` (`target_score: 8.5`, `max_scale: 10.0`, `COURSE_FINAL`, `WEIGHTED_AVERAGE`). |
| `/api/v1/documents` | `GET` | **200 OK** (`16 ms`) | Trả về danh sách 2 tài liệu `INDEXED` thuộc `session_a` (`INT2203` và `INT3306`). |
| `/api/v1/grade-goals/f30d8a4c-9696-55f8-9b41-e830491164f0/calculate` | `POST` | **200 OK** (`8 ms`) | Tính điểm thành công với 2 thành phần (`Midterm` 40% = `8.5/10`, `Final` 60% chưa làm): `is_feasible: true`, `required_avg_remaining_score: 8.5`, `max_possible_final_score: 9.4`. |

---

## III. Các vấn đề tồn đọng từ code của nhóm

### 1. Lỗi thứ tự xóa dữ liệu sau kiểm thử trên PostgreSQL (Integration Tests có sẵn)
* **Biểu hiện:** Các bài kiểm thử tích hợp chạy trên SQLite đều PASS, nhưng khi chạy trên PostgreSQL thì gặp lỗi dây chuyền ở `test_chat_auth.py`, `test_chat_rag.py` và `test_documents_auth_ai.py`.
* **Nguyên nhân:** Hàm teardown trong `tests/integration/test_chat_auth.py` (dòng 64) đang xóa bảng `message_documents` trước `chat_citations`, bị trigger `validate_message_document_scope()` của PostgreSQL chặn lại (`CheckViolation`), để lại dữ liệu rác cho các test chạy sau.
* **Hướng khắc phục:** Sửa thứ tự dọn dữ liệu trong hàm teardown để xóa `chat_citations` trước `message_documents` (hoặc dùng `TRUNCATE ... CASCADE`).

### 2. Các chức năng chưa triển khai API — Thiếu 5/22 endpoint theo OpenAPI
* Hệ thống hiện đã có **17/22** đường dẫn nghiệp vụ khớp chuẩn OpenAPI (`client_sessions`, `consents`, `documents`, `chat`, `grade_planning`). Còn thiếu **5** API chưa được triển khai trên backend:
  * `quiz_reviews` (2 API)
  * `comments` (1 API)
  * `recommendations` (2 API)

---

## IV. Ảnh chụp bằng chứng kiểm thử

1. **Danh sách Flask Routes (đã sửa prefix `/api/v1/grade-goals`) & Kiểm tra Seed 2 lần:**
   ![Routes and Seed](./01_routes_seed.png)
2. **Kết quả E2E Tests (14 passed in 5.33s):**
   ![E2E Pytest Results](./02_e2e_pytest.png)
3. **Kết quả Unit Tests mới nhất (251 passed in 6.47s):**
   ![Unit Pytest Results](./03_unit_pytest.png)
4. **Postman `GET /api/v1/grade-goals` (`200 OK`):**
   ![Postman Grade Goals](./04_postman_grade_goals.png)
5. **Postman `GET /api/v1/documents` (`200 OK`):**
   ![Postman Documents](./05_postman_documents.png)
6. **Postman `POST /api/v1/grade-goals/<goal_id>/calculate` (`200 OK`):**
   ![Postman Calculate Grade](./06_postman_calculate.png)
