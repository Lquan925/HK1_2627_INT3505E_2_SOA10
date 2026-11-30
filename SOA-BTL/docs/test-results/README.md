# Kết quả kiểm thử tích hợp hệ thống (Sau khi merge `main`)

## I. Các phần đã đạt (PASS)

* **Kiểm tra dữ liệu mẫu (Database Seed):** Chạy kịch bản khởi tạo dữ liệu (`seed_integration.py`) 2 lần liên tiếp trên PostgreSQL đều thành công (`0 new records inserted`), không phát sinh trùng lặp dữ liệu (idempotent).
* **Kiểm thử đơn vị (Unit Tests):** Đạt **245/245** bài kiểm thử (100% PASS), các hàm xử lý logic độc lập hoạt động ổn định.
* **Kiểm thử luồng nghiệp vụ đầu-cuối (E2E Tests):** Đạt **10/14** kịch bản, toàn bộ 3 nhóm chức năng cốt lõi đã khớp chuẩn OpenAPI và thông suốt từ API xuống cơ sở dữ liệu:
  * **Xác thực & Quản lý quyền (4/4 PASS):** Chặn truy cập khi thiếu token (`401`), tạo phiên làm việc mới (`201`), cấp và thu hồi quyền chia sẻ dữ liệu (`200`), đăng xuất và vô hiệu hóa token cũ (`204`), đảm bảo cô lập dữ liệu giữa các phiên người dùng.
  * **Đồng bộ & Quản lý tài liệu (3/3 PASS):** Chặn đồng bộ khi chưa cấp quyền (`403`), đồng bộ tài liệu mới và cập nhật tài liệu đã có (`201`/`200`), tìm kiếm, xem chi tiết từng đoạn nội dung (chunk) và tóm tắt tài liệu.
  * **Hỏi đáp AI theo ngữ cảnh tài liệu - RAG (3/3 PASS):** Tạo phiên hỏi đáp thông thường, hỏi đáp gắn với tài liệu môn học có trả về trích dẫn nguồn (citations) và lưu lịch sử hội thoại, tự động cảnh báo khi câu hỏi nằm ngoài phạm vi tài liệu (`INSUFFICIENT_CONTEXT`).

---

## II. Các lỗi phát hiện & Phần chưa hoàn thiện (FAIL)

### 1. Lỗi lệch đường dẫn API ở chức năng Mục tiêu điểm (`grade_planning`) — 4 ca E2E FAIL
* **Biểu hiện:** Toàn bộ 4 kịch bản kiểm thử (tạo/xem/cập nhật mục tiêu điểm, bắt lỗi điểm vượt thang tối đa, bắt lỗi tổng trọng số khác 100%, tính toán mục tiêu điểm bất khả thi) đều trả về lỗi `404 Not Found`.
* **Nguyên nhân:** Theo đặc tả OpenAPI, đường dẫn chuẩn là `/api/v1/grade-goals`. Tuy nhiên, `api/__init__.py` đang khai báo prefix `/api/v1/grade-planning` kết hợp với route `/grade-goals` trong `grade_planning/api.py`, làm đường dẫn bị dư thành `/api/v1/grade-planning/grade-goals`.
* **Hướng khắc phục:** Điều chỉnh lại `url_prefix` của `grade_planning_bp` về `/api/v1` cho khớp với OpenAPI.

### 2. Lỗi thứ tự xóa dữ liệu sau kiểm thử trên PostgreSQL — 22 failed, 26 errors (Integration Tests)
* **Biểu hiện:** Các bài kiểm thử tích hợp chạy trên SQLite đều PASS, nhưng khi chạy trên PostgreSQL thì gặp lỗi dây chuyền ở `test_chat_auth.py`, `test_chat_rag.py` và `test_documents_auth_ai.py`.
* **Nguyên nhân:** Hàm teardown trong `tests/integration/test_chat_auth.py` (dòng 64) đang xóa bảng `message_documents` trước `chat_citations`, bị trigger `validate_message_document_scope()` của PostgreSQL chặn lại (`CheckViolation`), để lại dữ liệu rác cho các test chạy sau.
* **Hướng khắc phục:** Sửa thứ tự dọn dữ liệu trong hàm teardown để xóa `chat_citations` trước `message_documents` (hoặc dùng `TRUNCATE ... CASCADE`).

### 3. Các chức năng chưa triển khai API — Thiếu 5/22 endpoint theo OpenAPI
* Hệ thống hiện đã có **17/22** đường dẫn nghiệp vụ (**13** khớp chuẩn, **4** lệch tiền tố). Còn thiếu **5** API chưa được triển khai trên backend:
  * `quiz_reviews` (2 API)
  * `comments` (1 API)
  * `recommendations` (2 API)

---

## III. Ảnh chụp bằng chứng kiểm thử

1. **Danh sách Flask Routes & Kiểm tra Seed 2 lần:**
   ![Routes and Seed](./01_routes_seed.png)
2. **Kết quả E2E Tests (10 passed, 4 failed):**
   ![E2E Part 1](./02_e2e_pytest_1.png)
   ![E2E Part 2](./03_e2e_pytest_2.png)
   ![E2E Part 3](./04_e2e_pytest_3.png)
3. **Kết quả Unit Tests (245 passed):**
   ![Unit Tests](./05_unit_pytest.png)