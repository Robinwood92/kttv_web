#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT_DIR="$PROJECT_ROOT/deploy/systemd"

mkdir -p "$PROJECT_ROOT/.runtime"
: >"$PROJECT_ROOT/.runtime/tunnel.log"

systemctl --user link --force \
    "$UNIT_DIR/kttv-backend.service" \
    "$UNIT_DIR/kttv-dashboard.service" \
    "$UNIT_DIR/kttv-tunnel.service"
systemctl --user daemon-reload
systemctl --user enable --now \
    kttv-backend.service \
    kttv-dashboard.service \
    kttv-tunnel.service

printf 'KTTV user services installed and started.\n'
