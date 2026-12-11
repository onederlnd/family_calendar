#!/usr/bin/env bash
# Opens the wall in full-screen Chromium once the server is up. Started at login by
# ~/.config/labwc/autostart (see install.sh).
set -u
URL="http://localhost:8000/?kiosk=1"

# Wait up to 2 minutes for the server (it may be upgrading its database after an update).
for _ in $(seq 1 120); do
  curl -fsS -o /dev/null http://localhost:8000/healthz && break
  sleep 1
done

BROWSER=$(command -v chromium || command -v chromium-browser)
if [[ -z "$BROWSER" ]]; then
  echo "Chromium isn't installed" >&2
  exit 1
fi

# Keep restarting the browser if it ever closes or crashes.
while true; do
  "$BROWSER" \
    --kiosk "$URL" \
    --noerrdialogs --disable-infobars --no-first-run \
    --disable-session-crashed-bubble --disable-features=Translate \
    --disable-pinch --overscroll-history-navigation=0 \
    --password-store=basic \
    --ozone-platform=wayland
  sleep 2
done
