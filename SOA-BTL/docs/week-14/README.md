# Hồ sơ tuần 14 · AI Student Assistant

**Nhóm 10 · Kiến trúc hướng dịch vụ.** Kỳ báo cáo 02–07/12/2026 (UTC+7), sau mốc tuần 13 ngày 01/12. Mã nguồn bàn giao lấy tại `main` commit `7aeb123`. Việc trên nhánh riêng được ghi theo trạng thái tích hợp tại thời điểm chốt. [Repository tại mốc bàn giao](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/tree/7aeb123/SOA-BTL) · [Backlog tuần 14](../backlog.md#tuần-14--hoàn-thiện-mvp-0207122026)

## OpenAPI và Swagger

File YAML độc lập được gộp từ đặc tả nguồn của `7aeb123` bằng `backend/scripts/bundle_openapi.py`. Có thể import file vào Swagger Editor. Swagger của ứng dụng mở ở `/docs/` khi backend local chạy. [OpenAPI tuần 14](openapi-tuan-14.yaml) · [OpenAPI nguồn](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/backend/openapi/openapi_modular/openapi_modular/openapi.yaml) · [Swagger local](http://127.0.0.1:8000/docs/)

Kiểm chứng bằng Flask test client cho kết quả `200` ở `/docs/` và `/openapi/openapi.yaml`. Tất cả 22 thao tác OpenAPI khớp method/path. Flask còn hai thao tác chưa vào đặc tả là `GET /api/v1/quiz-reviews` và `GET /api/v1/learning-analyses`. `POST /api/v1/documents/sync` còn cần mô tả phản hồi `413`. [Kết quả đối chiếu JSON](evidence/http-va-doi-chieu-openapi.json) · [Audit của Nam](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/docs/api_contract_audit.md)

## Minh chứng kiểm thử

| Mốc và môi trường | Kết quả ghi nhận | Tệp bằng chứng |
| --- | --- | --- |
| Đợt QA của Nam, mã sau PR #12 (`f2b08e3`), lưu ở `5794fc7` | 745 unit/integration đạt trên cấu hình có SQLite và PostgreSQL/pgvector, 19 E2E đạt trên PostgreSQL/pgvector với AI giả lập, 65 test Extension đạt. Thử HTTP với Gemini thật cho các luồng trong báo cáo QA. | [Báo cáo và ảnh](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/docs/test-results/README.md) · [Postman collection](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/tests/postman/ai_student_assistant.postman_collection.json) |
| Chạy lại `main` tại `7aeb123`, Python 3.12 và SQLite | 529 đạt, 2 lỗi và 233 bỏ qua vì thiếu PostgreSQL. 12 unit test Grade Planning đạt. | [JUnit main](evidence/pytest-main-7aeb123.xml) |
| Chạy lặp hai ca lịch sử Chat/RAG trên cùng `7aeb123` | Mỗi ca đạt 5/6 lần, lỗi 1/6 lần. Hiện tượng là thứ tự tin nhắn và kết quả lấy tin cuối biến động. | [Kết quả 6 lượt](evidence/sqlite-kiem-tra-thu-tu-chat.json) |
| Kiểm thử nhánh Hưng tại `0bd9c76` | 16 unit test Documents đạt, gồm ba ca mới về đoạn văn, overlap theo câu và câu dài. | [JUnit Documents](evidence/pytest-hung-0bd9c76.xml) |
| Kiểm thử nhánh Kiên tại `11f09d9` | 15 unit test JWT đạt, 21 integration test Auth bỏ qua vì thiếu PostgreSQL. | [Mã kiểm thử JWT](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/11f09d9/SOA-BTL/backend/tests/unit/test_jwt.py) |
| Smoke test Grade Planning và Swagger tại `7aeb123`, Flask test client với SQLite in-memory | 10 request luồng điểm và phiên khớp kỳ vọng. Có phản hồi `201`, `200`, `401`, `404` và `422`. | [Request và response](evidence/http-va-doi-chieu-openapi.json) |

Coverage chưa đo. JUnit đã lược tên máy và token phiên sinh bởi fixture. Kết quả chạy mới ghi đúng nhánh và phạm vi từng lượt.

## Demo Grade Planning

Chạy từ `SOA-BTL` khi Docker Desktop sẵn sàng. Dùng Compose để khởi động Flask và PostgreSQL/pgvector, áp migration và nạp seed phát triển. [README dự án](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/README.md) · [Hướng dẫn backend](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/backend/README.md)

```powershell
docker compose up --build -d
docker compose exec backend python -m flask --app wsgi:app db upgrade
docker compose exec backend python -m flask --app wsgi:app db-seed-demo
```

1. Mở Swagger. Gọi `POST /client-sessions` và nhập `session_token` của response `201` vào **Authorize** theo `X-Session-Token`. [Swagger](http://127.0.0.1:8000/docs/)
2. Gọi `POST /grade-goals` cho môn `SOA-DEMO`, `scope_type=COURSE_FINAL`, `grading_rule=WEIGHTED_AVERAGE`, `target_score=8.5`, `max_scale=10`, `data_source=MANUAL`. Lấy `id` từ response `201`.
3. Gọi `POST /grade-goals/{goal_id}/calculate` với giữa kỳ 40%, đã chấm 8,5/10, và cuối kỳ 60%, chưa chấm. Mỗi thành phần dùng `data_source=MANUAL`. Kỳ vọng `200`, `is_feasible=true`, cuối kỳ cần 8,5/10, tổng kết tối đa 9,4/10. Request đầy đủ nằm ở ca `calculate_feasible`. [Minh chứng HTTP](evidence/http-va-doi-chieu-openapi.json)
4. Đổi trọng số cuối kỳ thành 50% rồi gọi lại. Kỳ vọng `422 INVALID_GRADE_WEIGHTS`. Có thể minh họa thêm `401` khi bỏ token và `404` khi dùng phiên thứ hai với cùng mã mục tiêu.
5. Giải thích pattern thao tác trên một tài nguyên. `PATCH /grade-goals/{goal_id}` lưu mục tiêu. `POST /grade-goals/{goal_id}/calculate` nhận bảng thành phần trong request và trả dự tính, không thay đổi mục tiêu đã lưu. `schema` kiểm tra đầu vào, `service` tính điểm, `repository` truy cập dữ liệu. [API](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/backend/src/student_assistant/modules/grade_planning/api.py) · [Service](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/blob/7aeb123/SOA-BTL/backend/src/student_assistant/modules/grade_planning/service.py)

Để trình diễn một phần bộ test, chạy lệnh đầu từ `SOA-BTL/backend` trong môi trường Python đã cài `requirements-dev.txt`. Lệnh thứ hai chạy bộ test có PostgreSQL từ `SOA-BTL`. Nếu Gemini hoặc Portal gián đoạn, dùng kịch bản điểm nhập tay. Nếu Docker chưa sẵn sàng, dùng unit test và phản hồi JSON đã lưu.

```powershell
python -m pytest -q tests/unit/test_grade_planning.py
docker compose -f compose.yaml -f compose.database-tests.yaml run --build --rm tests
```
