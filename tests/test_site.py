"""The public web pages under docs/ (GitHub Pages): home and privacy policy."""

import re
from pathlib import Path

DOCS = Path(__file__).parent.parent / "docs"


def test_home_and_privacy_pages():
    home = (DOCS / "index.html").read_text()
    privacy = (DOCS / "privacy" / "index.html").read_text()
    assert "<title>Family Calendar</title>" in home and 'href="privacy/"' in home
    assert 'href="../site.css"' in privacy and "Google API Services User Data Policy" in privacy
    assert "Limited Use" in privacy and "[contact email]" in privacy  # for Randy to fill in
    for page in (home, privacy):
        assert not re.search(r"@[a-z0-9-]+\.(com|net|org)", page)  # no personal addresses
        assert "<script" not in page
    assert (DOCS / "site.css").is_file() and (DOCS / "oauth" / "index.html").is_file()
