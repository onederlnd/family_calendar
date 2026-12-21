"""Cut a release: the version families' calendars update to.

    1. Add the new version's notes at the top of app/release_notes.json
       (2 to 4 short, friendly lines a parent would care about).
    2. uv run python scripts/release.py 1.0.0
    3. Push it (the script prints the command).

Checks the notes, sets app/version.py and pyproject.toml, commits, and tags v1.0.0.
Never pushes by itself.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(*args: str) -> str:
    return subprocess.run(args, cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def main(version: str) -> int:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        print("Give the version as three numbers, like 1.2.0")
        return 1
    if run("git", "rev-parse", "--abbrev-ref", "HEAD") != "main":
        print("Switch to main first.")
        return 1
    if run("git", "tag", "--list", f"v{version}"):
        print(f"v{version} already exists.")
        return 1
    notes = json.loads((ROOT / "app" / "release_notes.json").read_text())
    if not notes or notes[0].get("version") != version or not notes[0].get("notes"):
        print(f"Add notes for {version} at the top of app/release_notes.json first.")
        return 1
    for line in notes[0]["notes"]:
        if re.search(r"github|commit|branch|\bgit\b", line, re.IGNORECASE):
            print(f"Keep the notes for families (no GitHub, git, commits or branches): {line}")
            return 1

    version_py = ROOT / "app" / "version.py"
    version_py.write_text(re.sub(r'VERSION = "[^"]*"', f'VERSION = "{version}"', version_py.read_text()))
    pyproject = ROOT / "pyproject.toml"
    pyproject.write_text(re.sub(r'(?m)^version = "[^"]*"', f'version = "{version}"', pyproject.read_text(), count=1))
    run("uv", "lock", "--offline")
    run("git", "add", "app/version.py", "pyproject.toml", "uv.lock", "app/release_notes.json")
    run("git", "commit", "-q", "-m", f"Release {version}")
    run("git", "tag", "-a", f"v{version}", "-m", f"Version {version}")
    print(f"Tagged v{version}. To send it to every calendar:\n\n    git push origin main v{version}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]) if len(sys.argv) == 2 else (print(__doc__) or 1))
