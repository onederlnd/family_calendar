# Family Calendar

A self-hosted family hub for a Raspberry Pi touchscreen: a shared calendar with two-way
Google Calendar sync, chores that earn real dollars with parent approval, a parent portal
behind numeric passcodes, and shared lists. Phones use the same app in a browser.

Built with Python (FastAPI), SQLite, and server-rendered HTML.

**Status:** all 7 build steps are done (see [PLAN.md](PLAN.md)). Not yet tested on real Raspberry Pi hardware.

## Running it

Needs [uv](https://docs.astral.sh/uv/) (it installs Python 3.11 and the dependencies).

```bash
uv sync                 # install dependencies
scripts/dev.sh          # run at http://localhost:8000 with auto-reload
scripts/dev.sh --lan    # also reachable from phones on your Wi-Fi
uv run pytest           # run the tests
```

On Windows, use `scripts\dev.cmd` (or `scripts\dev.cmd --lan`, and allow it through Windows
Firewall when asked). The app picks up the timezone Windows is set to; if the clock is off,
set `FC_TIMEZONE` in `.env`.

The database is created at `data/family.db` on first start, and the app applies any
pending migrations every time it starts. Settings can go in a `.env` file — see
`.env.example`.

To preview the wall screen without the hardware, open the app in Chrome, press F12, and use
device mode with a custom size such as 1280×800 (landscape) or 800×1280 (portrait).

## Calendar

- The wall opens on **Today**: a card in each person's color with their events, plus a row
  for whole-family events. Kids' cards also show their pet, today's stars, chores to tap and
  their morning or bedtime routine.
- **Week** shows 7 days starting today as notes on the fridge. Use ‹ › to move a week at a
  time; on the wall it drifts back to Today after 3 minutes untouched.
- Tap a day's header for the day view, an event to edit or delete it, or **+ Add event**.
- Anyone in the family can add and edit events — no passcode needed.
- Events can be assigned to family members (colored by the first one) or left for everyone.
- Times are stored in UTC and shown in the household timezone (`FC_TIMEZONE`).
- The wall checks for changes every 20 seconds and reloads itself, so events added from a
  phone show up without touching it.

## Google Calendar sync

Whole-family events belong on a shared calendar (for example one called "Family"): in
**Parents → Calendars**, turn it on, set **Whose** to **Everyone**, and pick it under
**Family events**. When adding an event, **Save to** follows who's ticked: nobody (or
several people) means the family calendar; one person means their own calendar, if they
have one.

Two-way sync with family members' Google calendars. Setup (about 10 minutes, once) is in
**Parents → Calendars**, which walks you through it step by step: create a Google OAuth
client, paste its ID and secret there (the app checks them with Google), then connect
accounts. The long version is [docs/google-setup.md](docs/google-setup.md).

- Syncs every 5 minutes and a few seconds after any change on the wall.
- Choose which calendars show, whose they are (for colors), and where new events go.
- Add a new calendar in Google, or rename or delete one the account owns (**Edit** next to
  it). Deleting erases it from Google everywhere, so the app warns first; the account's main
  calendar can't be deleted. Accounts connected before this was added show a **Reconnect**
  link: sign in once more and allow managing calendars.
- If an event changes in both places, the most recent edit wins.
- Google tokens are encrypted in the database with a key in `data/secret.key`.
- What the app does with Google data: [PRIVACY.md](PRIVACY.md).

## Chores and money

- Parents add chores under **Parents → Chores**: what it pays (or nothing), who it's for
  (one or more people, each doing their own and paid for it; nobody ticked makes an open job), and when (every day, some weekdays, or once).
