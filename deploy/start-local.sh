#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNTIME_DIR="$PROJECT_ROOT/.runtime"
PYTHON_BIN="${PYTHON_BIN:-python3}"

mkdir -p "$RUNTIME_DIR"

if systemctl --user cat kttv-backend.service >/dev/null 2>&1; then
    systemctl --user start kttv-backend.service kttv-dashboard.service
    printf 'KTTV backend and dashboard started with systemd.\n'
    printf 'Local dashboard: http://127.0.0.1:8501\n'
    exit 0
fi

is_running() {
    local pid_file="$1"
    [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null
}

start_process() {
    local name="$1"
    shift
    local pid_file="$RUNTIME_DIR/$name.pid"
    local log_file="$RUNTIME_DIR/$name.log"

    if is_running "$pid_file"; then
        printf '%s already running (PID %s)\n' "$name" "$(cat "$pid_file")"
        return
    fi

    rm -f "$pid_file"
    : >"$log_file"
    (
        cd "$PROJECT_ROOT"
        nohup "$@" >>"$log_file" 2>&1 &
        echo "$!" >"$pid_file"
    )
    sleep 2

    if ! is_running "$pid_file"; then
        printf '%s failed to start. See %s\n' "$name" "$log_file" >&2
        exit 1
    fi
    printf '%s started (PID %s)\n' "$name" "$(cat "$pid_file")"
}

start_process \
    backend \
    "$PYTHON_BIN" -m uvicorn backend.main:app \
    --host 127.0.0.1 \
    --port 8001 \
    --workers 1

start_process \
    dashboard \
    env KTTV_API_BASE_URL=http://127.0.0.1:8001 \
    "$PYTHON_BIN" -m streamlit run app/dashboard.py \
    --server.address 127.0.0.1 \
    --server.port 8501 \
    --server.headless true

printf 'Local dashboard: http://127.0.0.1:8501\n'
