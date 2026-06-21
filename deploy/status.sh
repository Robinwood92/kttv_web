#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNTIME_DIR="$PROJECT_ROOT/.runtime"

if systemctl --user cat kttv-backend.service >/dev/null 2>&1; then
    for name in backend dashboard tunnel; do
        state="$(systemctl --user is-active "kttv-$name.service" 2>/dev/null || true)"
        printf '%-10s %s\n' "$name" "$state"
    done
else
for name in backend dashboard tunnel; do
    pid_file="$RUNTIME_DIR/$name.pid"
    if [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null; then
        printf '%-10s running (PID %s)\n' "$name" "$(cat "$pid_file")"
    else
        printf '%-10s stopped\n' "$name"
    fi
done
fi

if [[ -f "$RUNTIME_DIR/tunnel.log" ]]; then
    url="$(grep -Eo 'https://[-a-zA-Z0-9.]+\.(trycloudflare\.com|lhr\.life)' "$RUNTIME_DIR/tunnel.log" | tail -1 || true)"
    [[ -n "$url" ]] && printf 'public URL %s\n' "$url"
fi
