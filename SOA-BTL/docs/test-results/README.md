# Kết quả kiểm thử hệ thống (Tuần 14 & Tuần 15)

> **Báo cáo chính thức Tuần 15 (Final Release `v1.0.0`):**
> - **Kiểm thử tự động & Độ phủ mã nguồn (`813` backend tests `88%` coverage + `67` extension tests):** [test-report.md](test-report.md)
> - **Kiểm thử hiệu năng & tải Locust (`20` & `50` users, `0.00%` lỗi, phân tích bottleneck):** [performance-evidence.md](performance-evidence.md)
> - **Script Load Test tái hiện được:** [tests/performance/locustfile.py](../../tests/performance/locustfile.py)

---

## I. Kiểm thử tự động (Mốc Tuần 14 — sau merge `main` `f2b08e3`)

* **Danh sách Route Flask (`flask routes`):** Đủ **22/22** endpoint theo đặc tả OpenAPI v2.0.0 (`0` lệch prefix, `0` thiếu route), kèm 2 route liệt kê hỗ trợ Extension (`GET /api/v1/quiz-reviews`, `GET /api/v1/learning-analyses`).
* **Unit + Integration Tests (`tests/unit` + `tests/integration` trên SQLite & PostgreSQL 17 / `pgvector 0.8.7`):** Đạt **745/745** bài kiểm thử (**100% PASS** trong `76.80s`, `0` failed, `0` skipped) — bao gồm `Auth/Consents`, `Documents` (`sync`/`search`/`summarize`/`pypdf`), `Chat GENERAL/RAG`, `Grade Planning`, `Quiz Reviews`, `Comment Suggestions`, `Learning Analyses`, `Gemini` client, `LocalDemoPortalAccess` và `OpenAPI` modular.
* **E2E Integration Tests (`tests/e2e` trên PostgreSQL/pgvector thật):** Đạt **19/19** kịch bản (**100% PASS** trong `3.60s`):
  * **Xác thực & Quản lý quyền (4/4 PASS):** Chặn thiếu token (`401`), tạo/thu hồi phiên (`201`/`204`), cấp & thu hồi consent (`200`), cô lập dữ liệu chéo phiên (`403`/`404`).
  * **Đồng bộ, Tìm kiếm & Tóm tắt tài liệu (3/3 PASS):** Chặn chưa cấp quyền (`403`), sync tạo mới/cập nhật (`201`/`200`), tìm kiếm vector, xem chunk và tóm tắt lưu `ChatMessage` + `ChatCitation` qua `DocumentChatAdapter` thật.
  * **Hỏi đáp AI GENERAL & RAG (3/3 PASS):** Phiên `GENERAL` (`has_external_knowledge=true`), phiên `COURSE_CONTEXT` trả trích dẫn nguồn (`citations`) và cảnh báo ngoài ngữ cảnh (`INSUFFICIENT_CONTEXT`).
  * **Mục tiêu & Dự tính điểm (4/4 PASS):** CRUD `grade-goals`, chặn `target_score > max_scale`, bắt lỗi sai trọng số / thiếu điểm (`422`), phát hiện mục tiêu bất khả thi (`is_feasible=false`).
  * **Đánh giá Quiz & Gợi ý Comment (4/4 PASS):** Chặn thiếu token/consent (`401`/`403`), đánh giá `COMPLETE` có `is_discrepant`, gọi `comment-suggestions` (`200`), ép `QUALITATIVE_ONLY` khi thiếu rubric, chặn điểm vượt `max_points` (`422`).
  * **Phân tích điểm yếu & Gợi ý ôn tập (1/1 PASS):** Chặn thiếu consent (`403`), tạo/xem `learning-analyses` (`201`/`200`) kèm `observed_evidence`, cô lập chéo phiên (`404`).
* **Chrome Extension (`SOA-BTL/extension`: `node --test`):** Đạt **65/65** unit tests (**100% PASS** trong `259ms`).

---

## II. Kiểm thử HTTP thực tế 5 chức năng chính với Gemini API (`http://127.0.0.1:8000`)

Xác minh trực tiếp trên container Docker (`waitress` + PostgreSQL 17/`pgvector` + Gemini `gemini-3.5-flash-lite` & `gemini-embedding-001` 1536 chiều + `LOCAL_DEMO_ENABLED=true`) với header `X-Session-Token: integration-test-token-session-a`:

