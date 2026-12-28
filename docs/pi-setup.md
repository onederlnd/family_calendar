# Setting up the wall on a Raspberry Pi

This turns a Raspberry Pi and a touch screen into the family wall. When the Pi starts, it
opens the calendar full-screen. The app keeps running after power cuts, and you update it
with one command.

You'll need about 30 minutes, plus a USB keyboard and mouse for the first setup.

## 1. What you need

- Raspberry Pi 5 (4 or 8 GB), or a Pi 4 with 4 GB.
- A touch monitor (HDMI for the picture, USB for touch).
- A microSD card (32 GB or more), or better, a USB SSD or NVMe drive.
- The official power supply.

## 2. Install Raspberry Pi OS

1. On your computer, install **Raspberry Pi Imager** from raspberrypi.com/software.
2. Choose your Pi model, then **Raspberry Pi OS (64-bit)**: the normal one with the
   desktop, not "Lite".
3. When it asks about settings, click **Edit settings** and set:
   - a **hostname**, such as `familywall` (phones can then reach it at
     `familywall.local`);
   - your **username and password**;
   - your **Wi-Fi** name and password;
   - your **time zone**: the app uses it for the clock and calendar;
   - under **Services**, turn on **SSH**, so you can manage the Pi from your computer.
4. Write the card, put it in the Pi, connect the screen, and power it on.

If the screen will hang in portrait, rotate it now: **Menu → Preferences → Screen
Configuration**, right-click the screen → **Orientation**.

## 3. Get the app

Open **Terminal** on the Pi (or connect from your computer with `ssh <username>@familywall.local`)
and run:

```bash
git clone https://github.com/onederlnd/family_calendar.git ~/family_calendar
```

## 4. Bring over your family's data (if you've been using the app on a computer)

Skip this on a fresh start.

Everything the app knows is in three files: `data/family.db` (your family, events, chores
and money), `data/secret.key` (unlocks the stored Google sign-ins) and `.env` (settings,
including the Google client ID and secret).

1. **Stop the app on your computer**, and don't run it there again with Google sign-in set
   up. Two copies syncing the same Google calendars would fight each other.
2. From the project folder on your computer, copy the files across:

   ```bash
   ssh <username>@familywall.local "mkdir -p ~/family_calendar/data"
   scp data/family.db data/secret.key <username>@familywall.local:~/family_calendar/data/
   scp .env <username>@familywall.local:~/family_calendar/
   ```

Google calendars that are already connected keep working; nobody needs to sign in again.

## 5. Install

On the Pi:

```bash
cd ~/family_calendar
deploy/pi/install.sh
```

It asks for your password once, then:

- installs Chromium and the app's Python packages;
- moves the app to `/opt/family-calendar` and runs it as its own user, **familycal**, which
  has no password, can't log in and has no admin rights. If anyone ever broke into the app,
  that's all they'd get, not your account or the rest of the Pi. Your family's data and
  `.env` move along with it; the old copies stay in `~/family_calendar` with `.moved-` and
  the date added to their names, until you delete them;
