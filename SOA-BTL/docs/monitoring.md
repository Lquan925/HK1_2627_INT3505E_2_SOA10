# Hệ thống Giám sát (Monitoring) & Cơ chế Cảnh báo (Alerting)

Tài liệu mô tả kiến trúc giám sát thời gian thực cho **AI Student Assistant API (SOA10)** với đầy đủ các chỉ số **P50, P90, P95**, **số lượng request đồng thời (Concurrent Requests)**, **tỷ lệ lỗi 4xx/5xx**, **lưu lượng API V1 Deprecated vs V2**, và **cơ chế cảnh báo sự cố** (Prometheus Alertmanager + in-app alert evaluator/webhook).

---

## 1. Thành phần đã triển khai

| Thành phần | Vị trí file | Vai trò |
| --- | --- | --- |
| **Flask Metrics & Alert Evaluator** | `backend/src/student_assistant/shared/monitoring.py` | Thu thập Histogram độ trễ, Gauge request đồng thời, Counter theo `status_class`/`api_version`/deprecated; cung cấp `GET /metrics` (chuẩn Prometheus 0.0.4) và `GET /metrics/summary` (JSON); phát log cảnh báo JSON + gửi Webhook tùy chọn khi vượt ngưỡng. |
| **Docker Compose Monitoring** | `docker-compose.monitoring.yml` | Khởi chạy đồng thời **Prometheus (`:9090`)**, **Alertmanager (`:9093`)**, và **Grafana (`:3000`)**. |
| **Prometheus Config** | `infrastructure/monitoring/prometheus/prometheus.yml` | Scrape `/metrics` mỗi `5s` (hỗ trợ cả `backend:8000` trong Docker và `host.docker.internal:8000` khi chạy local). |
| **Prometheus Alert Rules** | `infrastructure/monitoring/prometheus/alerts.yml` | 4 luật cảnh báo: `HighP95Latency` (> 1s), `High5xxErrorRate` (> 5%), `HighConcurrentRequests` (> 30), `DeprecatedApiTrafficDetected`. |
| **Alertmanager Config** | `infrastructure/monitoring/alertmanager/alertmanager.yml` | Điều phối cảnh báo theo mức độ (`warning` / `critical`) và đẩy Webhook JSON. |
| **Grafana Provisioning & Dashboard** | `infrastructure/monitoring/grafana/dashboards/grafana-dashboard.json` | Tự động nạp datasource Prometheus và Dashboard hiển thị **P50 / P90 / P95**, **Concurrent Requests**, **RPS**, **5xx Error Rate**, **V1 vs V2 / Deprecated**. |

---

## 2. Danh sách Metrics chuẩn Prometheus (`GET /metrics`)

- **`http_request_duration_seconds`** (`histogram`): Các bucket `[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, +Inf]` gắn nhãn `method`, `route`, `status_class`.
  - **P50**: `histogram_quantile(0.50, sum by (le) (rate(http_request_duration_seconds_bucket[1m])))`
  - **P90**: `histogram_quantile(0.90, sum by (le) (rate(http_request_duration_seconds_bucket[1m])))`
  - **P95**: `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket[1m])))`
- **`http_requests_in_progress`** (`gauge`): Số lượng request đồng thời đang xử lý (`before_request` +1, `teardown_request` -1 kể cả khi xảy ra exception).
- **`http_requests_in_progress_peak`** (`gauge`): Số lượng request đồng thời lớn nhất từng ghi nhận.
- **`http_requests_total`** (`counter`): Tổng request theo `method`, `route`, `status_code`, `status_class` (`2xx/4xx/5xx`) và `api_version` (`v1/v2/other`).
- **`api_deprecated_requests_total`** (`counter`): Tổng lượt gọi vào các endpoint `/api/v1` đã đánh dấu deprecated.
- **`monitoring_alerts_active`** (`gauge`): Trạng thái cảnh báo (`1=firing`, `0=ok`) cho `HighP95Latency`, `High5xxErrorRate`, `HighConcurrentRequests`.

Ngoài ra, có thể xem nhanh dạng JSON tại `GET /metrics/summary` (không cần Prometheus).

---

## 3. Cách khởi chạy nhanh

### Cách A: Chạy trọn bộ Backend + PostgreSQL + Prometheus + Alertmanager + Grafana
```powershell
cd c:\SOA\SOA-BTL
docker compose -f compose.yaml -f docker-compose.monitoring.yml up -d --build
```

### Cách B: Chỉ chạy stack Monitoring (khi Backend đã chạy local tại `127.0.0.1:8000`)
```powershell
cd c:\SOA\SOA-BTL
docker compose -f docker-compose.monitoring.yml up -d
```

### Các giao diện truy cập
- **Backend Metrics (Prometheus format):** `http://127.0.0.1:8000/metrics`
- **Backend Metrics (JSON Summary & Active Alerts):** `http://127.0.0.1:8000/metrics/summary`
- **Prometheus UI & Alert Rules:** `http://127.0.0.1:9090/alerts`
- **Alertmanager UI:** `http://127.0.0.1:9093`
- **Grafana Dashboard:** `http://127.0.0.1:3000` (tài khoản mặc định `admin` / `admin123`, Dashboard **AI Student Assistant — API Monitoring & Alerting (SOA10)** được tự động nạp sẵn).

---

## 4. Cấu hình ngưỡng cảnh báo & kích hoạt thử (Test Alerting)

Biến môi trường cấu hình ngưỡng cảnh báo phía backend:
- `ALERT_P95_THRESHOLD_MS` (mặc định `1000` ms)
- `ALERT_ERROR_5XX_RATE_THRESHOLD` (mặc định `0.05` = 5%)
- `ALERT_CONCURRENT_REQUESTS_THRESHOLD` (mặc định `30` request đồng thời)
- `ALERT_MIN_SAMPLES` (mặc định `5` mẫu trước khi đánh giá P95 / 5xx)
- `ALERT_COOLDOWN_SECONDS` (mặc định `60` giây chống spam)
- `ALERT_WEBHOOK_URL` (tùy chọn — dán Webhook URL của Discord/Slack hoặc local receiver)

### Cách demo kích hoạt cảnh báo thật khi chạy Load Test (Locust / k6)
1. Bật stack theo Cách A hoặc Cách B.
2. Chạy kịch bản tải Locust (`tests/performance/locustfile.py`) hoặc k6 (`tests/performance/studymate.k6.js`) với `50–100 VU` để đẩy `http_requests_in_progress` và độ trễ `P95` tăng lên (hoặc tạm hạ `ALERT_P95_THRESHOLD_MS=10` khi demo tại lớp để thấy cảnh báo nổ ngay).
3. Quan sát và chụp bằng chứng tại:
   - Grafana Dashboard (`http://127.0.0.1:3000`): biểu đồ P50/P90/P95 và Concurrent Requests tăng theo tải.
   - Prometheus Alerts (`http://127.0.0.1:9090/alerts`) và Alertmanager (`http://127.0.0.1:9093`): trạng thái chuyển từ `Inactive` → `Pending` → `Firing`.
   - `GET http://127.0.0.1:8000/metrics/summary`: trường `active_alerts` liệt kê chi tiết cảnh báo đang kích hoạt, đồng thời log kiểm toán ghi sự kiện `monitoring_alert_triggered`.
