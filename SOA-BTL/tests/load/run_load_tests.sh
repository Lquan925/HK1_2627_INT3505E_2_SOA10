#!/usr/bin/env bash
# Chạy kiểm thử tải thực tế bằng Locust trên stack Waitress + PostgreSQL/pgvector + Stub AI.
#
# Cách dùng (từ thư mục SOA-BTL/):
#   ./tests/load/run_load_tests.sh all        # Chạy đủ 4 kịch bản: normal (10 VU), high (50 VU), stress (100 VU), spike (10->100->10 VU)
#   ./tests/load/run_load_tests.sh normal     # Tải thường: 10 VU trong 60s
#   ./tests/load/run_load_tests.sh high       # Tải cao: 50 VU trong 60s
#   ./tests/load/run_load_tests.sh stress     # Stress test: 100 VU trong 60s
#   ./tests/load/run_load_tests.sh spike      # Spike test: 10 -> 100 -> 10 VU trong 80s (LoadTestShape)
#   ./tests/load/run_load_tests.sh db-only    # Kịch bản API thuần DB (không gọi AI): 50 VU trong 60s
#   ./tests/load/run_load_tests.sh down       # Dừng stack sau khi đo xong
#
# Biến môi trường tùy chọn:
#   LOAD_RUN_TIME=60s         (thời lượng cho normal/high/stress/db-only)
#   LOAD_COOLDOWN_SECONDS=5   (thời gian nghỉ giữa các kịch bản khi chạy `all`)
#   SKIP_BUILD=1              (bỏ qua --build nếu image backend đã build sẵn)
#   TEARDOWN_AFTER=1          (tự động dừng stack sau khi chạy xong)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
RESULTS_DIR="${PROJECT_DIR}/docs/test-results/load"
COMPOSE_ARGS=(-f "${PROJECT_DIR}/compose.yaml" -f "${PROJECT_DIR}/compose.load-test.yaml")
HOST_UID_GID="$(id -u):$(id -g)"

RUN_TIME="${LOAD_RUN_TIME:-60s}"
COOLDOWN_SECONDS="${LOAD_COOLDOWN_SECONDS:-5}"
MODE="${1:-all}"

usage() {
  cat <<'EOF'
Usage: ./tests/load/run_load_tests.sh [all|normal|high|stress|spike|db-only|down]

Scenarios:
  all      Chạy lần lượt: normal (10 VU), high (50 VU), stress (100 VU), spike (10->100->10 VU)
  normal   Tải thường: 10 VU, spawn-rate 2/s, mặc định 60s (LOAD_PROFILE=full)
  high     Tải cao: 50 VU, spawn-rate 10/s, mặc định 60s (LOAD_PROFILE=full)
  stress   Stress test: 100 VU, spawn-rate 20/s, mặc định 60s (LOAD_PROFILE=full)
  spike    Spike test: 10 -> 100 -> 10 VU, 80s (SpikeLoadShape)
  db-only  API thuần DB không gọi AI: 50 VU, spawn-rate 10/s, mặc định 60s (LOAD_PROFILE=db_only)
  down     Dừng các container load test (giữ nguyên volume DB)
EOF
}

if [[ "${MODE}" == "-h" || "${MODE}" == "--help" ]]; then
  usage
  exit 0
fi

if [[ "${MODE}" == "down" ]]; then
  echo "[load-test] Dừng stack load test..."
  docker compose "${COMPOSE_ARGS[@]}" down
  exit 0
fi

ensure_stack_ready() {
  mkdir -p "${RESULTS_DIR}"
  local up_flags=(-d --wait)
  if [[ "${SKIP_BUILD:-0}" != "1" ]]; then
    up_flags+=(--build)
  fi

  echo "[load-test] Khởi động PostgreSQL/pgvector + Stub AI + Waitress backend..."
  docker compose "${COMPOSE_ARGS[@]}" up "${up_flags[@]}" db stub-ai backend

  echo "[load-test] Áp dụng migration DB (flask db upgrade)..."
  docker compose "${COMPOSE_ARGS[@]}" exec -T backend flask --app wsgi:app db upgrade
}

