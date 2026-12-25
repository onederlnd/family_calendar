"""Wi-Fi on the wall device, through NetworkManager's command-line tool (nmcli).

The device has no keyboard and no network cable, so the first setup screen joins Wi-Fi from
the touchscreen. Only the device image turns this on (FC_WIFI_SETUP=1); a computer running the
app never touches its own Wi-Fi.

The app runs as its own limited user. A polkit rule in the image (deploy/radxa) lets that user,
and no one else, scan, join a network and start the setup hotspot. Nothing here runs through
a shell: every value is passed to nmcli as its own argument.
"""

import secrets
import shutil
import subprocess
from dataclasses import dataclass

HOTSPOT_SSID = "FamilyCalendar-Setup"
HOTSPOT_CONNECTION = "fc-setup"
HOTSPOT_ADDRESS = "10.42.0.1"  # NetworkManager's own address for a hotspot it shares


@dataclass(frozen=True)
class Network:
    ssid: str
    signal: int  # 0-100
    secure: bool
    in_use: bool

    @property
    def bars(self) -> int:
        return 4 if self.signal >= 75 else 3 if self.signal >= 50 else 2 if self.signal >= 25 else 1


class WifiError(Exception):
    """Something went wrong talking to Wi-Fi; the message is for the family."""


def _run(args: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
    nmcli = shutil.which("nmcli")
    if nmcli is None:
        raise WifiError("This device can't change its Wi-Fi.")
    try:
        return subprocess.run([nmcli, *args], capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        raise WifiError("Wi-Fi took too long to answer. Try again.") from None


def split_terse(line: str) -> list[str]:
    """One line of `nmcli -t` output: fields split by ':', with '\\:' and '\\\\' escaped."""
    fields, field, escaped = [], [], False
    for ch in line:
        if escaped:
            field.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == ":":
            fields.append("".join(field))
            field = []
        else:
            field.append(ch)
    fields.append("".join(field))
    return fields


def _lines(result: subprocess.CompletedProcess) -> list[list[str]]:
    return [split_terse(line) for line in result.stdout.splitlines() if line.strip()]


def available() -> bool:
    """This device has Wi-Fi that NetworkManager runs."""
    try:
        return any(len(f) >= 2 and f[1] == "wifi" for f in _lines(_run(["-t", "-f", "DEVICE,TYPE", "device"])))
    except WifiError:
        return False


def hotspot_on() -> bool:
    try:
        return any(f and f[0] == HOTSPOT_CONNECTION
                   for f in _lines(_run(["-t", "-f", "NAME", "connection", "show", "--active"])))
    except WifiError:
        return False


def connected() -> str | None:
    """The network the device is on (Wi-Fi or a cable), or None. The setup hotspot doesn't count."""
    try:
        rows = _lines(_run(["-t", "-f", "TYPE,STATE,CONNECTION", "device"]))
    except WifiError:
        return None
    for f in rows:
        if len(f) >= 3 and f[0] in ("wifi", "ethernet") and f[1] == "connected" and f[2] != HOTSPOT_CONNECTION:
            return f[2]
    return None


def parse_scan(rows: list[list[str]]) -> list[Network]:
    best: dict[str, Network] = {}
    for f in rows:
        if len(f) < 4 or not f[1]:
            continue  # hidden networks have no name to show
        try:
            signal = int(f[2])
        except ValueError:
            signal = 0
        net = Network(ssid=f[1], signal=signal, secure=f[3] not in ("", "--"), in_use=f[0] == "*")
        old = best.get(net.ssid)
        if old is None or net.in_use or (net.signal > old.signal and not old.in_use):
            best[net.ssid] = net
    return sorted(best.values(), key=lambda n: (not n.in_use, -n.signal, n.ssid.lower()))


def scan() -> list[Network]:
    result = _run(["-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "yes"], timeout=30)
    if result.returncode != 0:
        raise WifiError("Couldn't look for Wi-Fi networks. Try again.")
    return parse_scan(_lines(result))


def check(ssid: str, password: str) -> str | None:
    """What's wrong with a network name and password, before trying them."""
    if not ssid or len(ssid.encode()) > 32:
        return "Pick a network."
    if password and not 8 <= len(password) <= 63:
        return "Wi-Fi passwords are 8 to 63 letters long. Check it and try again."
    if any(ord(c) < 32 for c in ssid + password):
        return "That has a character Wi-Fi can't use."
    return None


def connect(ssid: str, password: str = "") -> None:
    """Join a network. Raises WifiError with a message for the family."""
    problem = check(ssid, password)
    if problem:
        raise WifiError(problem)
    if hotspot_on():
        stop_hotspot()
    args = ["--wait", "45", "device", "wifi", "connect", ssid]
    if password:
        args += ["password", password]
    result = _run(args, timeout=60)
    if result.returncode == 0:
        return
    said = (result.stderr + result.stdout).lower()
    if "secrets were required" in said or "psk" in said or "802-1x" in said or "authentication" in said:
        raise WifiError("That password didn't work. Check it and try again.")
    if "no network with ssid" in said:
        raise WifiError(f"Couldn't find {ssid}. Move closer to the router, or check the name.")
    raise WifiError(f"Couldn't join {ssid}. Try again.")


def new_hotspot_password() -> str:
    return "".join(secrets.choice("23456789") for _ in range(8))  # easy to type on a phone


def start_hotspot(password: str) -> None:
    result = _run(["device", "wifi", "hotspot", "con-name", HOTSPOT_CONNECTION, "ssid", HOTSPOT_SSID,
                   "password", password], timeout=30)
    if result.returncode != 0:
        raise WifiError("Couldn't start the setup network. Try again.")


def stop_hotspot() -> None:
    _run(["connection", "down", HOTSPOT_CONNECTION])
