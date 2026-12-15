# Performance / Load Testing (`tests/performance/`)

Bộ kịch bản kiểm thử tải bằng **Locust** cho các API cốt lõi không tiêu tốn quota AI (`client-sessions`, `consents`, `documents`, `grade-goals`, `calculate`, và `token refresh` với Bearer JWT HS256).

## Yêu cầu
- Backend Docker đang chạy tại `http://127.0.0.1:8000` (`docker compose up -d`).
- Đã cài `locust` trong môi trường Python (`pip install locust`).

## Chạy kịch bản chuẩn (Headless)

### Kịch bản 1: Tải thường — 20 concurrent users trong 30 giây
```powershell
.\backend\.venv\Scripts\locust.exe -f tests/performance/locustfile.py --headless `
  --host http://127.0.0.1:8000 -u 20 -r 5 -t 30s
```

### Kịch bản 2: Tải cao — 50 concurrent users trong 30 giây (đo ngưỡng bão hòa Waitress 4 threads)
```powershell
.\backend\.venv\Scripts\locust.exe -f tests/performance/locustfile.py --headless `
  --host http://127.0.0.1:8000 -u 50 -r 10 -t 30s
```

Xem báo cáo phân tích kết quả chi tiết (p50/p95, throughput, error rate & bottleneck) tại [docs/test-results/performance-evidence.md](../../docs/test-results/performance-evidence.md).