- sets up the server to start at boot and restart if it ever stops;
- opens the wall full-screen whenever the Pi starts, and logs in automatically;
- turns off screen blanking (use the app's **night mode** instead).

At the end it prints the addresses to use. Then restart:

```bash
sudo reboot
```

The Pi comes back up showing the calendar.

## 6. First run

- **New family:** the wall opens on the setup steps (family, you, kids, routines, weather),
  with an on-screen keyboard, so no keyboard needs to be plugged in.
- **Night mode:** **Parents → Wall screen**. The wall goes dark with a
  dim clock overnight. Tap to wake it.
- **Google Calendar:** Google only lets you sign in from `localhost`, which means **on the
  Pi itself**. Open **Parents → Calendars** on the wall and connect from there (plug in
  the USB keyboard to type the Google password). Accounts copied over in step 4 are
  already connected.

## 7. Phones

Phones on the same Wi-Fi can open the app at `http://familywall.local:8000`. If that
doesn't work on a phone, use the Pi's number address that the installer printed, such as
`http://192.168.1.50:8000`. In the phone's browser, use **Add to Home Screen** to make it
open like an app.

Anyone on your home Wi-Fi can see and use the calendar, chores and lists, the same as
standing at the wall. The parent portal always needs a passcode. **Don't** make the app
reachable from the internet (no port forwarding on your router).

## 8. Install it as an app with Tailscale (optional, recommended)

Phones can only *install* the calendar as a real app (and Android tablets can only keep the
wall's screen on by themselves) when it's opened over a secure **https** link. Tailscale, a
free app, gives the Pi one, and it also works away from home, without opening anything on
your router.

1. On the Pi: `curl -fsSL https://tailscale.com/install.sh | sh`, then `sudo tailscale up`
   and sign in with the link it prints. Use one account for the whole family.
2. In the Tailscale admin page (login.tailscale.com) → **DNS**: turn on **MagicDNS** and
   **HTTPS Certificates**.
3. On the Pi: `sudo tailscale serve --bg 8000`. It prints the link, such as
   `https://familywall.tail1234.ts.net`. It keeps working after restarts.
4. Install Tailscale on each phone and tablet, and sign in with the same account.
5. Open the https link, then install it:
   - **Android (Chrome):** ⋮ menu → **Install app**.
   - **iPhone/iPad (Safari):** Share → **Add to Home Screen**.

The plain `http://familywall.local:8000` link keeps working on the home Wi-Fi.
Google sign-in still has to be done on the Pi itself (step 6).

Note: the https link's name is listed in public certificate logs, so don't name the Pi
after a person or your street.

## Keep it private

The calendar is built for your home network, not the open internet.

- **Never** forward port 8000 on your router. To reach it from outside the house, use
  Tailscale (above): `tailscale serve`, **never** `tailscale funnel`, which would put it on the
  public internet.
- Only invite family to your Tailscale network. Anyone on it, like anyone on your home Wi-Fi,
  can open the wall pages, and the Guests page shows the Wi-Fi password.
- Change the Pi's own password from the one you picked in Raspberry Pi Imager if anyone
  else knows it, and keep the Pi's software up to date: `sudo apt update && sudo apt full-upgrade`.
- Give each parent their own passcode, 6 digits or more if you can. Five wrong tries lock
  that passcode for a while, longer each time.
- The app only answers to this computer's own names and addresses (localhost, its name and
  name.local, number addresses like 192.168.1.50, and Tailscale names). If you reach it by
  another name, add it to `/opt/family-calendar/.env`: `FC_ALLOWED_HOSTS=calendar.example.home`, then restart.

## Updating

The easy way: **Parents → App → Updates → Check for updates**, then
**Update now**. The app restarts and the wall reloads by itself.

Or from a terminal:

```bash
/opt/family-calendar/deploy/pi/update.sh
```

Both ways, and overnight updates, install the newest **finished** version (see
[releasing.md](releasing.md)), not every change on GitHub. If the Pi already has newer code than
that, it stays as it is until the next version is finished. To get the newest change anyway, add
`--newest`.

The new version is tried first, next to the running one, with a copy of the database. That can
take a few minutes on a Pi. Only if it installs, starts and shows the wall does it replace the
old one. The database is backed up before any upgrade. The wall reloads by itself.

### If an update goes wrong

- **The new version doesn't work in the trial:** nothing changes, and the calendar keeps running.
- **It doesn't answer after the restart** (`update.sh` checks this for two minutes): the version
  you had comes back by itself, and that version isn't tried again. Delete
  `/opt/family-calendar/data/update-failed` to try it again anyway.
- **It doesn't answer, and it already upgraded the database:** the old version can't use that
  database, so `update.sh` stops there and says so. Look at `journalctl -u family-calendar -n 50`
  first. The copy from before is in the backups folder, and its name ends in
  `before-upgrade.db`. Going back to it loses anything added since the update.
- **Updates from Parents → App and overnight** do the trial too, but nothing checks the calendar
  after they restart it. If it stays away, look at the same log.
- **The power goes out during an update:** during the trial, nothing has changed. In the short
  moment after it, the new packages may be missing. Then run this:

  ```bash
  cd /opt/family-calendar && sudo -u familycal -H /usr/local/bin/uv sync --frozen --no-dev && sudo systemctl restart family-calendar
  ```

## Backups

- A copy of the database is made every night around 3 AM (the last 14 are kept), and
  before every update. They're in `/opt/family-calendar/data/backups/`
  (only the app's own user can open that folder; use `sudo ls` to look).
- A copy of `data/secret.key` (it unlocks the saved Google sign-ins) is kept beside them.
- **USB stick:** plug one in and each night's copy goes to a `Family Calendar Backups`
  folder on it too (the last 14). Turn that off in Parents → App → Backups.
- **Parents → App → Backups** lists them, makes one on demand, saves a copy to your phone
  or computer (a zip with the key, which restores on a new device too), and restores one.
  Restoring saves today's data first, just in case.
- `.env` isn't backed up. Keep a copy somewhere safe.

**To restore a backup by hand** (if the app won't start):

```bash
cd /opt/family-calendar
sudo systemctl stop family-calendar
sudo -u familycal cp data/family.db data/family.db.before-restore
sudo -u familycal rm -f data/family.db-wal data/family.db-shm
sudo -u familycal cp data/backups/family-2026-12-01-030000-nightly.db data/family.db
sudo systemctl start family-calendar
```

## When something's wrong

| Problem | Try |
| --- | --- |
| The wall shows "can't connect" | `sudo systemctl restart family-calendar`, then wait a minute |
| Need to see what happened | `journalctl -u family-calendar -n 100` |
| Get out of the full-screen wall | Plug in a keyboard and press **Alt+F4**; the wall reopens after a moment. To stop it until the next restart: `pkill -f kiosk.sh` then Alt+F4 |
| Change settings | `sudo nano /opt/family-calendar/.env`, then `sudo systemctl restart family-calendar` |
| A phone can't reach it | Check it's on the same Wi-Fi; try the number address instead of `.local` |