- The wall's **Chores** screen shows each kid's chores for today, their balance and their
  savings goal. Kids tap the round check button next to a chore; for an open job ("Up for
  grabs") they tap who did it. While it waits for a parent the button shows an hourglass, and
  tapping it again undoes it.
- A parent approves (or sends back) finished chores right on the parent portal's home page
  (in **Needs you**), or under **Parents → Chores**. Money is
  added to the kid's balance only when approved, at the amount the chore paid that day.
- One-time chores stay on the wall until done.
- **Parents → Money** shows balances and history. The app doesn't move money: pay kids
  however you like, then **Record payout** so the balance goes down. Bonuses, corrections
  and a savings goal per kid are there too.

## Stars, pets and the family jar

- Kids earn stars the moment they tap a chore done (each chore says how many: 0–10, set on
  the chore) and one star for each morning or bedtime step. A "+2⭐" pops up with confetti
  and a soft chime. Undoing a chore takes its stars back; nothing else ever takes stars away.
- Each kid picks a pet on the wall (tap **Pick a pet!** on their Today card): a puppy, kitten,
  bunny, fish or dragon. It grows with their stars and gets a scarf, a ball, a bed, a party hat,
  a crown, then sparkles. Tap the pet to see what's next and their routine streaks.
  Parents can rename a pet under **Parents → Family**.
- The **family jar** at the top of Today fills with every kid's stars toward a treat. When
  it's full, **Needs you** on the parent portal says so; start a new jar once you've had it.
- Settings are under **Parents → Chores → Stars & family jar**: the jar's size and treat,
  the chime (always quiet during night hours), and turning stars and pets off altogether.

## Profiles

Tap anyone's name at the top of the wall (or a kid's name on the Chores screen) to see just
their things: their events for the next two weeks plus whole-family ones, today's chores
(and open jobs they can claim), their balance and savings goal. Parents also see how many
chores are waiting for approval. **+ Add event** there ticks that person and saves to their
own Google calendar if they have one. Tap the name again, or **× Everyone**, to go back; the
wall returns to everyone by itself after 3 minutes.

Events count as someone's when they name that person, or name nobody but are on a Google
calendar set to that person. Events naming nobody on a shared calendar are "Family" events.

## Routines, birthdays, pictures and weather

- **Routines** (**Parents → Routines**): morning and bedtime checklists ("Brush teeth",
  "Pack bag") for one or more people. A step can be morning, bedtime or both (ticked off
  separately each time). They show as tap-to-tick pills above each person's
  chores: morning steps from midnight until noon, bedtime steps from 5 PM until midnight
  (all three times changeable). They start
  fresh every day and don't pay. Each step can have a picture (🪥 for "Brush teeth"), picked
  from its name and changeable on the form; on the wall it shows as a small round button
  instead of the words, so kids who can't read yet know what it is. The babysitter's page
  shows the picture and the words.
- **Birthdays** and **pictures** are on each family member's page in the portal. On someone's
  birthday the wall shows a banner, a cake by their name and the birthday on the calendar;
  the week before, it says whose birthday is coming up. A picture (an emoji) shows in their
  circle instead of their first letter.
- **Weather** (**Parents → Wall screen → Weather**): find your town and the wall shows the weather at the
  top ("34° and snowy · Bundle up! Up to 38° today"). It comes from Open-Meteo: free, no
  account, and only the town's map position is sent. Off until a place is picked.

## Two homes

