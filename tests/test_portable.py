"""The app also runs on Windows, whose strftime rejects glibc-only flags like %-d and %-I."""
import re
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
# A "%-x" format flag; "{%-" (Jinja whitespace control) doesn't count.
DASH_FLAG = re.compile(r"(?<!\{)%-[a-zA-Z]")


def test_no_linux_only_date_formats():
    found = [
        f"{path.relative_to(APP.parent)}:{n}"
        for path in [*APP.rglob("*.py"), *APP.rglob("*.html")]
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if DASH_FLAG.search(line)
    ]
    assert not found, "Windows can't format these (use .day or the clock filter): " + ", ".join(found)