| Chức năng chính | Endpoint & Method | Kết quả | Tóm tắt phản hồi thực tế |
| --- | --- | --- | --- |
| **1a. Đồng bộ & Tìm kiếm tài liệu Portal** | `POST /api/v1/documents/sync` & `GET /api/v1/documents/search` | **201 / 200 OK** | Lập chỉ mục `INDEXED` (1536 chiều, `course_id=7040`) và tìm ra 3 đoạn khớp nhất tại `Mục 7 - Quy tắc mượn và phí minh họa`. |
| **1b. Hỏi đáp theo tài liệu Portal (RAG)** | `POST /api/v1/chat/sessions` (`COURSE_CONTEXT`) & `POST .../messages` | **201 / 200 OK** | Trả `answer_status: ANSWERED`, `has_external_knowledge: false`, trích dẫn nguyên văn từ `Mục 7` (`4 cuốn`, `14 ngày`). |
| **2. Hỏi đáp tri thức có sẵn của LLM** | `POST /api/v1/chat/sessions` (`GENERAL`) & `POST .../messages` | **201 / 200 OK** | Trả `answer_status: ANSWERED`, `has_external_knowledge: true`, `citations: []`. |
| **3. Review Quiz** | `POST /api/v1/quiz-reviews` & `GET /api/v1/quiz-reviews/{id}` | **201 / 200 OK** | Trả `assessment_status: COMPLETE`, `ai_estimated_total_score: 1.0`, `is_discrepant: true` kèm giải thích chi tiết và `disclaimer`. |
| **4. Tóm tắt tài liệu** | `POST /api/v1/documents/summarize` | **200 OK** | Tóm tắt chủ đề `Quy tắc mượn sách` kèm 3 trích dẫn nguyên văn, lưu `ChatMessage (SUMMARY)` + `ChatCitation` vào PostgreSQL. |
| **5. Lên kế hoạch & tính điểm** | `POST /api/v1/grade-goals/{id}/calculate` | **200 OK** | Tính với Giữa kỳ 40% = `8.5/10`, Cuối kỳ 60% chưa thi: `is_feasible: true`, `required_avg_remaining_score: 8.5`, `max_possible_final_score: 9.4`. |

---

## III. Ảnh chụp bằng chứng kiểm thử

### 1. Kiểm thử tự động trên Terminal (đã lưu)
1. **Danh sách Flask Routes (đủ 22/22 OpenAPI):**
   ![Flask Routes](./01_routes.png)
2. **Kết quả E2E Tests (19 passed trên PostgreSQL/pgvector):**
   ![E2E Pytest Results](./02_e2e_pytest.png)
3. **Kết quả Unit + Integration Tests (745 passed):**
   ![Unit and Integration Pytest Results](./03_unit_integration_pytest.png)
4. **Kết quả Unit Tests Chrome Extension (65 passed):**
   ![Extension Tests Part 1](./04_extension_tests_01.png)
   ![Extension Tests Part 2](./04_extension_tests_02.png)

### 2. Kiểm thử thủ công trên Postman (Import [`ai_student_assistant.postman_collection.json`](../../tests/postman/ai_student_assistant.postman_collection.json))
5. **Chức năng 1a — Tìm kiếm tài liệu (`GET /api/v1/documents/search` — `200 OK`):**
   ![Postman Documents Search](./05_postman_documents_search.png)
6. **Chức năng 1b — Hỏi đáp theo tài liệu Portal RAG (`POST /api/v1/chat/sessions/{id}/messages` — `200 OK`):**
   ![Postman Chat RAG](./06_postman_chat_rag.png)
7. **Chức năng 2 — Hỏi đáp tri thức có sẵn của LLM (`GENERAL` — `200 OK`):**
   ![Postman Chat General](./07_postman_chat_general.png)
8. **Chức năng 3 — Đánh giá Quiz (`POST /api/v1/quiz-reviews` — `201 Created`):**
   ![Postman Quiz Review](./08_postman_quiz_review.png)
9. **Chức năng 4 — Tóm tắt tài liệu (`POST /api/v1/documents/summarize` — `200 OK`):**
   ![Postman Documents Summarize](./09_postman_documents_summarize.png)
10. **Chức năng 5 — Tính toán điểm mục tiêu (`POST /api/v1/grade-goals/{id}/calculate` — `200 OK`):**
    ![Postman Grade Calculate](./10_postman_grade_calculate.png)
