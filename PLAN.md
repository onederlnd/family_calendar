# Family Calendar — Project Plan

A wall-mounted family hub in the spirit of Skylight Calendar and Greenlight Family Hub:
a shared calendar, chores that earn points/allowance, lists, and (later) meals and photos.
Runs on a Raspberry Pi with a touchscreen; phones use the same app in a browser.

**Status:** Software first. No Pi or screen purchased yet — develop and test on a regular
Linux desktop, then move to the Pi.

---

## Goals

- One screen the whole family glances at: today, this week, who's doing what.
- **Two-way Google Calendar sync.** Everyone's Google calendars show on the wall, and events
  created or edited on the wall are pushed back to Google so everything stays in sync.
- **Chores earn real money (dollars).** Parents approve chores; each kid has a dollar balance.
- **Parent portal behind a numeric passcode.** Each parent has their own digit code.
- Add things from your phone; tap things on the wall.
- Data stays at home on the Pi. No subscriptions, no cloud service required.

## Decisions

- **Calendar provider:** Google only (two-way). iCloud/Outlook are not planned.
- **Chore rewards:** real dollars, tracked in a per-kid ledger. Parents approve each chore.
  Payouts are made by the parent (cash, Venmo, bank transfer, etc.) and recorded in the
  ledger with one tap. The app does not move money itself — automatic transfers would need a
  payment provider and are out of scope for now.
- **Parent access:** a parent portal unlocked by each parent's numeric passcode (see Security).

## Non-goals (deliberately out of scope)

- **Moving money automatically.** No debit cards, banking, or in-app transfers (that requires
  a bank/payment partner and compliance). The app tracks what each kid is owed and paid.
- **Location sharing / driving alerts.** Needs a native phone app with background location.
- **Multi-household / selling it.** One household, self-hosted. Revisit later if wanted.

---

## Tech stack

| Layer | Choice | Why |
|---|---|---|
| Server | **Python 3.11+ with FastAPI** | Familiar, light enough for a Pi, good calendar libraries |
| Database | **SQLite** (via SQLAlchemy + Alembic migrations) | Single file, zero setup, easy backups |
| Web UI | Server-rendered HTML (Jinja templates) + **HTMX** for interactivity | No JavaScript build step; all logic stays in Python |
| Calendar views | A small JS calendar library if hand-built views get heavy | Decide once the week view exists |
| Calendar sync | Google Calendar API (two-way) | The family uses Google |
| Passcodes | Argon2 hashing (`argon2-cffi`) | Codes are never stored in plain text |
| Display | Chromium in kiosk mode on the Pi | Same app the phones use |
| Remote access | Tailscale | Phones reach the Pi away from home without exposing it to the internet |

## Architecture

```
┌─────────────── Raspberry Pi ───────────────┐
│  Chromium in kiosk mode (full screen)       │
│        ↓ http://localhost:8000              │
│  FastAPI app (API + HTML pages)             │
│        ↓                                    │
│  SQLite database (events, chores, lists)    │
│        ↓ background sync job                │
│  Google / iCloud / Outlook calendars        │
└─────────────────────────────────────────────┘
         ↑
  Phones on home Wi-Fi (or Tailscale when away)
  open the same app in a browser
```

Two layouts from one app:
- **Wall view** — large touch targets, tap-only (check off chores, approve, switch views).
  Little or no typing on the wall.
- **Phone view** — where typing happens: add events, list items, chores.

---

## Google Calendar two-way sync

- Each family member connects their Google account once (from a phone or laptop, not the
  wall) using OAuth. The Pi stores the refresh token and syncs in the background.
- **Reading:** incremental sync using Google's `syncToken` every few minutes, so only
  changes are downloaded.
- **Writing:** an event created or edited on the wall is saved locally, then pushed to Google
  (`events.insert` / `events.patch` / `events.delete`). The Google event ID is stored so later
  edits go to the same event.
- **Where wall events go:** to the calendar of the member the event is assigned to, or to a
  shared "Family" Google calendar when it's for everyone (see open questions).
- **Conflicts:** if an event changed in both places, the most recent edit wins (Google's
  `updated` timestamp vs. ours). Good enough for a family; revisit if it causes trouble.
- **Offline:** if the internet is down, wall edits queue up and push when it's back.
- **Setup gotcha:** a Google Cloud project with OAuth credentials is needed. Left in "Testing"
  mode, Google expires refresh tokens after 7 days, so the app should be set to "In
  production" (fine for personal use; you just click through an "unverified app" warning).

## Security: parent passcodes

- Each parent has their own numeric passcode (6 digits recommended; 4 minimum).
- The parent portal covers: approving chores, recording payouts and bonuses, editing chores,
  managing members, connecting calendars, and settings.