run_steady_scenario() {
  local name="$1"
  local users="$2"
  local spawn_rate="$3"
  local run_time="$4"
  local profile="$5"

  echo ""
  echo "========================================================================"
  echo "[load-test] Kịch bản: ${name} | profile=${profile} | VU=${users} | rate=${spawn_rate}/s | time=${run_time}"
  echo "========================================================================"

  local exit_code=0
  docker compose "${COMPOSE_ARGS[@]}" run --rm --no-deps \
    --user "${HOST_UID_GID}" \
    -e "LOAD_PROFILE=${profile}" \
    -e "LOAD_SHAPE=" \
    -e "LOAD_SCENARIO_NAME=${name}" \
    -e "LOCUST_JSON_SUMMARY=/mnt/results/${name}_summary.json" \
    locust \
    --headless \
    -f /mnt/locust/locustfile.py \
    --host http://backend:8000 \
    -u "${users}" \
    -r "${spawn_rate}" \
    -t "${run_time}" \
    --stop-timeout 15 \
    --html "/mnt/results/${name}_report.html" \
    --csv "/mnt/results/${name}" \
    --csv-full-history \
    --only-summary || exit_code=$?

  if [[ "${exit_code}" -eq 1 && -f "${RESULTS_DIR}/${name}_summary.json" ]]; then
    echo "[load-test] Lưu ý: kịch bản ${name} ghi nhận request lỗi (Locust exit=1), đã lưu đầy đủ báo cáo."
  elif [[ "${exit_code}" -ne 0 ]]; then
    echo "[load-test] Lỗi thực thi Locust cho kịch bản ${name} (exit=${exit_code})." >&2
    return "${exit_code}"
  fi

  echo "[load-test] Đã xuất báo cáo: ${RESULTS_DIR}/${name}_report.html & ${RESULTS_DIR}/${name}_summary.json"
}

run_spike_scenario() {
  local name="spike_10_to_100vu"

  echo ""
  echo "========================================================================"
  echo "[load-test] Kịch bản: ${name} | SpikeLoadShape (10 -> 100 -> 10 VU, 80s)"
  echo "========================================================================"

  local exit_code=0
  docker compose "${COMPOSE_ARGS[@]}" run --rm --no-deps \
    --user "${HOST_UID_GID}" \
    -e "LOAD_PROFILE=full" \
    -e "LOAD_SHAPE=spike" \
    -e "LOAD_SCENARIO_NAME=${name}" \
    -e "LOCUST_JSON_SUMMARY=/mnt/results/${name}_summary.json" \
    locust \
    --headless \
    -f /mnt/locust/locustfile.py \
    --host http://backend:8000 \
    --stop-timeout 15 \
    --html "/mnt/results/${name}_report.html" \
    --csv "/mnt/results/${name}" \
    --csv-full-history \
    --only-summary || exit_code=$?

  if [[ "${exit_code}" -eq 1 && -f "${RESULTS_DIR}/${name}_summary.json" ]]; then
    echo "[load-test] Lưu ý: kịch bản ${name} ghi nhận request lỗi (Locust exit=1), đã lưu đầy đủ báo cáo."
  elif [[ "${exit_code}" -ne 0 ]]; then
    echo "[load-test] Lỗi thực thi Locust cho kịch bản ${name} (exit=${exit_code})." >&2
    return "${exit_code}"
  fi

  echo "[load-test] Đã xuất báo cáo: ${RESULTS_DIR}/${name}_report.html & ${RESULTS_DIR}/${name}_summary.json"
}

cooldown() {
  if [[ "${COOLDOWN_SECONDS}" -gt 0 ]]; then
    echo "[load-test] Nghỉ ${COOLDOWN_SECONDS}s trước kịch bản kế tiếp..."
    sleep "${COOLDOWN_SECONDS}"
  fi
}

case "${MODE}" in
  all)
    ensure_stack_ready
    run_steady_scenario "normal_10vu" 10 2 "${RUN_TIME}" "full"
    cooldown
    run_steady_scenario "high_50vu" 50 10 "${RUN_TIME}" "full"
    cooldown
    run_steady_scenario "stress_100vu" 100 20 "${RUN_TIME}" "full"
    cooldown
    run_spike_scenario
    ;;
  normal)
    ensure_stack_ready
    run_steady_scenario "normal_10vu" 10 2 "${RUN_TIME}" "full"
    ;;
  high)
    ensure_stack_ready
    run_steady_scenario "high_50vu" 50 10 "${RUN_TIME}" "full"
    ;;
  stress)
    ensure_stack_ready
    run_steady_scenario "stress_100vu" 100 20 "${RUN_TIME}" "full"
    ;;
  spike)
    ensure_stack_ready
    run_spike_scenario
    ;;
  db-only)
    ensure_stack_ready
    run_steady_scenario "db_only_50vu" 50 10 "${RUN_TIME}" "db_only"
    ;;
  *)
    echo "[load-test] Kịch bản không hợp lệ: ${MODE}" >&2
    usage >&2
    exit 2
    ;;
esac

if [[ "${TEARDOWN_AFTER:-0}" == "1" ]]; then
  echo "[load-test] TEARDOWN_AFTER=1 -> dừng stack load test..."
  docker compose "${COMPOSE_ARGS[@]}" down
fi

echo ""
echo "[load-test] Hoàn tất. Toàn bộ báo cáo HTML/CSV/JSON nằm tại: ${RESULTS_DIR}"
