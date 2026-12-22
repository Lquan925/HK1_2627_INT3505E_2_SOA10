# Báo cáo Kiểm thử Tải thực tế bằng Locust (`SOA-BTL`)

- **Công cụ chuẩn:** Locust `2.32.6` (`locustio/locust:2.32.6`), xuất trực tiếp HTML report, CSV thống kê, CSV time-series và JSON tổng hợp.
- **Ngày đo thực tế:** `2026-12-22` (UTC `13:19–13:25`).
- **Môi trường hệ thống thật:**
  - **WSGI Server:** Flask + Waitress `3.0.2` (`--threads=4`, container `student-assistant-backend`, Python `3.13-slim-bookworm`).
  - **Cơ sở dữ liệu:** PostgreSQL `17` + `pgvector 0.8.7` (`pgvector/pgvector:0.8.7-pg17-bookworm`), đầy đủ migration Alembic và Audit Logging (`AUDIT_LOG_ENABLED=true`).
  - **AI Provider giả lập có độ trễ kiểm soát:** [stub_ai_server.py](../../tests/load/stub_ai_server.py) nói đúng giao thức Ollama REST (`POST /api/embed`, `POST /api/chat`) không sửa mã nguồn production (`STUB_EMBED_LATENCY_MS=15`, `STUB_CHAT_LATENCY_MS=60`, `STUB_JITTER_MS=10`).
- **Mã nguồn kịch bản & hướng dẫn chạy 1 lệnh:** [locustfile.py](../../tests/load/locustfile.py) · [compose.load-test.yaml](../../compose.load-test.yaml) · [run_load_tests.sh](../../tests/load/run_load_tests.sh) · [run_load_tests.ps1](../../tests/load/run_load_tests.ps1) · [tests/load/README.md](../../tests/load/README.md)

---

## 1. Cách tái lập toàn bộ phép đo bằng 1 lệnh

Từ thư mục `SOA-BTL/`:

```bash
# Chạy đủ 4 kịch bản luồng đầy đủ (10 VU, 50 VU, 100 VU, Spike 10->100->10 VU)
./tests/load/run_load_tests.sh all

# Chạy thêm kịch bản API thuần DB (50 VU, không gọi AI)
./tests/load/run_load_tests.sh db-only
```

---

## 2. Kết quả Tổng hợp 5 Kịch bản (Xuất trực tiếp từ Locust)

