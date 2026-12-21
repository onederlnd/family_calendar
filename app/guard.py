"""Protections every request goes through, for a calendar that sits on a home network.

- Only answer to this computer's own names. A web page on another site can't point a name of
  its own at the calendar to read it ("DNS rebinding"): that name isn't one of these.
- Refuse changes (POST and the like) sent by a page on another site. The wall's buttons need
  no passcode, so without this, any site a family member opened could press them.
- Security headers: no showing the calendar inside another site's page, scripts only from the
  calendar itself.
- No huge requests: forms are small. Only restoring a backup file may send more.
- Optionally (FC_ALLOWED_NETWORKS=tailscale), only answer the family's Tailscale devices and
  this computer itself, not everything on the home Wi-Fi.
"""

import ipaddress
import socket
from urllib.parse import urlsplit

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import Settings

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
MAX_BODY = 1024 * 1024  # 1 MB: every form in the app is far smaller
BIG_BODY_PATHS = {"/portal/backups/restore-file": 210 * 1024 * 1024}  # a backup file
# Names that only ever mean a computer at home or on the family's Tailscale network.
LOCAL_SUFFIXES = (".local", ".localhost", ".ts.net", ".home.arpa", ".lan", ".internal")

CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",  # pages set colors and positions in style="..."
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "frame-ancestors 'none'",
    "form-action 'self' https://accounts.google.com",  # Connect goes on to Google's sign-in
])
HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"same-origin"),
]


# Tailscale gives each device an address in these ranges.
TAILSCALE_NETWORKS = ["100.64.0.0/10", "fd7a:115c:a1e0::/48"]


def allowed_networks(settings: Settings) -> list | None:
    """The address ranges let in, or None for everyone (the default)."""
    words = [w.strip().lower() for w in settings.allowed_networks.split(",") if w.strip()]
    if not words:
        return None
    nets = []
    for w in words:
        for net in (TAILSCALE_NETWORKS if w == "tailscale" else [w]):
            nets.append(ipaddress.ip_network(net, strict=False))  # a typo stops the app at startup
    return nets


def client_ok(client: tuple | None, nets: list | None) -> bool:
    """This computer itself always gets in (Tailscale's https link arrives from it too)."""
    if nets is None:
        return True
    try:
        addr = ipaddress.ip_address(client[0]) if client else None
    except ValueError:
        return False
    if addr is None:
        return False
    if getattr(addr, "ipv4_mapped", None):
        addr = addr.ipv4_mapped
    return addr.is_loopback or any(addr in n for n in nets if n.version == addr.version)


def _host_only(host: str) -> str:
    """"Familywall.local:8000" → "familywall.local"; "[::1]:8000" → "::1"."""
    host = host.strip().lower()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def allowed_hosts(settings: Settings) -> set[str]:
    names = {"localhost", "testserver"}
    try:
        me = socket.gethostname().lower()
        names |= {me, f"{me}.local"}
    except OSError:
        pass
    public = urlsplit(settings.public_url).hostname
    if public:
        names.add(public.lower())
    names |= {_host_only(h) for h in settings.allowed_hosts.split(",") if h.strip()}
    return names


def host_ok(host: str, names: set[str]) -> bool:
    host = _host_only(host).rstrip(".")
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True  # an address typed in (192.168.1.20): a rebinding attack needs a name
    except ValueError:
        pass
    return host in names or "." not in host or host.endswith(LOCAL_SUFFIXES)


def same_site(headers: dict[str, str]) -> bool:
    """Is this change coming from the calendar's own pages (or a script, which sends neither)?"""
    fetch_site = headers.get("sec-fetch-site")
    if fetch_site:
        # Not "same-site": another device's page on the same Tailscale network is same-site.
        return fetch_site in ("same-origin", "none")
    origin = headers.get("origin")
    if origin is None:
        return True  # older browsers and scripts; the parent cookie is still SameSite=Strict
    if origin == "null":
        return False
    netloc = urlsplit(origin).netloc.lower()
    host = headers.get("host", "").lower()
    default = ":443" if origin.startswith("https:") else ":80"
    return netloc.removesuffix(default) == host.removesuffix(default)


class TooBig(Exception):
    pass


def _capped(receive: Receive, limit: int) -> Receive:
    seen = 0

    async def capped():
        nonlocal seen
        message = await receive()
        if message["type"] == "http.request":
            seen += len(message.get("body", b""))
            if seen > limit:
                raise TooBig
        return message

    return capped


class Guard:
    def __init__(self, app: ASGIApp, settings: Settings):
        self.app = app
        self.names = allowed_hosts(settings)
        self.nets = allowed_networks(settings)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if not client_ok(scope.get("client"), self.nets):
            return await PlainTextResponse("This calendar only opens over the family's Tailscale.",
                                           status_code=403)(scope, receive, send)
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        if not host_ok(headers.get("host", ""), self.names):
            return await PlainTextResponse("Unknown address", status_code=400)(scope, receive, send)
        if scope["method"] not in SAFE_METHODS and not same_site(headers):
            return await PlainTextResponse("Not allowed from another site", status_code=403)(scope, receive, send)

        limit = BIG_BODY_PATHS.get(scope["path"], MAX_BODY)
        try:
            length = int(headers.get("content-length") or 0)
        except ValueError:
            length = limit + 1
        if length > limit:
            return await PlainTextResponse("Too big", status_code=413)(scope, receive, send)
        if scope["method"] not in SAFE_METHODS:
            receive = _capped(receive, limit)  # also when it doesn't say its length up front

        page = not scope["path"].startswith("/static/")  # static files: offline.html runs its own script

        async def add_headers(message):
            if message["type"] == "http.response.start":
                extra = list(HEADERS)
                if page:
                    extra.append((b"content-security-policy", CSP.encode()))
                message["headers"] = list(message.get("headers", [])) + extra
            await send(message)

        started = False

        async def send_tracked(message):
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await add_headers(message)

        try:
            await self.app(scope, receive, send_tracked)
        except TooBig:
            if not started:
                await PlainTextResponse("Too big", status_code=413)(scope, receive, send)
