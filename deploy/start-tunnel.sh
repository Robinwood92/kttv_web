#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNTIME_DIR="$PROJECT_ROOT/.runtime"
CLOUDFLARED="$PROJECT_ROOT/deploy/bin/cloudflared"
PID_FILE="$RUNTIME_DIR/tunnel.pid"
LOG_FILE="$RUNTIME_DIR/tunnel.log"

mkdir -p "$RUNTIME_DIR"

if systemctl --user cat kttv-tunnel.service >/dev/null 2>&1; then
    systemctl --user start kttv-tunnel.service
    for _ in {1..30}; do
        if grep -Eo 'https://[-a-zA-Z0-9.]+\.(trycloudflare\.com|lhr\.life)' "$LOG_FILE" | tail -1; then
            exit 0
        fi
        sleep 1
    done
    printf 'Tunnel started, but its public URL was not found. See %s\n' "$LOG_FILE" >&2
    exit 1
fi

if [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    printf 'tunnel already running (PID %s)\n' "$(cat "$PID_FILE")"
    exit 0
fi

rm -f "$PID_FILE"
if [[ -x "$CLOUDFLARED" ]]; then
    nohup "$CLOUDFLARED" tunnel \
        --no-autoupdate \
        --url http://127.0.0.1:8501 \
        >"$LOG_FILE" 2>&1 &
else
    nohup ssh \
        -o ExitOnForwardFailure=yes \
        -o ServerAliveInterval=30 \
        -o ServerAliveCountMax=3 \
        -o StrictHostKeyChecking=accept-new \
        -R 80:127.0.0.1:8501 \
        nokey@localhost.run \
        >"$LOG_FILE" 2>&1 &
fi
echo "$!" >"$PID_FILE"

for _ in {1..30}; do
    if ! kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
        printf 'Tunnel failed to start. See %s\n' "$LOG_FILE" >&2
        exit 1
    fi
    if grep -Eo 'https://[-a-zA-Z0-9.]+\.(trycloudflare\.com|lhr\.life|localhost\.run)' "$LOG_FILE" | tail -1; then
        exit 0
    fi
    sleep 1
done

printf 'Tunnel started, but its public URL was not found. See %s\n' "$LOG_FILE" >&2
exit 1
