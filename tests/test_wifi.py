"""Joining Wi-Fi from the touchscreen on the wall device (app/wifi.py, app/routes/wifi.py)."""

import subprocess

import pytest
from fastapi.testclient import TestClient

from app import wifi
from app.main import create_app
from tests.test_setup import through_you

SCAN = "\n".join([
    " :Home Net:82:WPA2",
    " :Home Net:40:WPA2",       # the same network seen twice: keep the stronger
    " :Cafe\\: Free:55:",       # an escaped ':' in the name, and no password
    " ::70:WPA2",               # hidden: no name to show
    " :Neighbor:20:WPA1 WPA2",
])


class FakeNmcli:
    """Stands in for nmcli: answers by command, and remembers every call."""

    def __init__(self, online: str | None = None):
        self.calls: list[list[str]] = []
        self.online = online
        self.hotspot = False
        self.join_error = ""

    def __call__(self, args, timeout=20):
        self.calls.append(args)
        out, code, err = "", 0, ""
        if args[-1] == "device" and "DEVICE,TYPE" in args:
            out = "wlan0:wifi\nlo:loopback\n"
        elif "TYPE,STATE,CONNECTION" in args:
            if self.hotspot:
                out = f"wifi:connected:{wifi.HOTSPOT_CONNECTION}\n"
            else:
                out = f"wifi:connected:{self.online}\n" if self.online else "wifi:disconnected:\n"
        elif "--active" in args:
            out = f"{wifi.HOTSPOT_CONNECTION}\n" if self.hotspot else ""
        elif "list" in args:
            out = SCAN
        elif "connect" in args:
            if self.join_error:
                code, err = 4, self.join_error
            else:
                self.online, self.hotspot = args[args.index("connect") + 1], False
        elif "hotspot" in args:
            self.hotspot = True
        elif args[:2] == ["connection", "down"]:
            self.hotspot = False
        return subprocess.CompletedProcess(args, code, out, err)


@pytest.fixture
def nm(monkeypatch):
    fake = FakeNmcli()
    monkeypatch.setattr(wifi, "_run", fake)
    return fake


@pytest.fixture
def device(settings, nm):
    settings.wifi_setup = True
    with TestClient(create_app(settings)) as c:
        yield c


def test_nmcli_lines_are_split_with_escapes():
    assert wifi.split_terse(r"*:My\:Net:80:WPA2") == ["*", "My:Net", "80", "WPA2"]
    assert wifi.split_terse(r" :back\\slash:5:") == [" ", "back\\slash", "5", ""]


def test_the_scan_keeps_each_named_network_once_strongest_first(nm):
    nets = wifi.scan()
    assert [n.ssid for n in nets] == ["Home Net", "Cafe: Free", "Neighbor"]
    assert nets[0].signal == 82 and nets[0].secure and nets[0].bars == 4
    assert not nets[1].secure and nets[2].bars == 1
    assert nm.calls[-1][-2:] == ["--rescan", "yes"]


def test_joining_passes_the_name_and_password_as_their_own_arguments(nm):
    wifi.connect("Home Net; rm -rf /", "pa ss$word")
    args = nm.calls[-1]
    assert args[args.index("connect") + 1] == "Home Net; rm -rf /" and args[-2:] == ["password", "pa ss$word"]
    wifi.connect("Cafe: Free")
    assert "password" not in nm.calls[-1]


@pytest.mark.parametrize("ssid, password, problem", [
    ("", "", "Pick a network."),
    ("x" * 33, "", "Pick a network."),
    ("Home", "short", "8 to 63"),
    ("Home", "p" * 64, "8 to 63"),
    ("Home", "line\nbreak", "character"),
])
def test_bad_names_and_passwords_never_reach_nmcli(nm, ssid, password, problem):
    with pytest.raises(wifi.WifiError, match=problem):
        wifi.connect(ssid, password)
    assert not any("connect" in c for c in nm.calls)


