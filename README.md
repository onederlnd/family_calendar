# Family Calendar

A self-hosted family hub for a Raspberry Pi touchscreen: a shared calendar with two-way
Google Calendar sync, chores that earn real dollars with parent approval, a parent portal
behind numeric passcodes, and shared lists. Phones use the same app in a browser.

Built with Python (FastAPI), SQLite, and server-rendered HTML with HTMX.

**Status:** step 1 of the build order done (project skeleton). See [PLAN.md](PLAN.md) for goals, decisions, data model, and build order.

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

## Project layout

```
app/
  main.py         FastAPI app and routes
  config.py       settings (FC_* environment variables / .env)
  db.py           database engine and sessions (SQLite)
  models.py       database tables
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
