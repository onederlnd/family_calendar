"""Updates this copy from a terminal. deploy/pi/update.sh runs it, then restarts the app.

    python -m app.update_now             the newest finished version
    python -m app.update_now --newest    the newest change on main, finished or not
    python -m app.update_now --database  only says where the database is

Ends with 0 if it updated, 3 if there was nothing to do, and 1 if it couldn't.
"""

import logging
import sys
import time

from app.backup import database_file
from app.config import PROJECT_ROOT, get_settings
from app.update_trial import Trial
from app.updater import MAIN, UpdateError, Updater

NOTHING_TO_DO = 3


def main(args: list[str]) -> int:
    settings = get_settings()
    if args == ["--database"]:
        print(database_file(settings.database_url) or "")
        return 0
    if args not in ([], ["--newest"]):
        print(__doc__)
        return 1
    updater = Updater(PROJECT_ROOT, channel=MAIN if args else settings.update_channel,
                      trial=Trial(settings.database_url), restart=lambda: None)  # update.sh restarts it
    try:
        check = updater.check()
    except UpdateError as e:
        print(e)
        return 1
    if not check.newer:
        print(f"You have {check.current.version}. There's no newer version yet, so nothing was changed.")
        return NOTHING_TO_DO
    if check.problem:
        print(check.problem, check.details or "")
        return 1
    print(f"Updating from {check.current.version} to {check.newest.version}", flush=True)
    if not updater.start_install():
        print("Another update is already running.")
        return 1
    said = ""
    while updater.state == "running":
        if updater.message != said:
            said = updater.message
            print("   " + said, flush=True)
        time.sleep(0.2)
    if updater.state == "failed":
        print(updater.message)
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="   (%(message)s)")
    sys.exit(main(sys.argv[1:]))