def test_a_wrong_password_says_so(nm):
    nm.join_error = "Error: Connection activation failed: Secrets were required, but not provided."
    with pytest.raises(wifi.WifiError, match="password didn't work"):
        wifi.connect("Home Net", "wrongpass")


def test_without_nmcli_there_is_no_wifi(monkeypatch):
    monkeypatch.setattr(wifi.shutil, "which", lambda _name: None)
    assert not wifi.available() and wifi.connected() is None
    with pytest.raises(wifi.WifiError):
        wifi.scan()


def test_a_computer_never_shows_the_wifi_step(client, nm):
    assert client.get("/setup").url.path == "/setup"
    assert client.get("/setup/wifi").url.path == "/setup"  # off unless FC_WIFI_SETUP
    assert nm.calls == []


def test_a_new_device_offline_opens_on_wifi_and_joins(device, nm):
    resp = device.get("/")
    assert resp.url.path == "/setup/wifi"
    assert "Join Your Wi-Fi" in resp.text and "Home Net" in resp.text and "Cafe: Free" in resp.text
    assert "Skip for Now" in resp.text and "Set Up From a Phone" in resp.text

    form = device.get("/setup/wifi", params={"pick": "Home Net"}).text
    assert 'name="password"' in form and 'value="Home Net"' in form

    resp = device.post("/setup/wifi", data={"ssid": "Home Net", "password": "correct horse"})
    assert "Connected to <strong>Home Net</strong>" in resp.text and 'href="/setup?wifi=done"' in resp.text
    assert device.get("/setup").url.path == "/setup"  # online now: Welcome as usual
    assert 'href="/setup/wifi"' in device.get("/setup").text


def test_an_open_network_needs_no_password_box(device, nm):
    assert 'name="password"' not in device.get("/setup/wifi", params={"pick": "Cafe: Free"}).text


def test_a_failed_join_stays_on_the_page_with_the_reason(device, nm):
    nm.join_error = "Error: 802-11-wireless-security.psk: property is invalid"
    resp = device.post("/setup/wifi", data={"ssid": "Home Net", "password": "wrongpass"})
    assert resp.status_code == 400 and "password didn&#39;t work" in resp.text and nm.online is None


def test_skipping_goes_on_to_welcome(device):
    assert "Welcome to Family Calendar" in device.get("/setup", params={"wifi": "done"}).text


def test_set_up_from_a_phone_runs_a_small_network_until_it_joins(device, nm):
    resp = device.post("/setup/wifi/hotspot", data={"on": "1"})
    assert nm.hotspot and wifi.HOTSPOT_SSID in resp.text and "10.42.0.1:8000/setup/wifi" in resp.text
    password = next(c for c in nm.calls if "hotspot" in c)[-1]
    assert len(password) == 8 and password in resp.text
    assert 'http-equiv="refresh"' in resp.text  # the wall moves on by itself
    # It looked for networks first, and the phone can still pick from them
    assert "Home Net" in resp.text and "Home Net" in device.get("/setup/wifi", params={"pick": "Home Net"}).text

    device.post("/setup/wifi", data={"ssid": "Home Net", "password": "correct horse"})
    assert ["connection", "down", wifi.HOTSPOT_CONNECTION] in nm.calls and not nm.hotspot
    assert "Connected to <strong>Home Net</strong>" in device.get("/setup/wifi").text


def test_the_phone_network_can_be_turned_off(device, nm):
    device.post("/setup/wifi/hotspot", data={"on": "1"})
    resp = device.post("/setup/wifi/hotspot", data={"on": "0"})
    assert not nm.hotspot and "setup network is off" in resp.text


def test_after_setup_only_a_parent_changes_the_wifi(device, nm):
    nm.online = "Home Net"
    through_you(device)
    assert device.get("/setup/wifi").url.path == "/setup/wifi"  # the new parent is unlocked
    device.cookies.clear()
    resp = device.post("/setup/wifi", data={"ssid": "Evil", "password": "12345678"}, follow_redirects=False)
    assert resp.status_code in (302, 303) and "/setup/wifi" not in resp.headers["location"]
    assert nm.online == "Home Net"
