"""Thu thập chỉ số giám sát chuẩn Prometheus (/metrics) và cảnh báo sự cố cho Flask API.

Triển khai bằng thư viện chuẩn Python (thread-safe với ``threading.Lock``) để
tương thích ngay với môi trường Waitress đa luồng mà không cần thêm phụ thuộc ngoài:

- ``http_request_duration_seconds`` (Histogram): đo độ trễ theo bucket chuẩn để
  Prometheus tính chính xác **P50, P90, P95** qua ``histogram_quantile``.
- ``http_requests_in_progress`` (Gauge): số lượng **request đồng thời** đang xử lý
  (tăng ở ``before_request``, luôn giảm ở ``teardown_request`` kể cả khi lỗi).
- ``http_requests_total`` (Counter): tổng số request theo ``method``, ``route``,
  ``status_code``, ``status_class`` và ``api_version`` (``v1`` / ``v2`` / ``other``).
- ``api_deprecated_requests_total`` (Counter): số lượt gọi endpoint V1 đã deprecated.
- ``monitoring_alerts_active`` (Gauge): trạng thái cảnh báo theo ngưỡng cấu hình
  (P95 latency, tỷ lệ lỗi 5xx, số request đồng thời).
"""

from collections import deque
from datetime import datetime, timezone
import json
import logging
import math
from threading import Lock, Thread
import time
import urllib.request

from flask import Blueprint, Flask, Response, current_app, g, jsonify, request

from ..logging import AUDIT_LOGGER_NAME, sanitize_log_field

PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

# Các mốc bucket (giây) tương thích chuẩn Prometheus client mặc định.
DEFAULT_LATENCY_BUCKETS: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
)

# Cửa sổ trượt mẫu độ trễ (giây) để phục vụ endpoint JSON /metrics/summary và
# đánh giá cảnh báo nội bộ nhanh mà không tốn bộ nhớ vô hạn.
DEFAULT_WINDOW_MAX_SAMPLES = 2000

_EXCLUDED_PATHS = ("/metrics", "/metrics/summary")


def _escape_label_value(value: str) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace('"', '\\"')
    )


def _format_labels(labels: dict[str, str]) -> str:
    if not labels:
        return ""
    parts = [f'{key}="{_escape_label_value(val)}"' for key, val in labels.items()]
    return "{" + ",".join(parts) + "}"


def _detect_api_version(path: str) -> str:
    if path.startswith("/api/v1/") or path == "/api/v1":
        return "v1"
    if path.startswith("/api/v2/") or path == "/api/v2":
        return "v2"
    return "other"


def _normalize_route() -> str:
    if request.url_rule is not None:
        return request.url_rule.rule
    return "unmatched"


