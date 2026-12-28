# Releasing a new version

Families' calendars update to the newest **release**, not to every change on `main`.
A release is a version tag like `v1.2.0`, and the Updates page shows its notes from
`app/release_notes.json`.

1. Make sure `main` has what you want to ship, and the tests pass (`uv run pytest`).
2. Add the notes at the top of `app/release_notes.json`:

   ```json
   {
     "version": "1.2.0",
     "date": "2027-01-15",
     "notes": [
       "Bigger buttons on the wall.",
       "School days off show on the Week."
     ]
   }
   ```

   Two to four short lines a parent would care about. No GitHub, git, commits or branches.
3. Run `uv run python scripts/release.py 1.2.0`. It checks the notes, sets the version,
   commits and tags `v1.2.0`, and prints the push command.
4. Push the commit and the tag: `git push origin main v1.2.0`.

Calendars see it the next time someone taps Check for Updates (or overnight, if overnight
updates are on), or runs `deploy/pi/update.sh`. A change on `main` without a version tag never
reaches them.

Versions: until 1.0, every release stays on 0.9: 0.9.1, 0.9.2, 0.9.3 and so on, never 0.10.
The next big step after that is 1.0.0. From 1.0 on, bump the last number for fixes
(1.2.0 → 1.2.1) and the middle one for new things (1.2.1 → 1.3.0).

## Following every change (developers)

Set `FC_UPDATE_CHANNEL=main` in `.env` to update to the newest change on `main` instead of
the newest release.
