#!/usr/bin/env bash
# Updates Family Calendar to the newest finished version and restarts it.
#   /opt/family-calendar/deploy/pi/update.sh
#   /opt/family-calendar/deploy/pi/update.sh --newest   the newest change, finished or not
#
# The new version is first tried next to the running one, with a copy of the database. If that
# goes wrong, nothing changes. If it doesn't answer after the restart, the old version comes back.
set -euo pipefail

answers() {
  for _ in $(seq 1 120); do
    if curl -fsS -o /dev/null http://localhost:8000/healthz 2>/dev/null; then return 0; fi
    sleep 1
  done
  return 1
}

# Which upgrade the database is at, or "?" if it can't be read.
database_version() {
  "${AS_APP[@]}" .venv/bin/python - "$DATABASE" <<'PY' 2>/dev/null || echo "?"
import os, sqlite3, sys
assert os.path.exists(sys.argv[1])
print(sqlite3.connect(sys.argv[1]).execute("SELECT version_num FROM alembic_version").fetchone()[0])
PY
}

main() {
  APP_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
  cd "$APP_DIR"
  OWNER="$(stat -c %U "$APP_DIR")"
  if [[ "$OWNER" != "$(id -un)" ]]; then
    AS_APP=(sudo -u "$OWNER" -H)   # the folder belongs to the app's own user (familycal)
    UV=/usr/local/bin/uv
  else
    AS_APP=(env)                   # an older install in your own folder
    UV="$(command -v uv || echo "$HOME/.local/bin/uv")"
  fi

  exec 9<"$APP_DIR/deploy/pi"      # held until this script ends, also if it's stopped
  if ! flock -n 9; then
    echo "Another update is already running."
    exit 1
  fi

  OLD="$("${AS_APP[@]}" git rev-parse HEAD)"
  DATABASE="$("${AS_APP[@]}" .venv/bin/python -m app.update_now --database)"
  DATABASE_WAS="$(database_version)"

  echo "==> Looking for a new version"
  local code=0
  "${AS_APP[@]}" .venv/bin/python -m app.update_now "$@" || code=$?
  if [[ $code == 3 ]]; then exit 0; fi
  if [[ $code != 0 ]]; then
    echo "Not updated. The calendar keeps running the version it has." >&2
    exit 1
  fi

  echo "==> Restarting"
  sudo systemctl restart family-calendar
  if answers; then
    echo "Updated and running. The wall reloads itself within a minute."
    exit 0
  fi

  echo "==> The new version doesn't answer" >&2
  sudo systemctl stop family-calendar
  local now
  now="$(database_version)"
  if [[ "$now" == "?" || "$now" != "$DATABASE_WAS" ]]; then
    # The old version can't use an upgraded database, and putting the backup back could lose
    # something new. So a person decides.
    sudo systemctl start family-calendar
    echo "The database was already upgraded, so the old version can't just come back." >&2
    echo "Nothing is lost: the copy from before is in $(dirname "$DATABASE")/backups (its name ends in before-upgrade.db)," >&2
    echo "unless you set another backup folder. See \"If an update goes wrong\" in docs/pi-setup.md." >&2
    exit 1
  fi
  echo "==> Bringing back the version you had" >&2
  "${AS_APP[@]}" git rev-parse HEAD | "${AS_APP[@]}" tee data/update-failed >/dev/null   # so it isn't tried again tonight
  "${AS_APP[@]}" git reset --quiet --hard "$OLD"
  "${AS_APP[@]}" "$UV" sync --frozen --no-dev || true
  sudo systemctl start family-calendar
  if answers; then
    echo "The new version didn't work, so the one you had is back and running." >&2
  else
    echo "The old version is back, but it doesn't answer either." >&2
  fi
  echo "See: journalctl -u family-calendar -n 50" >&2
  exit 1
}

main "$@"   # everything is read before it starts, because an update replaces this file
