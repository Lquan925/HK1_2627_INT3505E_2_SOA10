# Demo và bài nộp tuần 13

- [PowerPoint 7 slide](SOA-Tuan-13.pptx) và [báo cáo tiến độ 2 trang](Bao-cao-tien-do-Tuan-13.pdf).
- [Repository](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/tree/b373243/SOA-BTL), [OpenAPI](../../backend/openapi/openapi_modular/openapi_modular/openapi.yaml) và [Postman Search/RAG](../../contracts/http/examples/AI-Student-Assistant.postman_collection.json).
- [Bằng chứng HTTP](http-evidence.json), [JUnit](test-evidence.xml), [backlog](../backlog.md) và [phân công](../modules.md).

## Đối chiếu sản phẩm bắt buộc

| Sản phẩm | Nội dung nộp và bằng chứng |
| --- | --- |
| Mã nguồn backend | [Repository main tại b373243](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/tree/b373243/SOA-BTL), [cấu hình mẫu](../../backend/.env.example) và [lệnh chạy](#chạy-backend-và-mở-swagger). Bản clone sạch đã kết nối PostgreSQL, mở Swagger và tạo phiên trả 201. |
| Database | PostgreSQL, pgvector 0.8.7, 18 bảng ứng dụng và [migration `0001_initial`](../../backend/migrations/versions/0001_initial.py). Có [seed phát triển](../../backend/src/student_assistant/seed.py), [tài liệu SOA mẫu](../demo-data/soa-search-rag.sync.json) và dữ liệu điểm trong kịch bản bên dưới. |
| Chức năng | Auth/Consent, Documents sync/list/search/chunk, Chat GENERAL/COURSE_CONTEXT, Grade Planning. Grade Planning chạy trực tiếp với PostgreSQL và có luồng thu hồi quyền. Documents summarize có route, còn thiếu adapter Chat. Portal thật và Extension hoàn chỉnh còn chờ tích hợp. |
| Tài liệu API | [OpenAPI modular](../../backend/openapi/openapi_modular/openapi_modular/openapi.yaml) và [Swagger UI](http://127.0.0.1:8003/docs/). Đối chiếu method/path cho thấy 17 route Flask khớp 22 thao tác trong contract. 5 thao tác dự kiến thuộc Quiz Review, Comment và Recommendations. |
| Kiểm thử | [Postman Search/RAG](../../contracts/http/examples/AI-Student-Assistant.postman_collection.json), [kiểm thử HTTP Grade Planning](verify-grade-demo.py), [641 test đạt trong JUnit](test-evidence.xml), [response thực thi](http-evidence.json) và [ảnh thu hồi consent](demo-live-revoked.png). |
| Thuyết trình | [Bộ 7 slide](SOA-Tuan-13.pptx), [demo tương tác](http://127.0.0.1:8003/week-13-demo) và [báo cáo tiến độ 2 trang](Bao-cao-tien-do-Tuan-13.pdf). |

Mốc 60–70% MVP là mức đề xuất. Nhóm chưa thống nhất cách tính theo tính năng và điều kiện nghiệm thu. Số 17/22 chỉ đo độ phủ method/path của Flask so với OpenAPI, gồm cả route tóm tắt đang thiếu adapter.

## Chạy backend và mở Swagger

Backend dùng PostgreSQL/pgvector từ Docker. Chạy từ thư mục `SOA-BTL` bằng PowerShell. URL dưới đây dùng cấu hình phát triển mặc định của Compose.

```powershell
docker compose up -d db
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:DATABASE_URL = 'postgresql+psycopg://ai_student_assistant:student_assistant_local@127.0.0.1:5432/ai_student_assistant'
.\.venv\Scripts\python.exe -m flask --app wsgi:app db upgrade
.\.venv\Scripts\python.exe -m flask --app wsgi:app db-seed-demo
.\.venv\Scripts\python.exe -m waitress --listen=127.0.0.1:8002 wsgi:app
```

Mở [Swagger Grade Planning](http://127.0.0.1:8002/docs/#/GradePlanning). Luồng chính chạy bằng dữ liệu điểm nhập tay và ghi mục tiêu vào PostgreSQL. Luồng Search/RAG dùng bộ dữ liệu SOA, provider embedding/LLM và quyền nguồn demo theo [hướng dẫn của repo](../../README.md#chạy-demo-swagger-với-dữ-liệu-mẫu).

## Demo tương tác · khả thi và thu hồi consent

[Mở demo trực tiếp](http://127.0.0.1:8003/week-13-demo). Trang trình bày gọi Flask API thật với PostgreSQL. Nó gửi điểm minh họa dưới nhãn `PORTAL` để kích hoạt quy tắc consent. Mỗi lần tải lại trang, lần bấm bắt đầu tiếp theo sẽ tạo một phiên mới.

1. Bấm **Cấp quyền, lưu và tính điểm**. Chỉ vào lần tạo bị chặn `403` trước khi cấp consent, tiếp đến `201` và `200` với cùng mã mục tiêu đã lưu. Với mục tiêu **8,5/10**, cuối kỳ cần **9/10**.
2. Đổi mục tiêu lên **9,5** (nhập `9.5`) rồi bấm **Cập nhật và tính lại**. Điểm cuối kỳ cần **11/10**, trong khi tổng kết tối đa chỉ **9/10**.
3. Bấm **Thu hồi và gọi lại**. Cùng phiên và cùng mã mục tiêu trả `403` khi tính, và GET không còn liệt kê mục tiêu. Bấm **Cấp lại và gọi lại** để mục tiêu xuất hiện trở lại.

[Ảnh kết quả khả thi từ lần chạy thật](demo-live-allowed.png) · [Ảnh sau khi thu hồi consent](demo-live-revoked.png).

Để mở lại trang trên máy khác, giữ cấu hình database ở trên và chạy lệnh sau từ `SOA-BTL/backend`. Swagger của tiến trình này cũng có tại [cổng 8003](http://127.0.0.1:8003/docs/#/GradePlanning).

```powershell
.\.venv\Scripts\python.exe ../docs/week-13/consent_demo.py
```

## Kịch bản trình bày khoảng 4 phút

1. Trong **ClientSessions**, gọi **POST /client-sessions** với `{}`. Lấy `session_token` từ response 201, bấm **Authorize** và nhập giá trị vào `X-Session-Token`.
2. Trong **GradePlanning**, gọi **POST /grade-goals** với JSON dưới đây. Chỉ ra HTTP 201 và giữ `id` trả về.

```json
{
  "course_id": "SOA",
  "scope_type": "COURSE_FINAL",
  "target_score": 8,
  "max_scale": 10,
  "grading_rule": "WEIGHTED_AVERAGE",
  "data_source": "MANUAL"
}
```

3. Gọi **GET /grade-goals** với `course_id=SOA` để thấy cùng UUID và mục tiêu 8. Gọi **PATCH /grade-goals/{goal_id}** với `{"target_score":8.5}`; chỉ ra mục tiêu sau cập nhật.
4. Gọi **POST /grade-goals/{goal_id}/calculate** với JSON dưới đây. Giải thích `0,5 × 8 + 0,5 × 9 = 8,5`; API trả `required_avg_remaining_score = 9` và `is_feasible = true`.

```json
{
  "components": [
    {"name":"Giữa kỳ","weight_percent":50,"max_score":10,"earned_score":8,"is_completed":true,"data_source":"MANUAL"},
    {"name":"Cuối kỳ","weight_percent":50,"max_score":10,"earned_score":null,"is_completed":false,"data_source":"MANUAL"}
  ]
}
```

5. Bỏ thành phần cuối kỳ và gửi lại để nhận **422 INVALID_GRADE_WEIGHTS**. Hoặc **Logout** trong Authorize rồi gọi List để nhận **401**. Để minh họa thiếu quyền, giữ token và gửi Create với `course_id=SOA-PORTAL`, `data_source=PORTAL` mà chưa cấp consent; API trả **403**.

## Kiểm thử lại từ terminal thứ hai

Chạy tại thư mục `SOA-BTL/backend`, dùng cùng cấu hình PostgreSQL.

```powershell
$env:PYTHONUTF8 = '1'
.\.venv\Scripts\python.exe ../docs/week-13/verify-grade-demo.py
$env:TEST_DATABASE_URL = 'postgresql+psycopg://ai_student_assistant:student_assistant_local@127.0.0.1:5432/ai_student_assistant'
.\.venv\Scripts\python.exe -m pytest -q --junitxml=../docs/week-13/test-evidence.xml
```

Trước khi nộp, nhóm bổ sung nhận xét nguyên văn tuần 12 nếu có và xác nhận người nhận Quiz Review, Comment, Recommendation và Extension.
