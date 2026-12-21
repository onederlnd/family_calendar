"""Protections for a calendar on a home network: who it answers to, changes from other sites,
security headers, guessing passcodes in parallel, and private files."""

import os
import sqlite3
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.deps import safe_next
from app.guard import host_ok, same_site
from app.main import create_app
from tests.test_today import setup

NAMES = {"localhost", "familywall", "familywall.local", "calendar.example.com"}


@pytest.mark.parametrize("host", [
    "localhost:8000", "127.0.0.1:8000", "[::1]:8000", "192.168.1.50:8000", "10.0.0.7",
    "familywall:8000", "familywall.local:8000", "FamilyWall.Local", "familywall.tail1234.ts.net",
    "calendar.example.com", "testserver",
])
def test_answers_to_its_own_names(host):
    assert host_ok(host, NAMES)


@pytest.mark.parametrize("host", ["evil.example.com", "evil.example.com:8000", "localhost.evil.com", ""])
def test_ignores_other_names(host):
    """A site can point a name it owns at the calendar's address to read it ("DNS rebinding")."""
    assert not host_ok(host, NAMES)


def test_other_names_get_a_plain_refusal(client):
    resp = client.get("/", headers={"host": "rebind.attacker.example"})
    assert resp.status_code == 400 and resp.text == "Unknown address"
    assert client.get("/healthz", headers={"host": "192.168.1.50:8000"}).status_code == 200


def test_names_from_settings(settings):
    settings.allowed_hosts = "calendar.myhouse.net"
    settings.public_url = "https://wall.example.org"
    with TestClient(create_app(settings)) as c:
        assert c.get("/healthz", headers={"host": "calendar.myhouse.net"}).status_code == 200
        assert c.get("/healthz", headers={"host": "wall.example.org"}).status_code == 200
        assert c.get("/healthz", headers={"host": "other.example.org"}).status_code == 400


def test_same_site_rules():
    assert same_site({"sec-fetch-site": "same-origin"})
    assert same_site({"sec-fetch-site": "none"})  # typed in or a bookmark
    assert not same_site({"sec-fetch-site": "cross-site"})
    assert not same_site({"sec-fetch-site": "same-site"})  # another device's page on the same tailnet
    assert same_site({"origin": "http://localhost:8000", "host": "localhost:8000"})
    assert same_site({"origin": "https://wall.tail1.ts.net", "host": "wall.tail1.ts.net"})
    assert same_site({"origin": "https://wall.tail1.ts.net", "host": "wall.tail1.ts.net:443"})
    assert not same_site({"origin": "http://evil.example", "host": "localhost:8000"})
    assert not same_site({"origin": "null", "host": "localhost:8000"})
    assert same_site({"host": "localhost:8000"})  # scripts and older browsers send neither


def test_another_site_cant_press_the_walls_buttons(client, settings):
    setup(client)
    client.post("/lists/1/items", data={"text": "Milk"})
    for headers in ({"sec-fetch-site": "cross-site"}, {"origin": "http://evil.example"}):
        resp = client.post("/lists/items/1/delete", headers=headers)
        assert resp.status_code == 403
    db = settings.database_url.removeprefix("sqlite:///")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT text FROM list_item").fetchall() == [("Milk",)]
    # The calendar's own pages can
    assert client.post("/lists/items/1/delete", headers={"sec-fetch-site": "same-origin"}).status_code in (200, 303)
    # and reading is never blocked (links from other sites work)
    assert client.get("/", headers={"sec-fetch-site": "cross-site"}).status_code == 200


def test_security_headers(client):
    resp = client.get("/")
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["referrer-policy"] == "same-origin"
    csp = resp.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
    assert "https://accounts.google.com" in csp  # Connect goes on to Google's sign-in
    offline = client.get("/static/offline.html")
    assert "content-security-policy" not in offline.headers and offline.headers["x-frame-options"] == "DENY"


def test_pages_have_no_inline_scripts(client):
    """Scripts only from files, so the policy above can forbid any others."""
    setup(client)
    for url in ["/", "/week", "/chores", "/lists", "/guests", "/people/2", "/pets/2", "/portal", "/portal/updates"]:
        html = client.get(url).text
        assert "<script>" not in html and " onclick=" not in html, url


