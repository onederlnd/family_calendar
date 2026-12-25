#!/bin/bash
# Turns an Armbian minimal image for the Radxa ZERO 3W into a Family Calendar wall device.
# Armbian's build runs this inside the new image (a chroot) near the end of the build:
#   customize-image.sh $RELEASE $LINUXFAMILY $BOARD $BUILD_DESKTOP
# deploy/radxa/build-image.sh puts it in place; userpatches/overlay is at /tmp/overlay.
#
# What the device does once flashed: it boots, the calendar server starts as its own limited
# user, and the screen opens the calendar full-screen (Chromium in cage, a one-window Wayland
# kiosk). A new box with no network opens on "Join Your Wi-Fi" (the on-screen keyboard, or a
# phone through the FamilyCalendar-Setup hotspot). No console login, no root password prompt.
set -euxo pipefail

RELEASE=$1
BOARD=$3

APP_DIR=/opt/family-calendar
APP_USER=familycal
APP_HOME=/var/lib/family-calendar
WALL_USER=wall
REPO=https://github.com/onederlnd/family_calendar.git
TAG="$(cat /tmp/overlay/fc-release)"   # the release to start on, e.g. v0.9.0 (build-image.sh)
HOST=familycalendar

echo "Family Calendar $TAG on $BOARD ($RELEASE)"
export DEBIAN_FRONTEND=noninteractive

# ---------- Packages ----------
apt-get update
apt-get install -y --no-install-recommends \
  chromium cage fonts-noto-color-emoji fonts-noto-core wlr-randr \
  network-manager wpasupplicant avahi-daemon libnss-mdns \
  pipewire-audio wireplumber \
  ufw unattended-upgrades chrony polkitd \
  git curl ca-certificates sudo

# ---------- Name on the network: http://familycalendar.local ----------
echo "$HOST" > /etc/hostname
sed -i "s/^127\.0\.1\.1.*/127.0.1.1\t$HOST/" /etc/hosts
grep -q "127.0.1.1" /etc/hosts || echo -e "127.0.1.1\t$HOST" >> /etc/hosts
systemctl enable avahi-daemon

# Wi-Fi through NetworkManager (Armbian minimal may use systemd-networkd for cables)
systemctl enable NetworkManager

# ---------- uv (Python package manager) ----------
curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh

# ---------- The app, as its own user (same layout as deploy/pi/install.sh) ----------
useradd --system --user-group --home-dir "$APP_HOME" --create-home \
  --shell /usr/sbin/nologin --comment "Family Calendar" "$APP_USER"
git clone --branch "$TAG" "$REPO" "$APP_DIR"
git -C "$APP_DIR" checkout -B main "$TAG"   # updates move this on to newer releases
cd "$APP_DIR"
cp .env.example .env
cat >> .env <<'EOF'

# The wall device (deploy/radxa)
FC_WIFI_SETUP=1
FC_SET_CLOCK_ZONE=1
FC_PUBLIC_URL=http://familycalendar.local:8000
EOF
mkdir -p data
chown -R "$APP_USER:$APP_USER" "$APP_DIR" "$APP_HOME"
chmod 755 "$APP_DIR"; chmod 700 data; chmod 600 .env
sudo -u "$APP_USER" -H git config --global --add safe.directory "$APP_DIR"
# Python and the app's packages now, so the first boot needs no internet
sudo -u "$APP_USER" -H /usr/local/bin/uv sync --frozen --no-dev

sed -e "s|@USER@|$APP_USER|g" -e "s|@APP_DIR@|$APP_DIR|g" deploy/pi/family-calendar.service \
  > /etc/systemd/system/family-calendar.service
systemctl enable family-calendar

# The app may scan and join Wi-Fi, run the setup hotspot (app/wifi.py) and set the clock's time
# zone from the weather town (app/clock_zone.py), and nothing more. The device starts on UTC.
mkdir -p /etc/polkit-1/rules.d
cat > /etc/polkit-1/rules.d/50-family-calendar.rules <<EOF
// Family Calendar (deploy/radxa): the app's own user may join Wi-Fi from the touchscreen.
polkit.addRule(function (action, subject) {
  var allowed = [
    "org.freedesktop.NetworkManager.network-control",
    "org.freedesktop.NetworkManager.wifi.scan",
    "org.freedesktop.NetworkManager.enable-disable-wifi",
    "org.freedesktop.NetworkManager.settings.modify.system",
    "org.freedesktop.NetworkManager.wifi.share.protected",
    "org.freedesktop.NetworkManager.wifi.share.open",
    "org.freedesktop.timedate1.set-timezone"
  ];
  if (subject.user == "$APP_USER" && allowed.indexOf(action.id) >= 0) {
    return polkit.Result.YES;
  }
});
EOF

