# Backlog AI Student Assistant

## Tuần 15 · Final Defense và hiệu năng Documents (14/12/2026)

Đối chiếu trên `main` tại `1b9f0f9` cùng các thay đổi đang có trong workspace. Bộ Final Defense gồm 10 slide, dành 7 slide cho Test/Coverage, Performance, Security, Lifecycle, DX/Product, kết luận và đóng góp của năm thành viên. [Bảng phân công](modules.md)

### Bằng chứng kiểm thử trên bản làm việc

Backend đạt **818** test gồm 382 unit, 417 integration và 19 E2E, với 0 lỗi và 0 skip. Lượt chạy dùng Python 3.12.8, SQLite và PostgreSQL 17.12 với pgvector 0.8.7 trong container riêng. Coverage.py 7.6.12 trên `student_assistant` ghi nhận **88,2% dòng** (3.145/3.564) và **74,6% nhánh** (848/1.136). Module Documents đạt 552/651 dòng và 126/194 nhánh. Extension đạt **67/67** trên Node 24.22.1. E2E dùng provider giả lập. Smoke test Gemini thật có trong hồ sơ QA tuần 14. [Kết quả và cấu hình lượt đo](final-defense/evidence.json) · [QA tuần 14](test-results/README.md)

### Chi phí của luồng Documents

| Công đoạn | Hành vi và điểm cần đo |
| --- | --- |
| Trích văn bản và chia đoạn | Sync JSON hoặc PDF/TXT, giới hạn file 8 MiB và văn bản 250.000 ký tự. Chunk tối đa 1.000 ký tự, ưu tiên nguyên đoạn/câu, overlap tối đa 120 ký tự khi vừa. Ranh giới câu, trang và section làm thay đổi số chunk. Đo PDF theo số trang/loại file và so sánh số chunk, tỷ lệ đoạn lặp, Recall@10 và trích dẫn hợp lệ khi thử cấu hình khác. [Trích xuất](../backend/src/student_assistant/modules/documents/extraction.py) · [Chunking](../backend/src/student_assistant/modules/documents/service.py) |
| Embedding và ghi DB | Hồ sơ demo dùng `gemini-embedding-001`, 1.536 chiều. Với `N` chunk, client gửi tuần tự `ceil(N/32)` batch trước các lần retry. Sync trùng `source_revision` và profile chunk/model/chiều bỏ qua embedding, vẫn đọc profile và kiểm tra lại bản ghi khi khóa. Sync thay đổi gọi provider trước giao dịch ghi, rồi commit chunk và `active_index_generation` cùng nhau. Đo riêng thời gian provider, retry, kiểm tra vector, chờ khóa và commit. [Batching](../backend/src/student_assistant/integrations/embeddings.py) · [Sync](../backend/src/student_assistant/modules/documents/service.py) |
| Truy xuất và tóm tắt | Search kiểm tra quyền, tạo một vector truy vấn, kiểm lại scope, rồi xếp hạng chunk thuộc generation hiện hành và cùng model/chiều. `CASE` ưu tiên khớp chuỗi (`score=1`), kết hợp cosine và thứ tự phụ cố định. Phần tính khoảng cách tăng theo số chunk đủ điều kiện nhân số chiều. Tóm tắt theo chủ đề lấy tối đa 24 đoạn và đếm tổng chunk để báo độ phủ. Tóm tắt theo tài liệu đọc toàn bộ chunk trước khi cắt ngữ cảnh 24.000 ký tự. Đo riêng SQL, số hàng lấy về và thời gian LLM. [Xếp hạng SQL](../backend/src/student_assistant/modules/documents/vector_repository.py) · [Tóm tắt](../backend/src/student_assistant/modules/documents/summary.py) |

