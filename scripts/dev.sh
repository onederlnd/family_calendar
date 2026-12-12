#!/usr/bin/env bash
# Run the app locally with auto-reload.
# Usage: scripts/dev.sh            (this computer only)
#        scripts/dev.sh --lan      (also reachable from phones on your Wi-Fi)
set -euo pipefail
cd "$(dirname "$0")/.."
HOST=127.0.0.1
if [[ "${1:-}" == "--lan" ]]; then HOST=0.0.0.0; fi
# Proxy headers: behind `tailscale serve` (on this computer) the app sees https correctly.
exec uv run uvicorn app.main:app --reload --host "$HOST" --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1