def test_no_public_map_of_the_app(client):
    for url in ["/docs", "/redoc", "/openapi.json"]:
        assert client.get(url).status_code == 404


@pytest.mark.parametrize("value", ["//evil.example", "/\\evil.example", "/\t/evil.example", "/\n/evil.example",
                                   "https://evil.example", "/ok\\..\\x"])
def test_going_back_never_leaves_the_site(value):
    assert safe_next(value) == "/"


def test_safe_next_keeps_our_own_pages():
    assert safe_next("/lists/3?x=1") == "/lists/3?x=1"


def test_guessing_all_at_once_still_hits_the_lockout(client, settings):
    """Wrong passcodes sent in parallel each count: five free tries, then a lockout."""
    setup(client)

    def guess(n):
        return client.post("/portal/unlock/1", data={"passcode": f"{n:04d}"}, follow_redirects=False).status_code

    with ThreadPoolExecutor(max_workers=12) as pool:
        codes = list(pool.map(guess, range(9000, 9030)))
    assert codes.count(401) == 4 and set(codes) <= {401, 429}  # never a server error
    db = settings.database_url.removeprefix("sqlite:///")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT failed_attempts FROM member WHERE id = 1").fetchone()[0] == 5


@pytest.mark.skipif(os.name == "nt", reason="Windows keeps a user's own folders private")
def test_the_database_and_key_are_private(tmp_path):
    from app.config import Settings

    data = tmp_path / "data"
    s = Settings(database_url=f"sqlite:///{data / 'family.db'}", timezone="America/New_York")
    with TestClient(create_app(s)) as c:
        setup(c)  # creates secret.key? not always: make sure there is one
    (data / "secret.key").touch()
    (data / "secret.key").chmod(0o644)
    (data / "family.db").chmod(0o644)
    data.chmod(0o755)
    with TestClient(create_app(s)):
        pass
    mode = lambda p: stat.S_IMODE(p.stat().st_mode)  # noqa: E731
    assert mode(data) == 0o700 and mode(data / "family.db") == 0o600 and mode(data / "secret.key") == 0o600


def test_huge_requests_are_refused(client):
    setup(client)
    big = "x" * (1024 * 1024 + 10)
    resp = client.post("/portal/unlock/1", data={"passcode": big})
    assert resp.status_code == 413

    def chunks():  # no length up front
        for _ in range(20):
            yield b"a=" + b"x" * 100_000

    resp = client.post("/portal/unlock/1", content=chunks(),
                       headers={"content-type": "application/x-www-form-urlencoded"})
    assert resp.status_code in (400, 413)  # cut off while the form is read
    assert client.get("/healthz").status_code == 200
    # A backup file may be bigger.
    resp = client.post("/portal/backups/restore-file", files={"file": ("x.db", b"z" * (2 * 1024 * 1024))})
    assert resp.status_code != 413


# ---------- Tailscale only (FC_ALLOWED_NETWORKS) ----------

def test_everyone_on_the_wifi_gets_in_by_default(settings):
    with TestClient(create_app(settings), client=("192.168.1.50", 50000)) as c:
        assert c.get("/healthz").status_code == 200


def test_tailscale_only_lets_in_tailscale_and_this_computer(settings):
    settings.allowed_networks = "tailscale"
    app = create_app(settings)
    for addr, ok in [("100.101.102.103", True), ("fd7a:115c:a1e0::1234", True), ("127.0.0.1", True),
                     ("::1", True), ("192.168.1.50", False), ("8.8.8.8", False), ("testclient", False)]:
        with TestClient(app, client=(addr, 50000)) as c:
            resp = c.get("/healthz")
            assert (resp.status_code == 200) is ok, addr
            if not ok:
                assert resp.status_code == 403 and "Tailscale" in resp.text


def test_extra_ranges_can_be_let_in(settings):
    from app.guard import allowed_networks, client_ok

    settings.allowed_networks = "tailscale, 192.168.1.0/24"
    nets = allowed_networks(settings)
    assert client_ok(("192.168.1.50", 1), nets) and not client_ok(("192.168.2.50", 1), nets)
    assert client_ok(("::ffff:100.64.0.9", 1), nets)
    settings.allowed_networks = ""
    assert allowed_networks(settings) is None and client_ok(None, None)
    settings.allowed_networks = "not-a-range"
    with pytest.raises(ValueError):
        allowed_networks(settings)