Một vector pgvector 1.536 chiều dùng `4 × 1.536 + 8 = 6.152 byte`, khoảng **587 MiB cho 100.000 chunk** chỉ tính giá trị vector. Dung lượng thực tính thêm hàng, text, TOAST, index và các generation cũ được giữ để đọc citation. Cột `embedding` hiện là `Vector()` và có thể chứa các số chiều khác nhau. [Schema chunk](../backend/src/student_assistant/modules/documents/models.py) · [Định dạng vector](https://github.com/pgvector/pgvector/blob/v0.8.2/README.md#vector-type)

### Kết quả Kiểm thử Tải thực tế bằng Locust 2.32.6 (22/12/2026)

Số liệu HTTP tự đo cũ (1–4 client) đã được thay thế bằng kết quả đo thực tế xuất trực tiếp từ công cụ **Locust 2.32.6** trên stack Docker thật **Waitress 3.0.2 (`--threads=4`) + PostgreSQL 17/`pgvector 0.8.7` + Stub AI có độ trễ kiểm soát** (`embed 15ms`, `chat 60ms`, `jitter ±10ms`). Luồng tải mô phỏng đầy đủ: tạo phiên Bearer JWT → cấp consent → đồng bộ tài liệu → gọi `documents` V2/V1 (deprecated), `documents/search`, `grade-goals/calculate`, `consents`, `chat` (`RAG` & `GENERAL`) và lịch sử chat V2. [Báo cáo Load Test chi tiết](testing/load-test-report.md) · [Bằng chứng HTML/CSV/JSON](test-results/load/stress_100vu_report.html) · [Kịch bản Locust](../tests/load/locustfile.py)

| Kịch bản Locust | Cấu hình tải | Thời lượng | Tổng Req | Lỗi (%) | RPS | p50 / p90 / p95 (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `normal_10vu` | `full` · 10 VU (2/s) | 59,80s | 632 | 0,00% | 10,63 | 9 / 150 / 160 |
| `high_50vu` | `full` · 50 VU (10/s) | 59,91s | 3.116 | 0,00% | 52,08 | 71 / 210 / 260 |
| `stress_100vu` | `full` · 100 VU (20/s) | 60,65s | 4.273 | 0,00% | 70,54 | 520 / 910 / 1.000 |
| `spike_10_to_100vu` | `full` · 10→100→10 VU | 80,45s | 4.503 | 0,00% | 56,05 | 360 / 720 / 930 |
| `db_only_50vu` | `db_only` · 50 VU (10/s) | 59,83s | 3.058 | 0,00% | 51,18 | 7 / 21 / 66 |

Đo riêng `split_sections` trên văn bản lặp từ fixture đạt p50 **4,51 ms**, p95 **5,22 ms** cho 250.000 ký tự. Văn bản này sinh **346 chunk**, tương đương **11 batch** ở mức 32. Số lượng chịu ảnh hưởng của ranh giới câu và đoạn. Với đường sync có thay đổi, mỗi batch tuần tự cộng thêm thời gian gọi provider. Tập đo trên giữ chi phí parse PDF, mạng provider và retry ngoài số liệu. [Mẫu đo chunking](final-defense/evidence.json)

PoC truy vấn cosine trên bảng tạm có 10.000 vector tổng hợp 1.536 chiều, `k=10`, một kết nối, 60 truy vấn và 8 lượt làm ấm cho mỗi trường hợp. Recall@10 là tỷ lệ giao trung bình so với exact cosine. Scope hẹp mô phỏng bằng lọc B-tree xuống 100 hàng. [Mẫu đo và EXPLAIN](final-defense/evidence.json)

| Truy vấn | p50 / p95 (ms) | Recall@10 | Plan hoặc cấu hình |
| --- | ---: | ---: | --- |
| Exact cosine, 10.000 hàng | 40,9 / 80,2 | Mốc 100% | Sequential scan + sort |
| HNSW, 10.000 hàng | 8,0 / 10,8 | 31,2% | `m=16`, `ef_construction=64`, `ef_search=80` |
| IVFFlat, 10.000 hàng | 7,1 / 8,3 | 33,7% | `lists=16`, `probes=4` |
| Exact cosine, scope 100 hàng | 2,4 / 5,1 | Mốc 100% | B-tree theo scope + sort |
| Điểm lai khi đã tạo HNSW, 10.000 hàng | 59,8 / 64,8 | — | Sequential scan + sort |

Ở scope hẹp, planner dùng B-tree rồi sort cả khi có ANN. Ở scope rộng, hai cấu hình ANN trong PoC giảm p95 nhưng recall còn thấp so với ngưỡng đề xuất 95%. Dạng xếp hạng lai vẫn scan và sort dù có HNSW. HNSW build 16,26 giây và IVFFlat build 0,86 giây trong PoC, dung lượng mỗi index khoảng 78 MiB. Cần lặp trên corpus và truy vấn đủ join/quyền của dự án trước khi chọn cấu hình. [Kết quả PoC](final-defense/evidence.json)

### Đề xuất cho pgvector

1. **Giữ exact cho tập ứng viên nhỏ.** Tận dụng khóa `document_id + index_generation` hiện có và đo bằng `EXPLAIN (ANALYZE, BUFFERS)` trên SQL đủ điều kiện owner, consent, môn và tài liệu. Thử chọn đúng cột cần cho snippet hoặc tóm tắt để giảm dữ liệu ORM tải về. Với tóm tắt toàn tài liệu, giới hạn đọc theo ngân sách ngữ cảnh và giữ số đếm để trả `coverage_note` đúng. [Schema](../backend/src/student_assistant/modules/documents/models.py) · [Đọc chunk](../backend/src/student_assistant/modules/documents/repository.py)
2. **Thử HNSW trên một embedding profile.** Cast `embedding::vector(1536)` trong expression index và dùng `vector_cosine_ops` khớp với toán tử `<=>`. Predicate theo model và `vector_dims(embedding) = 1536` giữ các vector ngoài profile ở đường tìm chính xác. Bắt đầu với `m=16`, `ef_construction=64` và so sánh `ef_search=40/80/160`. Kiểm tra plan của query có tham số qua nhiều lượt thực thi, vì PostgreSQL phải suy ra được điều kiện của partial index. [HNSW và partial index](https://github.com/pgvector/pgvector/blob/v0.8.2/README.md#indexing)
3. **Dùng IVFFlat làm đối chứng.** Thử lần lượt trên cùng tập dữ liệu sau khi đã có dữ liệu đại diện. Bắt đầu với khoảng `rows/1.000` list khi có tối đa 1 triệu hàng và `probes≈√lists`, rồi điều chỉnh theo recall và p95. So sánh cùng HNSW về thời gian build, kích thước index và chi phí ghi khi đổi generation. [IVFFlat](https://github.com/pgvector/pgvector/blob/v0.8.2/README.md#ivfflat)
4. **Tách lấy ứng viên và xếp hạng lai.** Truy vấn hiện tại `ORDER BY relevance_score DESC, distance ASC, ...` có `CASE`. ANN cần nhánh truy vấn `ORDER BY embedding::vector(1536) <=> :query_vector ASC LIMIT :candidate_limit`. Hợp nhất ứng viên cosine với kết quả khớp chữ, rồi áp lại điểm, thứ tự phụ và `score > 0`. Giữ owner, consent, quyền nguồn, generation hiện hành và profile ở cả hai nhánh. Với scope thưa, thử iterative scan và quay về exact khi kết quả thiếu. Kiểm tra citation lịch sử vẫn mở được theo quyền hiện hành sau khi đổi generation. [Điều kiện dùng KNN index](https://github.com/pgvector/pgvector/blob/v0.8.2/README.md#troubleshooting) · [Lọc kết quả và iterative scan](https://github.com/pgvector/pgvector/blob/v0.8.2/README.md#filtering)

Ví dụ DDL đã kiểm tra trên bảng test có vector 1.536 và 2 chiều. `EXPLAIN` xác nhận truy vấn cosine của profile đích có thể dùng index. Nếu được duyệt cho triển khai, dùng revision riêng, chạy `CREATE INDEX CONCURRENTLY` ngoài transaction migration thông thường và chuẩn bị chuyển truy vấn về exact nếu thiếu kết quả hoặc p95 tăng. [Minh chứng DDL](final-defense/evidence.json)

```sql
CREATE INDEX CONCURRENTLY ix_chunks_gemini1536_hnsw
    ON document_chunks USING hnsw ((embedding::vector(1536)) vector_cosine_ops)
    WITH (m = 16, ef_construction = 64)
    WHERE embedding_model = 'gemini-embedding-001' AND vector_dims(embedding) = 1536;
```

### Hạng mục theo dõi

| Mã | Ưu tiên | Hạng mục | Phụ trách | Trạng thái | Tiêu chí nghiệm thu |
| --- | --- | --- | --- | --- | --- |
| T15-DOC-01 | P0 | Hồ sơ Final Defense | Hưng | Có slide và bằng chứng | 10 slide, dẫn được số liệu test/coverage, p50/p95, kiểm tra quyền, lộ trình API, DX và commit minh chứng của từng thành viên. [Bằng chứng](final-defense/evidence.json) · [Bảng phân công](modules.md) |
| T15-DOC-02 | P0 | Kiểm thử tải chuẩn bằng Locust (10/50/100 VU, Spike, DB-only) | Kiên, Hưng, Nam | Đã đo thật bằng Locust 2.32.6 | Xuất báo cáo HTML/CSV/JSON trực tiếp từ Locust trên Waitress + PostgreSQL/pgvector + Stub AI (0% lỗi, 10–100 VU, đỉnh 70,54 RPS). [Báo cáo Load Test](testing/load-test-report.md) · [Bằng chứng](final-defense/evidence.json) |
| T15-DOC-03 | P1 | Đo theo công đoạn với dữ liệu lab đại diện | Hưng, Nam | Cần đo | Đo parse/chunk, embedding từng batch/retry, SQL và commit trên PDF/JSON, phân biệt sync mới và sync trùng. Chạy tập 1k/10k/100k chunk, lọc theo scope hẹp/rộng, cache lạnh/ấm và mức song song 1/4/16. Ghi nhận cả tải kéo dài và provider thật theo quota. |
| T15-DOC-04 | P1 | Giảm dữ liệu đọc khi sync và summarize | Hưng | Đề xuất | Thử fingerprint có phiên bản chunker cho sync trùng và chỉ đọc trường cần thiết khi tóm tắt. Giữ idempotency, lỗi `409` khi tranh chấp generation, nhãn nguồn và cờ tóm tắt một phần. |
| T15-DOC-05 | P1 | So sánh exact, HNSW và IVFFlat | Hưng, Nam, Kiên | Có PoC SQL trên vector tổng hợp | Mục tiêu trên corpus đại diện là Recall@10 ≥ 95%, giữ mọi keyword hit trong top-k baseline và p95 SQL giảm ≥ 30% ở scope rộng. Scope hẹp giữ exact khi nhanh hơn. Kiểm chứng owner/consent/Portal, mixed dimensions, reindex và citation lịch sử trước khi bật ANN. |

## Tuần 14 · Hoàn thiện MVP (02–07/12/2026)

Mốc bàn giao là `main` tại `7aeb123`. Phân công kế thừa [bảng module tuần 13](modules.md) và được đối chiếu với commit của từng thành viên. P0 là việc phục vụ nghiệm thu tuần 14. P1 là phần cần tích hợp hoặc xác minh tiếp. Tiêu chí bám theo mục A–E của yêu cầu *Technical Evaluation – Giai đoạn 1*.

| Mã | Ưu tiên | Hạng mục | Phụ trách | Trạng thái | Tiêu chí nghiệm thu và minh chứng |
| --- | --- | --- | --- | --- | --- |
| T14-01 | P0 | API Quiz Review, Comment Suggestions và Learning Analyses (UC06, UC07, UC10) | Quân triển khai, Nam kiểm thử | Đã tích hợp vào `main` | Tạo/xem review, hạ về `QUALITATIVE_ONLY` khi thiếu rubric, sinh nháp comment không lưu, lưu kết quả phân tích với bằng chứng quan sát và suy luận AI. [c613fe3](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/c613fe3), [kiểm thử](test-results/README.md) |
| T14-02 | P0 | Hoàn thiện tóm tắt tài liệu (UC05) | Quân triển khai adapter, Hưng phụ trách Documents | Đã tích hợp vào `main` | `POST /documents/summarize` trả tóm tắt có trích dẫn và lưu lịch sử `SUMMARY`. Kiểm tra cờ `is_partial_content` cho nguồn thiếu. [c613fe3](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/c613fe3), [phản hồi Postman](test-results/09_postman_documents_summarize.png) |
| T14-03 | P0 | Gemini, RAG và cấu hình demo | Quân | Đã tích hợp vào `main` | Gọi được LLM và embedding, đối chiếu đoạn trích với nguồn, trả `INSUFFICIENT_CONTEXT` khi thiếu căn cứ. Quyền demo được giới hạn theo phiên. [23562c0](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/23562c0), [phản hồi RAG](test-results/06_postman_chat_rag.png) |
| T14-04 | P0 | Extension UET StudyMate và đồng bộ PDF | Quân | Đã tích hợp sidebar cơ bản | Kết nối phiên, đọc trang trong phạm vi người dùng cho phép, chọn PDF rồi đồng bộ, xem trạng thái lập chỉ mục và citation. Có kiểm thử trên fixture trình duyệt. [ae456a7](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/ae456a7), [hướng dẫn Extension](../extension/README.md) |
| T14-05 | P0 | Kiểm thử hồi quy, Postman và bàn giao QA | Nam | Đã tích hợp bằng chứng vào `main` | Ghi nhận 745 unit/integration, 19 E2E và 65 test Extension đạt ở đợt kiểm thử của Nam. Đính kèm kết quả kiểm chứng lại tuần 14, gồm các lỗi phát hiện và lý do bỏ qua PostgreSQL. [5794fc7](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/5794fc7), [báo cáo test](test-results/README.md), [JUnit tuần 14](week-14/evidence/pytest-main-7aeb123.xml) |
| T14-06 | P0 | Kiểm chứng lại Grade Planning (UC08, UC09) | Tấn phụ trách module, Nam phụ trách QA | Đã kiểm chứng mạch tạo/xem/sửa/tính trên `main` | Mục tiêu 8,5/10 với giữa kỳ 8,5 điểm và trọng số 40% cho kết quả cần 8,5 ở cuối kỳ. Trọng số sai trả `422`, thiếu phiên trả `401`, phiên khác trả `404`. Mã của Tấn bàn giao từ tuần 13. [f4f96e5](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/f4f96e5), [minh chứng HTTP](week-14/evidence/http-va-doi-chieu-openapi.json) |
| T14-07 | P0 | Ổn định thứ tự lịch sử Chat/RAG | Quân sửa, Nam xác nhận hồi quy, Hưng đối chiếu citation | Có hai ca SQLite lúc đạt lúc lỗi | Giữ `USER` trước `ASSISTANT` khi thời điểm lưu trùng nhau. Kiểm tra lịch sử, tin cuối và citation sau khi lập lại chỉ mục. Chạy lặp trên SQLite và kiểm tra PostgreSQL. [Kết quả chạy lặp](week-14/evidence/sqlite-kiem-tra-thu-tu-chat.json), [repository Chat](../backend/src/student_assistant/modules/chat/repository.py) |
| T14-08 | P0 | Đồng bộ OpenAPI, ví dụ và README | Nam, Quân và Kiên | 22/22 thao tác khai báo khớp route. Còn phần mở rộng | Bổ sung contract cho `GET /quiz-reviews`, `GET /learning-analyses` và `413` khi sync file quá lớn. Cập nhật trạng thái MVP, cấu hình, lệnh migration/seed/test trong README. Gộp lại YAML sau khi duyệt thay đổi. [OpenAPI tuần 14](week-14/openapi-tuan-14.yaml), [đối chiếu](week-14/evidence/http-va-doi-chieu-openapi.json) |
| T14-09 | P0 | Chuẩn bị môi trường và demo có thể chạy lại | Quân điều phối, Kiên môi trường, Tấn kịch bản điểm, Nam kiểm thử | Có Compose, seed, Swagger và kịch bản. Cần diễn tập trên bản chốt | Áp migration, nạp dữ liệu mẫu, chạy test có PostgreSQL/pgvector và trình diễn một request thành công, một request lỗi. Dùng Grade Planning với dữ liệu nhập tay nếu Gemini hoặc Portal gián đoạn. [Kịch bản và lệnh chạy](week-14/README.md#demo-grade-planning) |
| T14-10 | P0 | Slide và hồ sơ nghiệm thu | Hưng và Nam chuẩn bị, Quân duyệt | Có backlog, báo cáo Word, OpenAPI và minh chứng. Slide chờ hoàn thiện | Chuẩn bị 7–10 slide về luồng MVP, kiến trúc, lý do thiết kế `POST /grade-goals/{goal_id}/calculate`, kết quả test, lỗi đang mở và demo. Cả nhóm chuẩn bị giải thích endpoint thuộc phạm vi mình. [Hồ sơ tuần 14](week-14/README.md) |
| T14-11 | P1 | Chia đoạn theo câu và đoạn văn | Hưng triển khai, Quân review | Có trên `Hung_branch`, 16 test Documents đạt | Review giới hạn độ dài, overlap và nhãn nguồn. Thử đồng bộ dữ liệu mẫu trên PostgreSQL và xác nhận citation cũ vẫn đọc được trước khi merge. [0bd9c76](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/0bd9c76), [JUnit Documents](week-14/evidence/pytest-hung-0bd9c76.xml) |
| T14-12 | P1 | JWT Bearer cho phiên client | Kiên triển khai, Nam kiểm thử, Quân review | Có trên `origin/Kien_branch`. 15 test JWT đạt, 21 test API PostgreSQL chờ môi trường chạy lại | Xác nhận cấp JWT ngắn hạn, duy trì `X-Session-Token`, thu hồi phiên chặn cả hai loại token. Gộp OpenAPI và kiểm tra Swagger sau tích hợp. [11f09d9](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/11f09d9), [JUnit Auth](week-14/evidence/pytest-kien-11f09d9.xml) |
| T14-13 | P1 | Bố cục sidebar và nội dung tiếng Việt | Nam triển khai, Quân review | Có trên `origin/frontend/extension-layout` | Rà soát giao diện điểm, quiz và ôn tập. Chạy lại `node --test` và thử Sidebar trên Chrome/Edge sau tích hợp. [97c35a4](https://github.com/Lquan925/HK1_2627_INT3505E_2_SOA10/commit/97c35a4) |
| T14-14 | P1 | Xác minh quyền Portal trên môi trường thực | Quân, Kiên phối hợp | Chờ điều kiện tích hợp Portal thật | Có verifier `PORTAL_ACCESS` kiểm tra quyền môn/nguồn và xác minh luồng trên tài khoản được phép dùng. Chạy thử tài liệu chia sẻ, PDF chuyển hướng và trường hợp bị từ chối. [Phụ thuộc Portal](../extension/README.md#đọc-trang-portal-và-chọn-pdf) |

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