# ---------- The wall: Chromium full-screen in cage on the touchscreen ----------
useradd --create-home --shell /usr/sbin/nologin --groups video,render,input,audio --comment "Wall screen" "$WALL_USER"
cat > /etc/pam.d/family-calendar-wall <<'EOF'
auth     required pam_unix.so nullok
account  required pam_unix.so
session  required pam_unix.so
session  required pam_systemd.so
EOF
cat > /etc/systemd/system/family-calendar-wall.service <<EOF
[Unit]
Description=Family Calendar wall screen
After=systemd-user-sessions.service family-calendar.service plymouth-quit-wait.service
Wants=family-calendar.service
Conflicts=getty@tty1.service

[Service]
User=$WALL_USER
PAMName=family-calendar-wall
TTYPath=/dev/tty1
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
StandardInput=tty-fail
UtmpIdentifier=tty1
UtmpMode=user
Environment=XDG_SESSION_TYPE=wayland
# -d: no window borders. kiosk.sh restarts Chromium if it ever closes; cage ends with it.
ExecStart=/usr/bin/cage -d -- $APP_DIR/deploy/pi/kiosk.sh
Restart=always
RestartSec=2

[Install]
WantedBy=graphical.target
EOF
systemctl enable family-calendar-wall
systemctl set-default graphical.target
systemctl disable getty@tty1 || true

# ---------- No console login, no first-login wizard ----------
rm -f /root/.not_logged_in_yet            # Armbian's "make a root password" first login
systemctl disable armbian-firstlogin 2>/dev/null || true
passwd -l root
# Quiet boot: no kernel text over the screen
if [[ -f /boot/armbianEnv.txt ]]; then
  sed -i 's/^verbosity=.*/verbosity=0/' /boot/armbianEnv.txt
  grep -q '^console=' /boot/armbianEnv.txt && sed -i 's/^console=.*/console=serial/' /boot/armbianEnv.txt \
    || echo 'console=serial' >> /boot/armbianEnv.txt
fi

# ---------- Firewall (as deploy/pi/install.sh), plus mDNS and port 80 ----------
# ufw can't add rules in the build chroot (no working iptables there), so they go in on the
# first boot. Until then ufw is on with its default "drop incoming", so nothing is open.
cat > /usr/local/sbin/fc-firewall-rules <<'RULES'
#!/bin/bash
set -e
LANS="10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 fe80::/10 fc00::/7"
ufw default deny incoming
ufw default allow outgoing
for net in $LANS; do
  ufw allow from "$net" to any port 8000 proto tcp comment "family calendar"
  ufw allow from "$net" to any port 5353 proto udp comment "familycalendar.local"
done
ufw allow in on tailscale0 comment "tailscale"
# The setup hotspot hands phones an address (DHCP and DNS from NetworkManager)
ufw allow in on wlan0 to any port 67 proto udp comment "setup hotspot"
ufw allow in on wlan0 to any port 53 comment "setup hotspot"
ufw --force enable
touch /var/lib/fc-firewall-done
RULES
chmod 755 /usr/local/sbin/fc-firewall-rules
cat > /etc/systemd/system/fc-firewall-rules.service <<'UNIT'
[Unit]
Description=Family Calendar firewall rules (first boot)
After=ufw.service
Before=family-calendar.service
ConditionPathExists=!/var/lib/fc-firewall-done

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/fc-firewall-rules

[Install]
WantedBy=multi-user.target
UNIT
systemctl enable fc-firewall-rules
# http://familycalendar.local without :8000
cat > /tmp/fc-nat <<'EOF'
# Family Calendar: port 80 goes to the app on 8000
*nat
:PREROUTING ACCEPT [0:0]
-A PREROUTING -p tcp --dport 80 -j REDIRECT --to-ports 8000
COMMIT

EOF
cat /tmp/fc-nat /etc/ufw/before.rules > /tmp/before.rules && mv /tmp/before.rules /etc/ufw/before.rules
sed -i 's/^ENABLED=.*/ENABLED=yes/' /etc/ufw/ufw.conf   # can't run "ufw enable" in a chroot
systemctl enable ufw

# ---------- Looks after itself ----------
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' \
  > /etc/apt/apt.conf.d/20auto-upgrades
systemctl enable chrony
# The board's hardware watchdog restarts the device if Linux ever hangs
mkdir -p /etc/systemd/system.conf.d
printf '[Manager]\nRuntimeWatchdogSec=30s\nRebootWatchdogSec=2min\n' > /etc/systemd/system.conf.d/watchdog.conf
# Keep the logs small on the eMMC
mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=100M\n' > /etc/systemd/journald.conf.d/size.conf

echo "Family Calendar $TAG installed in $APP_DIR"
