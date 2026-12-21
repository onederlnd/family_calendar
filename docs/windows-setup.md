# Running the calendar on a Windows PC

The Windows PC runs the calendar; tablets and phones at home open it in their browser or
as an installed app. A tablet (or old phone) on the wall makes a good wall screen.

## 1. Install the tools

1. Install **uv**: open PowerShell and run
   `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`.
2. Install **Git** from git-scm.com (the defaults are fine).
3. Close and reopen PowerShell, then get the app:
   ```
   git clone https://github.com/onederlnd/family_calendar.git
   cd family_calendar
   uv sync
   ```

## 2. Start it

4. Run `scripts\dev.cmd --lan`. Leave the window open; the calendar runs while it's open.
5. Windows asks whether to allow Python on networks: tick **Private networks** and allow
   it. (Without this, tablets and phones can't reach it.)
6. On the PC, open `http://localhost:8000`. A new calendar opens on the setup steps:
   your family, you, your kids, routines and weather.
7. The app uses the timezone Windows is set to. If the clock on the wall is off by some
   hours, copy `.env.example` to `.env` and set `FC_TIMEZONE`, such as
   `FC_TIMEZONE=America/New_York`.

On the home Wi-Fi, other devices can now open `http://<PC's name>:8000`, or the PC's
address such as `http://192.168.1.50:8000` (in PowerShell, `ipconfig` shows it as
"IPv4 Address"). Giving the PC a fixed address in your router keeps that link working.

### Start it by itself (no window to keep open)

Once it works, have Windows start the calendar whenever you sign in, in the background:

```
scripts\windows-autostart.cmd
```

Close the `dev.cmd` window first (or let the script stop it). The calendar starts right away,
and again by itself after a restart, or a few seconds after it ever stops. To keep it running
after a restart without anyone signing in, set Windows to sign in by itself
(search "netplwiz", or Settings → Accounts → Sign-in options).

It's set up for the Windows account you run it in (the task is named after it, such as
"Family Calendar (rdp)"), so no administrator is needed. Run it in the account that should
keep the calendar running, and sign other accounts that run it out.

- `scripts\windows-autostart.cmd status`: is it on, and is it running?
- `scripts\windows-autostart.cmd restart`: restart it, such as after an update.
- `scripts\windows-autostart.cmd remove`: turn it off and stop it; then `dev.cmd` works as before.

What it's doing is in `data\logs\calendar.log`.

## 3. A secure link with Tailscale (to install it as an app)

Phones and tablets only *install* the calendar as an app (and keep the wall's screen on
by themselves) over a secure **https** link. Tailscale is a free app that gives you one,
and it also works away from home, without opening anything on your router.

8. Install **Tailscale** on the PC from tailscale.com/download and sign in. Use one account
   for the whole family.
9. In the Tailscale admin page (login.tailscale.com) → **DNS**: turn on **MagicDNS** and
   **HTTPS Certificates**.
10. In PowerShell: `tailscale serve --bg 8000`. It prints your link, such as
    `https://family-pc.tail1234.ts.net`. It keeps working after restarts.
11. Install Tailscale on each phone and tablet and sign in with the same account.
12. Open the https link on each one, then install it:
    - **Android (Chrome):** ⋮ menu → **Install app**.
    - **iPhone/iPad (Safari):** Share → **Add to Home Screen**.

The plain http link keeps working on the home Wi-Fi too.

Note: the https link's name is listed in public certificate logs, so name the PC something
plain (Settings → System → About → Rename this PC) rather than after a person.

## Keep it private

The calendar is built for your home network, not the open internet.

- **Never** forward port 8000 on your router. To reach it from outside the house, use
  Tailscale (above): `tailscale serve`, **never** `tailscale funnel`, which would put it on the
  public internet.
