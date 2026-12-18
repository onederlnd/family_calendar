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

# Big screens: show the wall bigger rather than spread thin, so it reads across the room. The
# layout is tuned for 800 points tall, so a 1920x1080 screen is scaled 1.35x (as if 1422x800).
# Set FC_WALL_SCALE (e.g. 1.5) in the environment to choose yourself; 1 turns it off.
SCALE="${FC_WALL_SCALE:-}"
if [[ -z "$SCALE" ]] && command -v wlr-randr >/dev/null 2>&1; then
  HEIGHT=$(wlr-randr 2>/dev/null | awk '/current/ { split($1, s, "x"); print s[2]; exit }')
  if [[ "$HEIGHT" =~ ^[0-9]+$ ]] && (( HEIGHT >= 1000 )); then
    SCALE=$(awk -v h="$HEIGHT" 'BEGIN { printf "%.2f", h / 800 }')
  fi
fi
EXTRA=()
if [[ -n "$SCALE" && "$SCALE" != "1" ]]; then
  EXTRA+=(--force-device-scale-factor="$SCALE")
fi

# Keep restarting the browser if it ever closes or crashes.
while true; do
  "$BROWSER" \
    --kiosk "$URL" \
    --noerrdialogs --disable-infobars --no-first-run \
    --disable-session-crashed-bubble --disable-features=Translate \
    --disable-pinch --overscroll-history-navigation=0 \
    --autoplay-policy=no-user-gesture-required \
    --password-store=basic \
    --ozone-platform=wayland \
    "${EXTRA[@]}"
  sleep 2
done
