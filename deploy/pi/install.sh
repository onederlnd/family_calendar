#!/usr/bin/env bash
# Sets up Family Calendar on a Raspberry Pi running Raspberry Pi OS (desktop).
# Run it from the project folder as your normal user (not with sudo):
#   cd ~/family_calendar && deploy/pi/install.sh
# Safe to run again: it only adds what's missing.
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
ME="$(id -un)"
SERVICE=/etc/systemd/system/family-calendar.service
AUTOSTART="$HOME/.config/labwc/autostart"
MARK="# family-calendar kiosk"

if [[ "$(id -u)" == 0 ]]; then
  echo "Run this as your normal user, not with sudo. It will ask for your password when needed." >&2
  exit 1
fi
cd "$APP_DIR"
echo "==> Setting up Family Calendar in $APP_DIR for user $ME"

echo "==> Installing system packages (Chromium, curl, git)"
sudo apt-get update -qq
if apt-cache show chromium >/dev/null 2>&1; then CHROMIUM=chromium; else CHROMIUM=chromium-browser; fi
sudo apt-get install -y -qq "$CHROMIUM" curl git fonts-noto-color-emoji  # emoji: member pictures and weather

if ! command -v uv >/dev/null 2>&1 && [[ ! -x "$HOME/.local/bin/uv" ]]; then
  echo "==> Installing uv (Python package manager, from astral.sh)"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"

echo "==> Installing the app's Python packages"
"$UV" sync --frozen --no-dev

if [[ ! -f .env ]]; then
  echo "==> Creating .env from .env.example (edit it to add Google sign-in details)"
  cp .env.example .env
  chmod 600 .env
fi
mkdir -p data && chmod 700 data

echo "==> Installing the server as a service (starts at boot, restarts if it stops)"
sed -e "s|@USER@|$ME|g" -e "s|@APP_DIR@|$APP_DIR|g" deploy/pi/family-calendar.service | sudo tee "$SERVICE" >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now family-calendar
sudo systemctl restart family-calendar

echo "==> Opening the wall full-screen when the Pi starts"
mkdir -p "$(dirname "$AUTOSTART")"
touch "$AUTOSTART"
if ! grep -qF "$MARK" "$AUTOSTART"; then
  printf '%s\n"%s" &\n' "$MARK" "$APP_DIR/deploy/pi/kiosk.sh" >> "$AUTOSTART"
fi
chmod +x deploy/pi/kiosk.sh deploy/pi/update.sh

if command -v raspi-config >/dev/null 2>&1; then
  echo "==> Turning off screen blanking (the app's night mode handles nights)"
  sudo raspi-config nonint do_blanking 1 || true
  echo "==> Logging in automatically to the desktop"
  sudo raspi-config nonint do_boot_behaviour B4 || true
fi

echo "==> Firewall: the calendar (and SSH) only from your home network and Tailscale"
# Raspberry Pi OS lets anything in by default. This keeps a Pi that's online safe even if a
# router ever forwards a port to it by mistake. Safe to run again: the rules are only added once.
if ! command -v ufw >/dev/null 2>&1; then
  sudo apt-get install -y -qq ufw || echo "   (couldn't install ufw; skipping the firewall)"
fi
if command -v ufw >/dev/null 2>&1; then
  LANS="10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 fe80::/10 fc00::/7"  # home networks (and IPv6 for name.local)
  sudo ufw default deny incoming >/dev/null
  sudo ufw default allow outgoing >/dev/null
  for net in $LANS; do
    sudo ufw allow from "$net" to any port 8000 proto tcp comment "family calendar" >/dev/null
  done
  if systemctl is-enabled ssh >/dev/null 2>&1 || systemctl is-enabled sshd >/dev/null 2>&1; then
    for net in $LANS; do
      sudo ufw allow from "$net" to any port 22 proto tcp comment "ssh" >/dev/null
    done
  fi
  # Tailscale's own network: phones away from home, and `tailscale serve`
  sudo ufw allow in on tailscale0 comment "tailscale" >/dev/null
  sudo ufw --force enable >/dev/null
  echo "   On. Check it with: sudo ufw status"
fi

echo "==> Security updates install themselves (unattended-upgrades)"
if sudo apt-get install -y -qq unattended-upgrades; then
  printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' \
    | sudo tee /etc/apt/apt.conf.d/20auto-upgrades >/dev/null
else
  echo "   (couldn't install unattended-upgrades; update by hand: sudo apt update && sudo apt full-upgrade)"
fi

echo "==> Checking the server"
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null http://localhost:8000/healthz; then
    IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
    echo
    echo "Done. The server is running."
    echo "  On this Pi:     http://localhost:8000"
    [[ -n "$IP" ]] && echo "  On your phones: http://$IP:8000"
    echo "Restart the Pi to start the full-screen wall: sudo reboot"
    exit 0
  fi
  sleep 1
done
echo "The server didn't start. See what went wrong with: journalctl -u family-calendar -n 50" >&2
exit 1
