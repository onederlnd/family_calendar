"""Joining Wi-Fi from the touchscreen (the wall device only, FC_WIFI_SETUP=1). See app/wifi.py.

A brand-new box opens here before Welcome when it isn't online. Before the first parent exists
anyone at the screen may use it (it's a new box); after that only an unlocked parent, from
Parents -> App. If nobody can type on the screen, "Set Up From a Phone" starts a small Wi-Fi
network of the device's own that a phone joins to do the same page.
"""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app import wifi
from app.deps import get_db, redirect, require_parent
from app.routes.setup import _page
from app.services import active_parents, get_household

router = APIRouter()

NOTICES = {
    "joined": ("Connected.", "ok"),
    "hotspot_off": ("The setup network is off.", "ok"),
}


def enabled(request: Request) -> bool:
    return bool(request.app.state.settings.wifi_setup)


def needs_wifi(request: Request) -> bool:
    """A new box should join Wi-Fi before anything else."""
    return enabled(request) and wifi.available() and wifi.connected() is None


def _allowed(request: Request, db: Session) -> Response | None:
    """None if this person may change the Wi-Fi; otherwise where to send them."""
    if not enabled(request):
        return redirect("/")
    if active_parents(db):
        require_parent(request, db)  # raises PortalLocked: unlock, then come back
    return None


def _after(db: Session) -> str:
    if not active_parents(db):
        return "/setup?wifi=done"
    return "/portal/app" if get_household(db).setup_done else "/setup/kids"


def _wifi_page(request, db, *, pick: str = "", error: str | None = None, notice=None, status_code=200):
    state = request.app.state
    hotspot = getattr(state, "wifi_hotspot", None)
    if hotspot and not wifi.hotspot_on():
        hotspot = state.wifi_hotspot = None
    networks, scan_error = getattr(state, "wifi_networks", []), None
    if not hotspot:  # while the device runs its own network it can't look for others
        try:
            networks = state.wifi_networks = wifi.scan()
        except wifi.WifiError as exc:
            scan_error = str(exc)
    picked = next((n for n in networks if n.ssid == pick), None)
    return _page(request, "wifi", "welcome", household=get_household(db), networks=networks, pick=pick,
                 picked=picked, other=pick == "" and request.query_params.get("other") == "1",
                 connected=wifi.connected(), error=error or scan_error, notice=notice, hotspot=hotspot,
                 hotspot_ssid=wifi.HOTSPOT_SSID, hotspot_url=f"http://{wifi.HOTSPOT_ADDRESS}:8000/setup/wifi",
                 next_url=_after(db), status_code=status_code)


@router.get("/setup/wifi")
def wifi_step(request: Request, pick: str = "", notice: str | None = None, db: Session = Depends(get_db)):
    if (sent := _allowed(request, db)) is not None:
        return sent
    return _wifi_page(request, db, pick=pick, notice=NOTICES.get(notice or ""))


@router.post("/setup/wifi")
def wifi_join(request: Request, ssid: str = Form(""), password: str = Form(""), db: Session = Depends(get_db)):
    if (sent := _allowed(request, db)) is not None:
        return sent
    try:
        wifi.connect(ssid.strip(), password)
    except wifi.WifiError as exc:
        return _wifi_page(request, db, pick=ssid, error=str(exc), status_code=400)
    request.app.state.wifi_hotspot = None
    return redirect("/setup/wifi?notice=joined")


@router.post("/setup/wifi/hotspot")
def wifi_hotspot(request: Request, on: str = Form("1"), db: Session = Depends(get_db)):
    if (sent := _allowed(request, db)) is not None:
        return sent
    state = request.app.state
    if on != "1":
        wifi.stop_hotspot()
        state.wifi_hotspot = None
        return redirect("/setup/wifi?notice=hotspot_off")
    if not getattr(state, "wifi_networks", None):
        try:  # look first: once the setup network is on, the device can't look for others
            state.wifi_networks = wifi.scan()
        except wifi.WifiError:
            pass
    password = wifi.new_hotspot_password()
    try:
        wifi.start_hotspot(password)
    except wifi.WifiError as exc:
        return _wifi_page(request, db, error=str(exc), status_code=400)
    state.wifi_hotspot = {"password": password}
    return redirect("/setup/wifi")
