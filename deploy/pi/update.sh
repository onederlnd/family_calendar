#!/usr/bin/env bash
# Updates Family Calendar to the newest version from GitHub and restarts it.
# The app backs up its database automatically before upgrading it.
#   cd ~/family_calendar && deploy/pi/update.sh
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$APP_DIR"
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"

echo "==> Getting the newest version"
git pull --ff-only
echo "==> Updating Python packages"
"$UV" sync --frozen --no-dev
echo "==> Restarting"
sudo systemctl restart family-calendar
for _ in $(seq 1 120); do
  if curl -fsS -o /dev/null http://localhost:8000/healthz; then
    echo "Updated and running. The wall reloads itself within a minute."
    exit 0
  fi
  sleep 1
done
echo "The server didn't come back. See: journalctl -u family-calendar -n 50" >&2
exit 1
