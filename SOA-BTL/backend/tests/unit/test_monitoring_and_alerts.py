"""Unit & contract tests cho hệ thống Monitoring (/metrics, P50/P90/P95, concurrent, alerts)."""

import json
import logging
from pathlib import Path
from threading import Event, Thread

import pytest
import yaml

from student_assistant import create_app
from student_assistant.logging import AUDIT_LOGGER_NAME
from student_assistant.shared.monitoring import MetricsCollector, PROMETHEUS_CONTENT_TYPE

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def monitored_app():
    return create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "JWT_SECRET": "monitoring-test-jwt-secret-0123456789abcdef",
            "LOCAL_DEMO_ENABLED": False,
            "ALERT_P95_THRESHOLD_MS": 1000.0,
            "ALERT_ERROR_5XX_RATE_THRESHOLD": 0.05,
            "ALERT_CONCURRENT_REQUESTS_THRESHOLD": 30,
            "ALERT_MIN_SAMPLES": 5,
            "ALERT_COOLDOWN_SECONDS": 60,
        }
    )


def test_metrics_collector_percentiles_and_prometheus_histogram():
    collector = MetricsCollector()
    # 10 mẫu đều từ 10ms đến 100ms
    for ms in (10, 20, 30, 40, 50, 60, 70, 80, 90, 100):
        collector.observe_request(
            method="GET",
            route="/api/v2/documents",
            status_code=200,
            duration_seconds=ms / 1000.0,
            api_version="v2",
        )

    summary = collector.summary_snapshot()
    assert summary["total_requests"] == 10
    assert summary["status_counts"]["2xx"] == 10
    assert summary["api_version_counts"]["v2"] == 10
    assert summary["latency_ms"]["p50"] == pytest.approx(55.0, abs=0.1)
    assert summary["latency_ms"]["p90"] == pytest.approx(91.0, abs=0.1)
    assert summary["latency_ms"]["p95"] == pytest.approx(95.5, abs=0.1)
    assert summary["active_alerts"] == []

    prom_text = collector.render_prometheus()
    assert "# TYPE http_request_duration_seconds histogram" in prom_text
    assert 'http_request_duration_seconds_bucket{method="GET",route="/api/v2/documents",status_class="2xx",le="0.05"} 5' in prom_text
    assert 'http_request_duration_seconds_bucket{method="GET",route="/api/v2/documents",status_class="2xx",le="0.1"} 10' in prom_text
    assert 'http_request_duration_seconds_bucket{method="GET",route="/api/v2/documents",status_class="2xx",le="+Inf"} 10' in prom_text
    assert 'http_request_duration_seconds_count{method="GET",route="/api/v2/documents",status_class="2xx"} 10' in prom_text


def test_metrics_collector_alert_evaluation_and_cooldown():
    collector = MetricsCollector()
    # 5 request chậm (1500ms) với 1 lỗi 500 -> P95 = 1500ms (>1000ms) và 5xx rate = 20% (>5%)
    for i in range(5):
        collector.observe_request(
            method="POST",
            route="/api/v1/documents/sync",
            status_code=500 if i == 0 else 200,
            duration_seconds=1.5,
            api_version="v1",
        )
    # Giả lập 35 request đồng thời đang chạy (> ngưỡng 30)
    for _ in range(35):
        collector.on_request_start()

    alerts = collector.evaluate_alerts(
        p95_threshold_ms=1000.0,
        error_5xx_rate_threshold=0.05,
        concurrent_threshold=30,
        min_samples=5,
    )
    names = {a["alertname"] for a in alerts}
    assert names == {"HighP95Latency", "High5xxErrorRate", "HighConcurrentRequests"}

    # Cooldown ngăn spam trong cùng cửa sổ thời gian
    assert collector.should_emit_alert("HighP95Latency", cooldown_seconds=60, now=100.0) is True
    assert collector.should_emit_alert("HighP95Latency", cooldown_seconds=60, now=120.0) is False
    assert collector.should_emit_alert("HighP95Latency", cooldown_seconds=60, now=161.0) is True

    prom_text = collector.render_prometheus()
    assert 'monitoring_alerts_active{alertname="HighP95Latency"} 1' in prom_text
    assert 'monitoring_alerts_active{alertname="High5xxErrorRate"} 1' in prom_text
    assert 'monitoring_alerts_active{alertname="HighConcurrentRequests"} 1' in prom_text