- Passcodes are hashed with Argon2, never stored or logged in plain text.
- Lockout after 5 wrong attempts (increasing delay), since short codes are guessable.
- The wall auto-locks the portal after 2 minutes idle; phones after a longer timeout.
- Every money change in the ledger records which parent made it.
- Kids' actions (checking off a chore, adding to a list) need no code.

## Data model (first draft)

- **Household** — name, timezone, settings (night-mode hours).
- **Member** — name, color, avatar, role (parent / kid); parents have a hashed passcode.
- **GoogleAccount** — member, OAuth refresh token (encrypted at rest), connected calendars.
- **Calendar** — Google calendar ID, owner member, color, sync token, read/write flag.
- **Event** — calendar, Google event ID, title, start, end, all-day, recurrence, assigned
  members, updated timestamp, pending-push flag.
- **Chore** — title, assigned member(s) or "open to claim", schedule (once / daily / weekly days),
  reward amount in dollars.
- **ChoreInstance** — chore, due date, status (todo / done / approved / rejected), done_by,
  approved_by.
- **LedgerEntry** — member, amount in cents, type (chore earned, payout, bonus, adjustment),
  note, recorded_by (parent).
- **SavingsGoal** — member, name, target amount.
- **List / ListItem** — e.g. groceries; item text, checked, added_by.

---

## MVP (version 1)

1. Household and members (color + avatar per person); parent passcodes and parent portal.
2. Calendar with day and week views sized for touch.
3. Two-way Google Calendar sync.
4. Chores: assign or post as open, kids check off, parent approves in the portal.
5. Per-kid dollar ledger (earned, paid out, balance) and a savings goal.
6. Shared grocery list.
7. Wall layout + phone layout.

## Version 2 ideas

- Meal planning grid linked to the grocery list.
- Photo frame / screensaver mode when idle.
- "Pay now" buttons that open Venmo/PayPal/Cash App with the amount filled in.
- Rewards kids can spend their balance on.
- Night mode: dim or turn off screen on a schedule, wake on touch.
- Google Tasks sync for lists (decided 2026-12-11: lists stay in the app for now). Possible
  through the Tasks API: link an app list to a Google Tasks list, two-way. Google Keep has
  no API for personal accounts, so Keep lists can't be synced.

---

## Developing without the hardware

- Run the server locally: `uvicorn app.main:app --reload`.
- Open Chromium in a window sized like the target screen (e.g. 1280×800 or 1920×1080,
  portrait or landscape) and use DevTools device mode to emulate touch.
- Test the phone layout with DevTools mobile emulation or a real phone on the same Wi-Fi.
- Keep Pi-specific pieces (kiosk autostart, screen blanking, systemd service) in a
  separate `deploy/pi/` folder so they don't affect desktop development.

## Hardware (to buy later)

- Raspberry Pi 5, 4–8 GB (Pi 4 with 4 GB works too).
- 10–15.6" touch monitor (HDMI for video + USB for touch). Decide portrait vs landscape.
- USB SSD or NVMe drive instead of relying on an SD card.
- Official power supply, case with cooling, wall mount or frame.

## Pi deployment checklist (later)

- Auto-login and boot straight into Chromium kiosk on the app.
- systemd service for the server; restarts on crash and after power cuts.
- Screen night mode (Raspberry Pi OS uses Wayland — test on the actual screen).
- Connect calendars from a phone/laptop, not the wall.
- Update script: `git pull` + migrate + restart.
- Nightly database backup.

---

## Build order

1. Project skeleton: FastAPI app, SQLite, migrations, a placeholder wall page. (done)
2. Members, parent passcodes, parent portal. (done)
3. Calendar views (local events first). (done)
4. Two-way Google Calendar sync. (done)
5. Chores, approval, dollar ledger, savings goal. (done)
6. Grocery list + phone layout. (done)
7. Pi deployment, night mode, backups, polish. (done; untested on real Pi hardware)

## Decisions made along the way

- **Screen orientation: landscape** (decided 2026-12-11).
- **Whole-family events go on a shared "Family" Google calendar** that shows to everyone.
  In Parents → Google Calendar, turn it on, set "Whose" to Everyone and choose it under
  "Family events". New events with nobody ticked are saved there; events for one person go
  to their own calendar if they have one.
- **Payouts are recorded by hand** for now; no "pay now" buttons yet.
- **A warmer look** (2026-12-11): cream background, rounded Nunito font, each kid's chore
  column tinted in their color, coin badges for rewards, slim chore rows with round buttons.
- **Added 2026-12-11:** weather in the header, birthdays, emoji pictures for family
  members, and morning/bedtime routines (per person, unpaid, reset daily).
- **Updates from the parent portal**: Parents → Updates checks GitHub and installs the
  newest version (fast-forward only), then the Pi restarts the app.
- **A phone app** (2026-12-26): the touch screen keeps the main copy and phones sync with it only
  on the home Wi-Fi, with no server in between. The PIN is only for switching people, and the
  newest edit wins. App stores come after the family has used it a while.