- **Tailscale only:** once every phone and tablet uses the https link, add
  `FC_ALLOWED_NETWORKS=tailscale` to `.env` and restart. Then the calendar only answers the
  family's Tailscale devices and the PC itself, not every device on the home Wi-Fi (a guest's
  phone, a smart TV). The plain `http://192.168.1.50:8000` link stops working for the others.
  To also let in the home Wi-Fi again, list it too: `FC_ALLOWED_NETWORKS=tailscale, 192.168.1.0/24`.
- Only invite family to your Tailscale network. Anyone on it, like anyone on your home Wi-Fi,
  can open the wall pages, and the Guests page shows the Wi-Fi password.
- Give each parent their own passcode, 6 digits or more if you can. Five wrong tries lock
  that passcode for a while, longer each time.
- The app only answers to this computer's own names and addresses (localhost, its name and
  name.local, number addresses like 192.168.1.50, and Tailscale names). If you reach it by
  another name, add it to `.env`: `FC_ALLOWED_HOSTS=calendar.example.home`, then restart.

## Before it goes in its spot

A short checklist for the PC that runs the calendar, once it works:

- **Windows Update restarts:** Settings → Windows Update → Advanced options → **Active hours**:
  set them to the family's day, such as 6 AM to 11 PM, so a restart for an update happens at
  night. The calendar starts again by itself after a restart if Windows signs in by itself.
- **Signing in by itself** (above) means anyone at the PC's keyboard is signed in too. Keep the
  PC somewhere out of the way, and give that Windows account no other use: no email, no browser
  passwords, no files of your own.
- **Encrypt the disk:** if the PC has it, turn on **Device encryption** or **BitLocker**
  (Settings → Privacy & security → Device encryption). If the PC is ever stolen, the
  calendar's data and the key beside its backups can't be read off the disk.
- **Backups and USB sticks** hold everything, with the key to read the saved Google sign-ins.
  Keep the USB stick in the house.
- **Sleep and power:** Settings → System → Power → Screen and sleep: **Never** when plugged in.
  If the PC's settings (the BIOS) have "Restore on AC power loss" or "Power on after power
  failure", turn it on so the calendar comes back after a power cut.
- **Send Feedback** (Parents → App → About) emails the app's maintainer. To send it somewhere
  else, add a line to `.env`, such as `FC_FEEDBACK_EMAIL=you@example.com` (or
  `FC_FEEDBACK_EMAIL=off` to hide the button), then `scripts\windows-autostart.cmd restart`.

## 4. The wall tablet

13. On the wall tablet, open the https link with `?kiosk=1` at the end once, such as
    `https://family-pc.tail1234.ts.net/?kiosk=1`, then install it as above. That tablet
    is now "the wall": short parent timeout, night mode, screen kept on.
14. Keep it on the calendar:
    - **Android:** Settings → Security → **App pinning** (or "Pin app"), then pin the
      calendar from the recent-apps screen. Also set **Screen timeout** to the longest.
    - **iPad/iPhone:** Settings → Accessibility → **Guided Access** on, open the calendar
      and triple-click the side (or Home) button to lock it there. Set
      Display & Brightness → **Auto-Lock** to Never.
15. Keep the tablet plugged in.

## Good to know

- **Google Calendar:** Google only lets you sign in from `http://localhost:8000`, so
  connect Google accounts from a browser **on the PC itself** (Parents → Calendars), not
  from a phone or the wall tablet.
- **The PC must stay on** (and not go to sleep: Settings → System → Power → Sleep:
  Never when plugged in) for the calendar to work.
- **Updates:** Parents → App → Updates. When the calendar starts at sign-in
  (`scripts\windows-autostart.cmd`), it restarts by itself after an update. If you run
  `dev.cmd` instead, close that window and start it again. Copies set up before this was
  added need one `scripts\windows-autostart.cmd restart` (or a restart of the PC) first.
- **Backups** are made every night in the `data\backups` folder, with the key beside them.
  Plug in a USB stick and each night's copy goes there too. Parents → App → Backups saves
  a copy to another device and restores one. Keep a copy of `.env` somewhere safe too.