def test_metrics_endpoints_track_v1_deprecated_v2_and_exclude_self(monitored_app):
    client = monitored_app.test_client()

    # Gọi 1 endpoint V1 deprecated và 1 endpoint V2
    r_v1 = client.get("/api/v1/documents")
    assert r_v1.status_code == 401
    r_v2 = client.get("/api/v2/documents")
    assert r_v2.status_code == 401

    # /metrics và /metrics/summary không tự tính vào total_requests
    summary_resp = client.get("/metrics/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.get_json()
    assert summary["total_requests"] == 2
    assert summary["concurrent_requests"] == 0
    assert summary["peak_concurrent_requests"] >= 1
    assert summary["api_version_counts"]["v1"] == 1
    assert summary["api_version_counts"]["v2"] == 1
    assert summary["deprecated_requests_total"] == 1

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert metrics_resp.content_type == PROMETHEUS_CONTENT_TYPE
    text = metrics_resp.get_data(as_text=True)
    assert "http_requests_in_progress 0" in text
    assert 'api_deprecated_requests_total{method="GET",route="/api/v1/documents",successor="/api/v2/documents"} 1' in text


def test_concurrent_requests_gauge_tracks_in_flight_and_resets_after_error(monitored_app):
    entered = Event()
    release = Event()

    @monitored_app.get("/_test/slow-concurrent")
    def slow_route():
        entered.set()
        release.wait(timeout=2)
        return {"ok": True}, 200

    @monitored_app.get("/_test/crash")
    def crash_route():
        raise RuntimeError("simulated crash")

    collector: MetricsCollector = monitored_app.extensions["metrics_collector"]

    def _run_slow():
        with monitored_app.test_client() as thread_client:
            thread_client.get("/_test/slow-concurrent")

    worker = Thread(target=_run_slow)
    worker.start()
    assert entered.wait(timeout=2)
    try:
        # Trong lúc worker đang xử lý, gauge in-progress phải >= 1
        snap = collector.summary_snapshot()
        assert snap["concurrent_requests"] >= 1
        assert snap["peak_concurrent_requests"] >= 1
    finally:
        release.set()
        worker.join(timeout=2)

    assert collector.summary_snapshot()["concurrent_requests"] == 0

    # Kể cả khi endpoint bị lỗi 500, gauge vẫn phải giảm về 0 ở teardown_request
    client = monitored_app.test_client()
    resp = client.get("/_test/crash")
    assert resp.status_code == 500
    assert collector.summary_snapshot()["concurrent_requests"] == 0
    assert collector.summary_snapshot()["status_counts"]["5xx"] == 1


def test_in_app_alert_emits_structured_audit_log_on_5xx_spike(caplog):
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "LOCAL_DEMO_ENABLED": False,
            "ALERT_MIN_SAMPLES": 2,
            "ALERT_ERROR_5XX_RATE_THRESHOLD": 0.2,
            "ALERT_COOLDOWN_SECONDS": 60,
        }
    )

    @app.get("/_test/fail500")
    def fail500():
        return {"error": "boom"}, 500

    client = app.test_client()
    with caplog.at_level(logging.ERROR, logger=AUDIT_LOGGER_NAME):
        assert client.get("/_test/fail500").status_code == 500
        assert client.get("/_test/fail500").status_code == 500

    alert_logs = [
        json.loads(r.getMessage())
        for r in caplog.records
        if r.name == AUDIT_LOGGER_NAME and "monitoring_alert_triggered" in r.getMessage()
    ]
    assert len(alert_logs) == 1
    assert alert_logs[0]["alertname"] == "High5xxErrorRate"
    assert alert_logs[0]["severity"] == "critical"


def test_monitoring_infrastructure_configs_are_valid():
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.monitoring.yml").read_text(encoding="utf-8"))
    assert {"prometheus", "alertmanager", "grafana"}.issubset(set(compose["services"]))

    prom_cfg = yaml.safe_load(
        (REPO_ROOT / "infrastructure/monitoring/prometheus/prometheus.yml").read_text(encoding="utf-8")
    )
    assert prom_cfg["rule_files"] == ["/etc/prometheus/alerts.yml"]
    assert any(job["metrics_path"] == "/metrics" for job in prom_cfg["scrape_configs"] if "metrics_path" in job)

    alerts_cfg = yaml.safe_load(
        (REPO_ROOT / "infrastructure/monitoring/prometheus/alerts.yml").read_text(encoding="utf-8")
    )
    alert_names = {rule["alert"] for group in alerts_cfg["groups"] for rule in group["rules"]}
    assert {"HighP95Latency", "High5xxErrorRate", "HighConcurrentRequests", "DeprecatedApiTrafficDetected"} <= alert_names

    am_cfg = yaml.safe_load(
        (REPO_ROOT / "infrastructure/monitoring/alertmanager/alertmanager.yml").read_text(encoding="utf-8")
    )
    assert am_cfg["route"]["receiver"] == "default-webhook"

    dashboard = json.loads(
        (
            REPO_ROOT / "infrastructure/monitoring/grafana/dashboards/grafana-dashboard.json"
        ).read_text(encoding="utf-8")
    )
    exprs = " ".join(
        target.get("expr", "")
        for panel in dashboard["panels"]
        for target in panel.get("targets", [])
    )
    assert "histogram_quantile(0.50" in exprs
    assert "histogram_quantile(0.90" in exprs
    assert "histogram_quantile(0.95" in exprs
    assert "http_requests_in_progress" in exprs