| Kịch bản | Profile / Cấu hình tải | Thời lượng thực tế | Tổng Req | Lỗi (%) | RPS | Avg (ms) | P50 (ms) | P90 (ms) | P95 (ms) | P99 (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Tải thường (`normal_10vu`)** | `full` · 10 VU · spawn 2/s | `59.80s` | `632` | `0` (`0.00%`) | `10.63` | `40.05` | `9` | `150` | `160` | `170` |
| **Tải cao (`high_50vu`)** | `full` · 50 VU · spawn 10/s | `59.91s` | `3,116` | `0` (`0.00%`) | `52.08` | `87.92` | `71` | `210` | `260` | `370` |
| **Stress Test (`stress_100vu`)** | `full` · 100 VU · spawn 20/s | `60.65s` | `4,273` | `0` (`0.00%`) | `70.54` | `579.23` | `520` | `910` | `1,000` | `1,200` |
| **Spike Test (`spike_10_to_100vu`)** | `full` · `10→100→10 VU` (`SpikeLoadShape`) | `80.45s` | `4,503` | `0` (`0.00%`) | `56.05` | `415.67` | `360` | `720` | `930` | `1,300` |
| **API thuần DB (`db_only_50vu`)** | `db_only` · 50 VU · spawn 10/s | `59.83s` | `3,058` | `0` (`0.00%`) | `51.18` | `13.39` | `7` | `21` | `66` | `99` |

---

## 3. Phân tích Chi tiết theo Nhóm Endpoint

### 3.1. Độ trễ P50 / P95 (ms) theo từng endpoint chính trên 3 mức tải `full`

| Endpoint | `normal_10vu` (P50 / P95) | `high_50vu` (P50 / P95) | `stress_100vu` (P50 / P95) | Lỗi |
| --- | :---: | :---: | :---: | :---: |
| `GET /api/v2/documents` *(pagination V2, Bearer)* | `7 / 12` | `11 / 170` | `500 / 880` | `0%` |
| `GET /api/v1/documents` *(deprecated RFC 8594)* | `6 / 11` | `9 / 120` | `450 / 840` | `0%` |
| `GET /api/v1/documents/search` *(pgvector cosine)* | `69 / 82` | `90 / 230` | `570 / 970` | `0%` |
| `POST /api/v1/grade-goals/{id}/calculate` | `5 / 8` | `9 / 150` | `460 / 890` | `0%` |
| `GET /api/v1/consents` | `6 / 9` | `10 / 170` | `480 / 860` | `0%` |
| `POST /api/v1/chat/sessions/{id}/messages` `[RAG]` | `160 / 170` | `200 / 360` | `690 / 1,100` | `0%` |
| `POST /api/v1/chat/sessions/{id}/messages` `[GENERAL]` | `97 / 120` | `130 / 260` | `580 / 990` | `0%` |
| `GET /api/v2/chat/sessions/{id}/messages` | `12 / 19` | `21 / 190` | `480 / 850` | `0%` |

### 3.2. Kịch bản đối chứng thuần PostgreSQL (`db_only_50vu`, không gọi AI)

| Endpoint | Req | RPS | P50 (ms) | P90 (ms) | P95 (ms) | P99 (ms) | Lỗi |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `POST /api/v1/grade-goals/{id}/calculate` | `704` | `11.78` | `5` | `9` | `13` | `63` | `0%` |
| `GET /api/v2/documents` | `689` | `11.53` | `7` | `11` | `16` | `62` | `0%` |
| `GET /api/v1/consents` | `501` | `8.39` | `6` | `10` | `15` | `64` | `0%` |
| `PUT /api/v1/consents` | `345` | `5.77` | `10` | `19` | `37` | `94` | `0%` |
| `GET /api/v2/chat/sessions` | `311` | `5.21` | `7` | `10` | `15` | `59` | `0%` |
| `GET /api/v1/documents` `[deprecated]` | `308` | `5.16` | `6` | `10` | `15` | `69` | `0%` |

---

## 4. Nhận xét Hiệu năng & Lỗi Production phát hiện được

1. **Tách bạch nút thắt cổ chai giữa DB và AI:** Ở mức **50 VU**, toàn bộ API thuần PostgreSQL (`db_only_50vu`) đạt **P50 = 7 ms, P95 = 66 ms** tại `51.18 RPS`. Khi thêm luồng Embedding + RAG/Chat (`high_50vu`), P95 tăng lên **260 ms** do lời gọi HTTP đồng bộ sang AI giữ worker thread của Waitress.
2. **Ngưỡng bão hòa của Waitress `--threads=4`:** Tại **100 VU (`stress_100vu`)**, hệ thống vẫn duy trì **0.00% lỗi**, thông lượng đạt đỉnh **~70.54 RPS**, nhưng hàng đợi request đẩy **P95 lên 1,000 ms** (chạm ngưỡng cảnh báo `P95 > 1s`). Khi chịu xung đột biến (`spike_10_to_100vu`), hệ thống hấp thụ trọn 4,503 request với `0%` lỗi (`P95 = 930 ms`) và hồi phục bình thường khi tải hạ về 10 VU.
3. **Phát hiện lỗi HTTP 500 trên Waitress thật (đã khắc phục):** Ở lần chạy kiểm chứng đầu tiên, `GET /api/v1/documents` trả `HTTP 500` trên Waitress do header `Warning` trong `shared/deprecation.py` chứa ký tự tiếng Việt có dấu (`UnicodeEncodeError: 'latin-1'` theo chuẩn WSGI PEP 3333 / RFC 9110 — lỗi mà `test_client()` của pytest không phát hiện). Sau khi chuẩn hóa chuỗi `Warning` sang ASCII, toàn bộ 12 unit/integration test deprecation và cả 5 kịch bản Locust đạt **0% lỗi**.

---

## 5. Tệp Bằng chứng Thô xuất trực tiếp từ Locust

Tất cả tệp báo cáo HTML (có biểu đồ RPS, Response Time P50/P95, VU và Failures), CSV và JSON nằm trong `SOA-BTL/docs/test-results/load/`:

| Kịch bản | Báo cáo HTML (biểu đồ) | JSON tổng hợp | CSV thống kê | CSV chuỗi thời gian |
| --- | --- | --- | --- | --- |
| `normal_10vu` | [normal_10vu_report.html](../test-results/load/normal_10vu_report.html) | [normal_10vu_summary.json](../test-results/load/normal_10vu_summary.json) | [normal_10vu_stats.csv](../test-results/load/normal_10vu_stats.csv) | [normal_10vu_stats_history.csv](../test-results/load/normal_10vu_stats_history.csv) |
| `high_50vu` | [high_50vu_report.html](../test-results/load/high_50vu_report.html) | [high_50vu_summary.json](../test-results/load/high_50vu_summary.json) | [high_50vu_stats.csv](../test-results/load/high_50vu_stats.csv) | [high_50vu_stats_history.csv](../test-results/load/high_50vu_stats_history.csv) |
| `stress_100vu` | [stress_100vu_report.html](../test-results/load/stress_100vu_report.html) | [stress_100vu_summary.json](../test-results/load/stress_100vu_summary.json) | [stress_100vu_stats.csv](../test-results/load/stress_100vu_stats.csv) | [stress_100vu_stats_history.csv](../test-results/load/stress_100vu_stats_history.csv) |
| `spike_10_to_100vu` | [spike_10_to_100vu_report.html](../test-results/load/spike_10_to_100vu_report.html) | [spike_10_to_100vu_summary.json](../test-results/load/spike_10_to_100vu_summary.json) | [spike_10_to_100vu_stats.csv](../test-results/load/spike_10_to_100vu_stats.csv) | [spike_10_to_100vu_stats_history.csv](../test-results/load/spike_10_to_100vu_stats_history.csv) |
| `db_only_50vu` | [db_only_50vu_report.html](../test-results/load/db_only_50vu_report.html) | [db_only_50vu_summary.json](../test-results/load/db_only_50vu_summary.json) | [db_only_50vu_stats.csv](../test-results/load/db_only_50vu_stats.csv) | [db_only_50vu_stats_history.csv](../test-results/load/db_only_50vu_stats_history.csv) |
