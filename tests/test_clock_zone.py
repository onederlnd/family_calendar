"""The family's time zone: from the weather town, or picked in Parents -> App (app/clock_zone.py)."""

import subprocess

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import clock_zone
from app.main import create_app
from tests.test_home_touches import FakeWeather, rows, setup

ILLINOIS = "Springfield, Illinois, United States|39.8|-89.65|America/Chicago"


@pytest.fixture
def timedatectl(monkeypatch):
    calls = []
    real_run = subprocess.run

    def run(args, **kw):  # only timedatectl; the rest of the app (git for Updates) runs as usual
        if args[0] != "/usr/bin/timedatectl":
            return real_run(args, **kw)
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    real_which = clock_zone.shutil.which
    monkeypatch.setattr(clock_zone.shutil, "which",
                        lambda name, *a, **kw: "/usr/bin/timedatectl" if name == "timedatectl" else real_which(name, *a, **kw))
    monkeypatch.setattr(clock_zone.subprocess, "run", run)
    return calls


def start(settings, **flags):
    for k, v in flags.items():
        setattr(settings, k, v)
    fake = FakeWeather()
    client = TestClient(create_app(settings, weather_transport=httpx2.MockTransport(fake.handle)))
    client.__enter__()
    setup(client)
    return client


def test_a_picked_place_carries_its_zone():
    assert clock_zone.parse_place(ILLINOIS) == ("Springfield, Illinois, United States", 39.8, -89.65, "America/Chicago")
    assert clock_zone.parse_place("Paris, France|48.8|2.3")[3] is None  # an older page
    assert clock_zone.parse_place("Somewhere|1|2|Not/AZone")[3] is None
    with pytest.raises(ValueError):
        clock_zone.parse_place("no place")


def test_the_search_list_includes_each_towns_zone(settings):
    client = start(settings)
    html = client.post("/portal/weather/search", data={"q": "Springfield"}).text
    assert 'value="Springfield, Illinois, United States|39.8|-89.65|America/Chicago"' in html


def test_on_the_wall_device_the_weather_town_sets_the_zone_and_the_clock(settings, timedatectl):
    settings.timezone = "UTC"
    client = start(settings, set_clock_zone=True)
    client.post("/portal/weather", data={"place": ILLINOIS, "units": "F"})
    assert rows(settings, "SELECT timezone FROM household") == [("America/Chicago",)]
    assert timedatectl == [["/usr/bin/timedatectl", "set-timezone", "America/Chicago"]]


def test_in_setup_too(settings, timedatectl):
    settings.timezone = "UTC"
    client = start(settings, set_clock_zone=True)
    client.post("/setup/weather", data={"place": ILLINOIS, "units": "F"})
    assert rows(settings, "SELECT timezone FROM household") == [("America/Chicago",)]


def test_a_computer_keeps_its_own_zone_and_clock(settings, timedatectl):
    client = start(settings)  # America/New_York, from the computer
    client.post("/portal/weather", data={"place": ILLINOIS, "units": "F"})
    assert rows(settings, "SELECT timezone FROM household") == [("America/New_York",)] and timedatectl == []


def test_a_computer_still_on_utc_takes_the_towns_zone_but_not_its_clock(settings, timedatectl):
    settings.timezone = "UTC"
    client = start(settings)
    client.post("/portal/weather", data={"place": ILLINOIS, "units": "F"})
    assert rows(settings, "SELECT timezone FROM household") == [("America/Chicago",)] and timedatectl == []


def test_parents_pick_the_zone_on_the_wall_screen_page(settings, timedatectl):
    client = start(settings, set_clock_zone=True)
    page = client.get("/portal/app").text
    assert 'action="/portal/timezone"' in page and '<option value="America/New_York" selected>New York</option>' in page
    client.post("/portal/timezone", data={"zone": "Europe/Amsterdam"})
    assert rows(settings, "SELECT timezone FROM household") == [("Europe/Amsterdam",)]
    assert timedatectl[-1][-1] == "Europe/Amsterdam" and settings.timezone == "Europe/Amsterdam"
    client.post("/portal/timezone", data={"zone": "Mars/Base"})
    assert rows(settings, "SELECT timezone FROM household") == [("Europe/Amsterdam",)]


def test_the_zone_picker_needs_a_parent(settings):
    client = start(settings)
    client.cookies.clear()
    client.post("/portal/timezone", data={"zone": "Europe/Amsterdam"}, follow_redirects=False)
    assert rows(settings, "SELECT timezone FROM household") == [("America/New_York",)]
