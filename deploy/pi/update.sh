#!/usr/bin/env bash
# Updates Family Calendar to the newest version from GitHub and restarts it.
# The app backs up its database automatically before upgrading it.
#   /opt/family-calendar/deploy/pi/update.sh
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$APP_DIR"
OWNER="$(stat -c %U "$APP_DIR")"
if [[ "$OWNER" != "$(id -un)" ]]; then
  AS_APP=(sudo -u "$OWNER" -H)   # the folder belongs to the app's own user (familycal)
  UV=/usr/local/bin/uv
else
  AS_APP=()                      # an older install in your own folder
  UV="$(command -v uv || echo "$HOME/.local/bin/uv")"
fi

echo "==> Getting the newest version"
"${AS_APP[@]}" git pull --ff-only
echo "==> Updating Python packages"
"${AS_APP[@]}" "$UV" sync --frozen --no-dev
echo "==> Restarting"
sudo systemctl restart family-calendar
for _ in $(seq 1 120); do
  if curl -fsS -o /dev/null http://localhost:8000/healthz 2>/dev/null; then
    echo "Updated and running. The wall reloads itself within a minute."
    exit 0
  fi
  sleep 1
done
echo "The server didn't come back. See: journalctl -u family-calendar -n 50" >&2
exit 1
