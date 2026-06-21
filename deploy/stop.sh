#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNTIME_DIR="$PROJECT_ROOT/.runtime"

if systemctl --user cat kttv-backend.service >/dev/null 2>&1; then
    systemctl --user stop \
        kttv-tunnel.service \
        kttv-dashboard.service \
        kttv-backend.service
    printf 'KTTV systemd services stopped.\n'
    exit 0
fi

for name in tunnel dashboard backend; do
    pid_file="$RUNTIME_DIR/$name.pid"
    if [[ ! -f "$pid_file" ]]; then
        printf '%s is not running\n' "$name"
        continue
    fi

    pid="$(cat "$pid_file")"
    if kill -0 "$pid" 2>/dev/null; then
        kill "$pid"
        for _ in {1..20}; do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.25
        done
        kill -0 "$pid" 2>/dev/null && kill -KILL "$pid"
        printf '%s stopped\n' "$name"
    else
        printf '%s was not running\n' "$name"
    fi
    rm -f "$pid_file"
done