For a kid who splits time between two homes (**Parents → Family →** the kid → **Two homes**):
name the homes ("Mom's" and "Dad's"), pick how they switch, a start date and the handoff
time (5 PM unless changed). Under the kid's name on their Today card, their own page and
the babysitter page: "At Mom's · Dad picks up Fri 5 PM" ("…picks up at 5" today, "…tomorrow 5
PM"). The one picking up is the next home's name without its "'s"; a home named otherwise
("Lake house") reads "switches Fri 5 PM". Nothing else changes; their events and chores stay as they are.

- **Week on, week off:** a week at each, starting at the first home on the start date.
- **2-2-3:** two days, two days, three days, flipping each week (a 14-day cycle), so each
  home gets every other weekend.
- **Every other weekend:** the second home from Friday's handoff to Sunday's, starting with
  the weekend of the start date.
- **Custom dates:** stays at the second home, one per line ("2026-12-20 to 2026-12-27"),
  from the handoff on the first date to the handoff on the last.

## School days off

**Parents → School**: paste a school's calendar link (iCal, `.ics` or `webcal://`) and pick
the kids who go there. Several schools are fine. Days whose events say things like "No
school", "Break", "Holiday", "Teacher work day", "PD day", "In-service", "Snow day" or
"Conferences" count as days off (the word list is `NO_SCHOOL_WORDS` in `app/school.py`);
weekends never do. Repeating events count only on their first date.

- The calendar is read when it's added, then four times a day; **Read again** reads it now.
  The days off are kept in the database, so the wall never waits on the school's server.
  If it can't be read, the School page says "Couldn't load the school calendar" and the wall
  keeps the days it had.
- On the wall, a kid's Today card says "No school today", or "No school tomorrow" the day
  before, and the Week marks the day ("No school: Sam, Kim").
- The School page lists the days off in the next two weeks, to check it read them right.
- A morning routine step marked **School days only** ("Pack backpack") is skipped on weekends
  and on that kid's days off.

## Alarms and quick timers

The ⏰ circle next to the weather shows the next alarm, a running timer, or "Now!". Tap it for the
list. Anyone can start a quick timer (5, 10 or 20 minutes); parents add alarms (behind the
passcode) for School Days (from the school settings), every day, weekends, once, or picked days.
Alarms ring on the wall screen only: the whole screen, with Snooze 5 min and I'm Up!.

**Sound.** Browsers keep a page silent until it has been tapped, and again after every reload.
Until then the wall shows "Tap to turn on sound 🔔". To make alarms ring on their own, open the
browser's site settings for the calendar's address and set **Sound** to **Allow** (in Brave, also
**Autoplay** to **Allow**). The Raspberry Pi's kiosk script already starts Chromium with sound
allowed. "Test Sound" in the alarm list plays a short chime.

## House: trash night, guest Wi-Fi, babysitters

Under **Parents → House**:

- **Trash and recycling:** add each pickup with its next date, every week or every other
  week. The evening before (from 5 PM, adjustable), every wall screen shows "Tonight: take
  out the trash and recycling". On pickup morning it shows again until 10 AM. Tapping
  **It's out** hides it. Holiday delays aren't handled; move the date by hand that week.
- **Guests screen** (the wall's **Guests** button, no code): the guest Wi-Fi QR code, an
  optional **Good to know** note ("Help yourself to anything in the fridge"), and the way in
  for babysitters. Anyone on your home Wi-Fi can open it, so keep private things off it.
- **Guest Wi-Fi:** the password is stored encrypted (like Google tokens), so it isn't
  readable in a downloaded backup. Restoring a backup on a new device means typing it again.
- **Babysitter:** each sitter gets their own 4–8 digit code (same lockouts as a parent's
  passcode). It works any time, or only until a set day and time, and can be turned off.
  Behind it: tonight's note (clears itself at noon the next day), 911 and your address,
  phone numbers, each kid's bedtime, allergies and bedtime routine (sitters can tick it
  off), today's calendar and house rules. A sitter's code opens nothing else. It locks
  after 2 idle minutes on the wall or 15 on a phone. The parent portal shows when each
  sitter last opened it, and **See what they see** previews the page.

## Lists and phones

- The wall's **Lists** screen starts with **Groceries** and **To-do**. Anyone can add items,
  tap to check them off (tap again to put one back), or clear the checked ones.
  Adding something already on the list doesn't duplicate it.
- Parents add, rename, reorder or delete lists under **Parents → Lists**.
- Every screen works on a phone: open the app's address in the phone's browser. On your own
  computer, start it with `scripts/dev.sh --lan` and use `http://<computer's IP>:8000`.
  Changes made on a phone show up on the wall within about 20 seconds.

## The phone app

An iPhone and Android app in `phone/` that keeps its own copy, works away from home and syncs on
your Wi-Fi. Connect one under **Parents → App → Phones**. [docs/phone-app.md](docs/phone-app.md)
shows how to try it and how it works.

## A Windows PC with a wall tablet

[docs/windows-setup.md](docs/windows-setup.md): run the app on a Windows PC, open it from
tablets and phones, and install it as an app over a secure Tailscale link. A tablet on the
wall becomes the wall screen. The Pi guide has the same Tailscale steps.

## The Raspberry Pi wall

[docs/pi-setup.md](docs/pi-setup.md) walks through it: install Raspberry Pi OS, clone this
repository, run `deploy/pi/install.sh`, reboot. The Pi then opens the wall full-screen at
startup, and the server restarts by itself after crashes or power cuts. `deploy/pi/update.sh`
updates to the newest version.

- **Night mode** (**Parents → Wall screen**): the wall goes dark with a dim clock
  between the times you choose; a tap wakes it. It only affects the wall, not phones.
- **Backups** (**Parents → App → Backups**): a copy of the database every night (last 14 kept) and before every upgrade,
  in `data/backups/`. Parents can make and download one from the portal.
  `uv run python -m app.backup` makes one by hand.
- **Updates** (**Parents → App → Updates**): checks GitHub for a newer version and installs it.
  It only fast-forwards `main` and refuses if this copy has its own changes. On the Pi the
  app restarts by itself; elsewhere, restart it. The database is backed up first.
- The wall is the browser that opened `/?kiosk=1` once (the Pi does this). It hides the
  mouse pointer, uses night mode and has a short portal timeout. `/?kiosk=0` undoes it.

## First run and the parent portal

On a fresh database the wall opens on the **setup steps** (`/setup`): one big question per
screen, made for a touchscreen with nothing plugged in. Family name, then you (name, color
and a passcode on the big keypad), your kids one at a time (color, picture, birthday), ready-made
morning and bedtime steps to tick, and your town for the weather. Each step saves as it
goes, so a power cut part way through picks up where it stopped (after the passcode).
On the wall screen (`/?kiosk=1`) a big-key on-screen keyboard comes up for typing; the ⌨
button turns it on or off on any other screen. If that keyboard can't load or show, boxes fall
back to the device's own keyboard.

The last step, **All set**, offers **Go to the wall** or **Set up more** (`/setup/more`): a
page of optional extras in the same big style, each a short step that comes back when saved
or skipped, with a tick once done: school days off (the school's calendar link), two homes
(who, the pattern, the next switch and handoff time; homes named like "Dad's" show who
picks up), starter chores (tick common ones, stars only or a little money each), stars and
pets (on or off, who earns them, the family jar), and another parent with their own passcode.
It stays open from the Parents menu later. Everything else (Google, lists, the house) is in
the parent portal.

The portal's home page starts with **Needs you**: finished chores to approve (right there)
and anything that needs fixing, like a Google account to sign in again. Below are big tiles
for each section (Family, Chores, Routines, School, Money, Calendars, Lists, House, Wall screen, App), each
with a one-line summary.

- Each parent has their own 4–8 digit passcode, stored only as an Argon2 hash.
- After 5 wrong tries the keypad locks for 30 seconds, doubling with each further wrong
  try (up to 15 minutes). A parent can reset another parent's passcode from the portal.
- The portal locks itself after 15 idle minutes, or after **2 minutes on the wall**.
  The wall is recognized by opening `http://localhost:8000/?kiosk=1` once in its browser
  (the Pi's kiosk will do this); that browser is remembered as the wall from then on.
- Timeouts can be changed with `FC_PORTAL_IDLE_MINUTES_WALL` and
  `FC_PORTAL_IDLE_MINUTES_OTHER`.

## Project layout

```
app/
  main.py         creates the FastAPI app
  routes/         wall.py (week view), events.py (event pages, day view),
                  portal.py (setup, unlock, members), google.py (Google settings),
                  chores.py (wall Chores screen), money.py (portal chores, approvals, money),
                  lists.py (Lists screen and portal list settings), profile.py (one person's page),
                  system.py (night mode, weather, backups, updates),
                  routines.py (morning and bedtime routines)
                  house.py (trash night, Guests screen, guest Wi-Fi, babysitter info)
                  sitter.py (babysitter login and page)
                  homes.py (a kid's two-home schedule), school.py (school calendars)
  agenda.py       calendar logic: events per day, time labels, event form
  chores.py       chore schedules, approvals, balances, dollar amounts
  lists.py        shared lists: adding without duplicates, checking off
  routines.py     morning and bedtime routines: which steps show now, ticking them
  house.py        pickup dates, the Wi-Fi QR code, babysitter info
  sitters.py      babysitter sessions and tonight's note
  birthdays.py    today's birthdays and the next one coming up
  weather.py      weather from Open-Meteo, kept for 30 minutes
  homes.py        two-home schedules: which home a kid is at, the next handoff
  school.py       school days off: reading .ics links, the no-school words, refreshing
  phones.py       connecting phones: codes, PINs, disconnecting
  phone_snapshot.py  the copy of everything a phone keeps
  phone_ops.py    changes phones send when they sync
  backup.py       database backups (nightly, before upgrades, on demand)
  updater.py      updating from GitHub (Parents → App → Updates)
  google/         Google sign-in, Calendar API client, sync engine, background runner
  crypto.py       encryption for stored Google tokens
  security.py     passcode hashing, lockouts, portal sessions
  deps.py         shared FastAPI dependencies (database, parent access)
  services.py     shared database queries
  config.py       settings (FC_* environment variables / .env)
  db.py           database engine and sessions (SQLite)
  models.py       database tables
  timeutil.py     UTC time helpers
  migrate.py      runs migrations on startup
  templates/      HTML pages (Jinja)
  static/         CSS, JavaScript and the Nunito font (SIL Open Font License, see fonts/)
phone/            the iPhone and Android app (Expo, see docs/phone-app.md)
migrations/       Alembic database migrations
scripts/dev.sh    local development server
deploy/pi/        Raspberry Pi: install and update scripts, service, full-screen browser
tests/            pytest tests (fake_google.py stands in for Google)
docs/             setup guides
```

### Adding a database table or column

Edit `app/models.py`, then generate a migration:

```bash
uv run alembic revision --autogenerate -m "describe the change"
```
