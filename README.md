# Family Calendar

A self-hosted family hub for a Raspberry Pi touchscreen: a shared calendar with two-way
Google Calendar sync, chores that earn real dollars with parent approval, a parent portal
behind numeric passcodes, and shared lists. Phones use the same app in a browser.

Built with Python (FastAPI), SQLite, and server-rendered HTML.

**Status:** steps 1–2 of the build order done (project skeleton; family members and parent portal). See [PLAN.md](PLAN.md) for goals, decisions, data model, and build order.

## Running it

Needs [uv](https://docs.astral.sh/uv/) (it installs Python 3.11 and the dependencies).

```bash
uv sync                 # install dependencies
scripts/dev.sh          # run at http://localhost:8000 with auto-reload
scripts/dev.sh --lan    # also reachable from phones on your Wi-Fi
uv run pytest           # run the tests
```

The database is created at `data/family.db` on first start, and the app applies any
pending migrations every time it starts. Settings can go in a `.env` file — see
`.env.example`.

To preview the wall screen without the hardware, open the app in Chrome, press F12, and use
device mode with a custom size such as 1280×800 (landscape) or 800×1280 (portrait).

## First run and the parent portal

On a fresh database, tap **Parents** on the wall (or open `/setup`) to create the first
parent and their passcode. From the parent portal you can add kids and other parents.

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
  routes/         wall.py (wall display), portal.py (setup, unlock, members)
  security.py     passcode hashing, lockouts, portal sessions
  deps.py         shared FastAPI dependencies (database, parent access)
  services.py     shared database queries
  config.py       settings (FC_* environment variables / .env)
  db.py           database engine and sessions (SQLite)
  models.py       database tables
  timeutil.py     UTC time helpers
  migrate.py      runs migrations on startup
  templates/      HTML pages (Jinja)
  static/         CSS and JavaScript
migrations/       Alembic database migrations
scripts/dev.sh    local development server
tests/            pytest tests
```

### Adding a database table or column

Edit `app/models.py`, then generate a migration:

```bash
uv run alembic revision --autogenerate -m "describe the change"
```
