# The wall device image (Radxa ZERO 3W)

This builds a ready-to-flash image for the Family Calendar wall device. Flash it onto the board,
plug in the screen and power, and it boots straight into the calendar's setup on the touchscreen.
There's no terminal, no install script and no keyboard needed.

## What's in it

- **Armbian** (Debian 13 "trixie", minimal) for the Radxa ZERO 3, built with Armbian's own
  build framework (pinned in `build-image.sh`).
- **The app** in `/opt/family-calendar`, at a release tag, run by its own user `familycal`
  (no password, no login, no admin rights). The same layout and systemd service as the
  Raspberry Pi (`deploy/pi`), so updates from Parents → App work the same way.
- **The wall:** Chromium full-screen in [cage](https://github.com/cage-kiosk/cage), a
  one-window Wayland kiosk, started on the screen at boot by the user `wall`. It uses
  `deploy/pi/kiosk.sh` (scales a 1920×1080 screen, restarts Chromium if it closes).
- **Wi-Fi from the touchscreen:** a new box with no network opens on **Join Your Wi-Fi**. Pick
  the network and type the password with the on-screen keyboard. If nobody can type there,
  **Set Up From a Phone** starts a small Wi-Fi network, `FamilyCalendar-Setup`, with its
  password shown on the screen. A phone joins it and does the same page. A polkit rule lets
  the app's user scan, join and run that network, and nothing else. Parents can change the
  Wi-Fi later in Parents → App → Wall Screen → Wi-Fi.
- **The time zone** comes from the town picked for the weather (the device starts on UTC);
  parents can change it in Parents → App → Wall Screen.
- **On the network as `familycalendar.local`** (mDNS), so phones open
  `http://familycalendar.local` (port 80 goes to the app on 8000).
- **Firewall** (ufw): the calendar only from home networks and Tailscale, as on the Pi. The rules go in on the first boot (they can't be added while building); until then nothing is open.
- **Kernel**: Rockchip's own 6.1 kernel (what Radxa ships). `FC_KERNEL=current` builds the newer mainline one instead.
- **Looks after itself:** security updates (unattended-upgrades), the time (chrony), the
  board's hardware watchdog (restarts a hung device), small logs.
- **No console login:** Armbian's first-login wizard and root password prompt are off, and
  root is locked. Boot text goes to the serial port, not the screen.

## Build it

On a Linux computer with Docker (your user in the `docker` group), about 25 GB free and the
internet:

```bash
deploy/radxa/build-image.sh          # the newest release tag
deploy/radxa/build-image.sh v0.9.1   # or a chosen one
```

The image installs the app from GitHub at that tag, so push the tag first. The work folder is
`~/fc-image-build` (set `FC_IMAGE_WORK` to move it). The first build downloads Armbian's
build framework, its Docker image, the kernel source, compilers and Debian packages (10–15 GB
in all) and takes about an hour. Later builds reuse the cache and take 15–25 minutes.

The result is `~/fc-image-build/family-calendar-<tag>-radxa-zero3w.img.xz`, with a `.sha256`.

## Flash it

**ZERO 3W with eMMC (the one on the buy list):**

1. Hold the board's **maskrom** button (on the back), plug it into the computer with a USB-C
   cable, then let go.
2. Write the image with Radxa's `rkdeveloptool` (Linux/Mac) or RKDevTool (Windows), following
   Radxa's "Install OS to eMMC" guide for the ZERO 3. Uncompress the `.img.xz` first.

**From a microSD card:** write the `.img.xz` with balenaEtcher or Raspberry Pi Imager ("Use
custom"), then put the card in the board. A card is the easy way to try an image first.

## Connect it

- **Picture:** the board's micro-HDMI to the monitor's mini-HDMI or HDMI. The ZERO 3W can't send
  a picture over USB-C.
- **Touch:** the board's USB-C (OTG) port to the monitor's USB-C touch port, with a data cable.
- **Power:** the board's other USB-C port, and the monitor, from the 2-port charger.

## Not tested yet on the real board

These need the hardware: Wi-Fi joining and the setup hotspot with the board's AIC8800 Wi-Fi,
touch on the 15.6" monitor, sound for alarms over HDMI, the 1.35× scaling on 1920×1080, eMMC
flashing, the watchdog, and how long the first boot takes.