def _compute_percentile(sorted_values: list[float], percentile: float) -> float:
    """Tính phân vị (0..100) bằng nội suy tuyến tính trên mảng đã sắp xếp."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (percentile / 100.0) * (len(sorted_values) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return sorted_values[low]
    fraction = rank - low
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * fraction


class MetricsCollector:
    """Bộ thu thập chỉ số thread-safe (Histogram, Gauge, Counter) và đánh giá cảnh báo."""

    def __init__(
        self,
        *,
        buckets: tuple[float, ...] = DEFAULT_LATENCY_BUCKETS,
        window_size: int = DEFAULT_WINDOW_MAX_SAMPLES,
    ) -> None:
        self._buckets = tuple(sorted(buckets))
        self._window_size = max(int(window_size), 50)
        self._lock = Lock()
        self.reset()

    def reset(self) -> None:
        """Đặt lại toàn bộ bộ đếm (dùng cho unit test hoặc reset vận hành)."""
        with self._lock:
            self._in_progress: int = 0
            self._peak_in_progress: int = 0
            self._started_at: float = time.time()
            # key = (method, route, status_code, status_class, api_version) -> count
            self._request_counts: dict[tuple[str, str, str, str, str], int] = {}
            # key = (method, route, status_class) -> {"buckets": [...], "sum": float, "count": int}
            self._histograms: dict[tuple[str, str, str], dict] = {}
            # key = (method, route, successor) -> count
            self._deprecated_counts: dict[tuple[str, str, str], int] = {}
            # mẫu gần đây phục vụ tính nhanh P50/P90/P95 và tỷ lệ lỗi 5xx
            self._recent_latencies_ms: deque[float] = deque(maxlen=self._window_size)
            self._recent_is_5xx: deque[bool] = deque(maxlen=self._window_size)
            # trạng thái cảnh báo gần nhất để chống spam log
            self._last_alert_fired: dict[str, float] = {}

    def on_request_start(self) -> None:
        with self._lock:
            self._in_progress += 1
            if self._in_progress > self._peak_in_progress:
                self._peak_in_progress = self._in_progress

    def on_request_end(self) -> None:
        with self._lock:
            if self._in_progress > 0:
                self._in_progress -= 1

    def observe_request(
        self,
        *,
        method: str,
        route: str,
        status_code: int,
        duration_seconds: float,
        api_version: str,
    ) -> None:
        duration = max(float(duration_seconds), 0.0)
        status_str = str(int(status_code))
        status_class = f"{int(status_code) // 100}xx"
        counter_key = (method, route, status_str, status_class, api_version)
        hist_key = (method, route, status_class)

        with self._lock:
            self._request_counts[counter_key] = self._request_counts.get(counter_key, 0) + 1
            hist = self._histograms.get(hist_key)
            if hist is None:
                hist = {
                    "buckets": [0] * (len(self._buckets) + 1),
                    "sum": 0.0,
                    "count": 0,
                }
                self._histograms[hist_key] = hist
            for idx, upper_bound in enumerate(self._buckets):
                if duration <= upper_bound:
                    hist["buckets"][idx] += 1
            # +Inf bucket luôn tăng
            hist["buckets"][-1] += 1
            hist["sum"] += duration
            hist["count"] += 1

            self._recent_latencies_ms.append(duration * 1000.0)
            self._recent_is_5xx.append(500 <= int(status_code) <= 599)

    def observe_deprecated(self, *, method: str, route: str, successor: str) -> None:
        key = (method, route, successor)
        with self._lock:
            self._deprecated_counts[key] = self._deprecated_counts.get(key, 0) + 1

    def evaluate_alerts(
        self,
        *,
        p95_threshold_ms: float,
        error_5xx_rate_threshold: float,
        concurrent_threshold: int,
        min_samples: int = 5,
    ) -> list[dict]:
        """Đánh giá các quy tắc cảnh báo hiện tại dựa trên số liệu thực tế."""
        snapshot = self.summary_snapshot(
            p95_threshold_ms=p95_threshold_ms,
            error_5xx_rate_threshold=error_5xx_rate_threshold,
            concurrent_threshold=concurrent_threshold,
            min_samples=min_samples,
            include_alerts=False,
        )
        alerts: list[dict] = []
        sample_count = snapshot["window_sample_count"]

        if sample_count >= min_samples and snapshot["latency_ms"]["p95"] > p95_threshold_ms:
            alerts.append(
                {
                    "alertname": "HighP95Latency",
                    "severity": "warning",
                    "value": snapshot["latency_ms"]["p95"],
                    "threshold": p95_threshold_ms,
                    "unit": "ms",
                    "summary": (
                        f"Độ trễ P95 ({snapshot['latency_ms']['p95']} ms) "
                        f"vượt ngưỡng {p95_threshold_ms} ms."
                    ),
                }
            )

        if (
            sample_count >= min_samples
            and snapshot["error_5xx_rate"] > error_5xx_rate_threshold
        ):
            alerts.append(
                {
                    "alertname": "High5xxErrorRate",
                    "severity": "critical",
                    "value": snapshot["error_5xx_rate"],
                    "threshold": error_5xx_rate_threshold,
                    "unit": "ratio",
                    "summary": (
                        f"Tỷ lệ lỗi 5xx ({snapshot['error_5xx_rate'] * 100:.2f}%) "
                        f"vượt ngưỡng {error_5xx_rate_threshold * 100:.2f}%."
                    ),
                }
            )

        if snapshot["concurrent_requests"] > concurrent_threshold:
            alerts.append(
                {
                    "alertname": "HighConcurrentRequests",
                    "severity": "warning",
                    "value": snapshot["concurrent_requests"],
                    "threshold": concurrent_threshold,
                    "unit": "requests",
                    "summary": (
                        f"Số request đồng thời ({snapshot['concurrent_requests']}) "
                        f"vượt ngưỡng {concurrent_threshold}."
                    ),
                }
            )

        return alerts

    def should_emit_alert(self, alertname: str, cooldown_seconds: float, now: float | None = None) -> bool:
        ts = time.monotonic() if now is None else now
        with self._lock:
            last = self._last_alert_fired.get(alertname)
            if last is not None and (ts - last) < cooldown_seconds:
                return False
            self._last_alert_fired[alertname] = ts
            return True

    def summary_snapshot(
        self,
        *,
        p95_threshold_ms: float = 1000.0,
        error_5xx_rate_threshold: float = 0.05,
        concurrent_threshold: int = 30,
        min_samples: int = 5,
        include_alerts: bool = True,
    ) -> dict:
        """Trả bản tóm tắt JSON (P50/P90/P95, concurrent requests, status counts, alerts)."""
        with self._lock:
            latencies = sorted(self._recent_latencies_ms)
            recent_5xx = list(self._recent_is_5xx)
            in_progress = self._in_progress
            peak_in_progress = self._peak_in_progress
            request_counts = dict(self._request_counts)
            deprecated_total = sum(self._deprecated_counts.values())
            uptime_seconds = max(time.time() - self._started_at, 0.0)

        by_status_class: dict[str, int] = {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0}
        by_api_version: dict[str, int] = {"v1": 0, "v2": 0, "other": 0}
        total_requests = 0
        for (_method, _route, _code, status_class, api_version), count in request_counts.items():
            total_requests += count
            by_status_class[status_class] = by_status_class.get(status_class, 0) + count
            by_api_version[api_version] = by_api_version.get(api_version, 0) + count

        window_n = len(recent_5xx)
        error_5xx_rate = (sum(1 for flag in recent_5xx if flag) / window_n) if window_n else 0.0

        result = {
            "uptime_seconds": round(uptime_seconds, 2),
            "total_requests": total_requests,
            "window_sample_count": window_n,
            "concurrent_requests": in_progress,
            "peak_concurrent_requests": peak_in_progress,
            "latency_ms": {
                "p50": round(_compute_percentile(latencies, 50), 2),
                "p90": round(_compute_percentile(latencies, 90), 2),
                "p95": round(_compute_percentile(latencies, 95), 2),
            },
            "status_counts": by_status_class,
            "api_version_counts": by_api_version,
            "error_5xx_rate": round(error_5xx_rate, 4),
            "deprecated_requests_total": deprecated_total,
        }
        if include_alerts:
            result["active_alerts"] = self.evaluate_alerts(
                p95_threshold_ms=p95_threshold_ms,
                error_5xx_rate_threshold=error_5xx_rate_threshold,
                concurrent_threshold=concurrent_threshold,
                min_samples=min_samples,
            )
        return result

    def render_prometheus(
        self,
        *,
        p95_threshold_ms: float = 1000.0,
        error_5xx_rate_threshold: float = 0.05,
        concurrent_threshold: int = 30,
        min_samples: int = 5,
    ) -> str:
        """Xuất toàn bộ metrics theo chuẩn Prometheus Text Exposition Format 0.0.4."""
        active_alerts = self.evaluate_alerts(
            p95_threshold_ms=p95_threshold_ms,
            error_5xx_rate_threshold=error_5xx_rate_threshold,
            concurrent_threshold=concurrent_threshold,
            min_samples=min_samples,
        )
        active_alert_names = {item["alertname"] for item in active_alerts}

        with self._lock:
            in_progress = self._in_progress
            peak_in_progress = self._peak_in_progress
            request_counts = sorted(self._request_counts.items())
            histograms = sorted(self._histograms.items())
            deprecated_counts = sorted(self._deprecated_counts.items())

        lines: list[str] = [
            "# HELP http_requests_in_progress Current number of concurrent HTTP requests being processed.",
            "# TYPE http_requests_in_progress gauge",
            f"http_requests_in_progress {in_progress}",
            "# HELP http_requests_in_progress_peak Peak number of concurrent HTTP requests observed.",
            "# TYPE http_requests_in_progress_peak gauge",
            f"http_requests_in_progress_peak {peak_in_progress}",
            "# HELP http_requests_total Total number of HTTP requests processed.",
            "# TYPE http_requests_total counter",
        ]

        for (method, route, status_code, status_class, api_version), count in request_counts:
            labels = _format_labels(
                {
                    "method": method,
                    "route": route,
                    "status_code": status_code,
                    "status_class": status_class,
                    "api_version": api_version,
                }
            )
            lines.append(f"http_requests_total{labels} {count}")

        lines.extend(
            [
                "# HELP http_request_duration_seconds HTTP request latency histogram in seconds.",
                "# TYPE http_request_duration_seconds histogram",
            ]
        )
        for (method, route, status_class), hist in histograms:
            for idx, upper_bound in enumerate(self._buckets):
                b_labels = _format_labels(
                    {
                        "method": method,
                        "route": route,
                        "status_class": status_class,
                        "le": f"{upper_bound:g}",
                    }
                )
                lines.append(f"http_request_duration_seconds_bucket{b_labels} {hist['buckets'][idx]}")
            inf_labels = _format_labels(
                {
                    "method": method,
                    "route": route,
                    "status_class": status_class,
                    "le": "+Inf",
                }
            )
            lines.append(f"http_request_duration_seconds_bucket{inf_labels} {hist['buckets'][-1]}")
            base_labels = _format_labels(
                {
                    "method": method,
                    "route": route,
                    "status_class": status_class,
                }
            )
            lines.append(f"http_request_duration_seconds_sum{base_labels} {hist['sum']:.6f}")
            lines.append(f"http_request_duration_seconds_count{base_labels} {hist['count']}")

        lines.extend(
            [
                "# HELP api_deprecated_requests_total Total requests hitting deprecated API v1 endpoints.",
                "# TYPE api_deprecated_requests_total counter",
            ]
        )
        for (method, route, successor), count in deprecated_counts:
            d_labels = _format_labels(
                {"method": method, "route": route, "successor": successor}
            )
            lines.append(f"api_deprecated_requests_total{d_labels} {count}")

        lines.extend(
            [
                "# HELP monitoring_alerts_active Active alert state (1=firing, 0=ok) evaluated by backend.",
                "# TYPE monitoring_alerts_active gauge",
            ]
        )
        for name in ("HighP95Latency", "High5xxErrorRate", "HighConcurrentRequests"):
            state = 1 if name in active_alert_names else 0
            lines.append(f'monitoring_alerts_active{{alertname="{name}"}} {state}')

        return "\n".join(lines) + "\n"


def _send_webhook_async(webhook_url: str, payload: dict) -> None:
    """Gửi cảnh báo bất đồng bộ tới Webhook (Discord/Slack/Alertmanager) không chặn request."""

    def _post():
        try:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                webhook_url,
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3):
                pass
        except Exception:
            logging.getLogger(AUDIT_LOGGER_NAME).warning(
                json.dumps(
                    {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "event": "monitoring_alert_webhook_failed",
                    },
                    separators=(",", ":"),
                )
            )

    Thread(target=_post, daemon=True).start()


def _alert_thresholds_from_app(app: Flask) -> dict:
    return {
        "p95_threshold_ms": float(app.config.get("ALERT_P95_THRESHOLD_MS") or 1000.0),
        "error_5xx_rate_threshold": float(
            app.config.get("ALERT_ERROR_5XX_RATE_THRESHOLD") or 0.05
        ),
        "concurrent_threshold": int(app.config.get("ALERT_CONCURRENT_REQUESTS_THRESHOLD") or 30),
        "min_samples": int(app.config.get("ALERT_MIN_SAMPLES") or 5),
    }


def record_deprecated_api_hit(method: str, route: str, successor: str) -> None:
    """Ghi nhận lượt gọi endpoint deprecated vào collector của app hiện tại (nếu đã bật)."""
    collector: MetricsCollector | None = current_app.extensions.get("metrics_collector")
    if collector is not None:
        collector.observe_deprecated(method=method, route=route, successor=successor)


def register_monitoring(app: Flask) -> MetricsCollector:
    """Đăng ký middleware đo P50/P90/P95, concurrent requests, cảnh báo và route /metrics."""
    collector = MetricsCollector()
    app.extensions["metrics_collector"] = collector

    @app.before_request
    def _monitoring_before_request():
        if request.path in _EXCLUDED_PATHS:
            g._monitoring_tracked = False
            return
        g._monitoring_tracked = True
        g._monitoring_started_monotonic = time.monotonic()
        collector.on_request_start()

    @app.after_request
    def _monitoring_after_request(response):
        if not getattr(g, "_monitoring_tracked", False):
            return response

        started = getattr(g, "_monitoring_started_monotonic", None)
        duration_seconds = (time.monotonic() - started) if started is not None else 0.0
        collector.observe_request(
            method=request.method.upper(),
            route=_normalize_route(),
            status_code=response.status_code,
            duration_seconds=duration_seconds,
            api_version=_detect_api_version(request.path),
        )

        # Kiểm tra ngưỡng cảnh báo sự cố (P95, 5xx rate, concurrent requests)
        thresholds = _alert_thresholds_from_app(current_app)
        active_alerts = collector.evaluate_alerts(**thresholds)
        cooldown = float(current_app.config.get("ALERT_COOLDOWN_SECONDS") or 60.0)
        webhook_url = (current_app.config.get("ALERT_WEBHOOK_URL") or "").strip()

        for alert in active_alerts:
            if collector.should_emit_alert(alert["alertname"], cooldown):
                alert_event = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "event": "monitoring_alert_triggered",
                    "request_id": sanitize_log_field(
                        getattr(g, "request_id", "-"), max_length=64
                    ),
                    **alert,
                }
                logging.getLogger(AUDIT_LOGGER_NAME).error(
                    json.dumps(alert_event, ensure_ascii=False, separators=(",", ":"))
                )
                if webhook_url:
                    _send_webhook_async(
                        webhook_url,
                        {
                            "content": f"[ALERT][{alert['severity'].upper()}] {alert['alertname']}: {alert['summary']}",
                            "alert": alert_event,
                        },
                    )
        return response

    @app.teardown_request
    def _monitoring_teardown_request(_exc):
        if getattr(g, "_monitoring_tracked", False):
            g._monitoring_tracked = False
            collector.on_request_end()

    metrics_bp = Blueprint("monitoring", __name__)

    @metrics_bp.get("/metrics")
    def prometheus_metrics():
        thresholds = _alert_thresholds_from_app(current_app)
        body = collector.render_prometheus(**thresholds)
        return Response(body, status=200, content_type=PROMETHEUS_CONTENT_TYPE)

    @metrics_bp.get("/metrics/summary")
    def metrics_summary():
        thresholds = _alert_thresholds_from_app(current_app)
        return jsonify(collector.summary_snapshot(**thresholds)), 200

    app.register_blueprint(metrics_bp)
    return collector
