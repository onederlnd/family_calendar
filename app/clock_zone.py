"""The family's time zone: set from the weather town, or picked in Parents -> App -> Wall Screen.

The household's time zone decides what "today" and every clock on the wall mean. A computer
running the app starts on the computer's own zone. The wall device (deploy/radxa) starts on UTC,
so there (FC_SET_CLOCK_ZONE=1) the town picked for the weather also sets the device's own clock
zone, through timedatectl; a polkit rule in the image lets only the app's user do that.
"""

import logging
import shutil
import subprocess
from functools import lru_cache
from zoneinfo import available_timezones

log = logging.getLogger(__name__)


@lru_cache
def all_zones() -> frozenset[str]:
    return frozenset(z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/", "US/")))


def valid(zone: str | None) -> bool:
    return bool(zone) and (zone in all_zones() or zone == "UTC")


def grouped() -> list[tuple[str, list[tuple[str, str]]]]:
    """For a picker: [("America", [("America/New_York", "New York"), ...]), ...]."""
    groups: dict[str, list[tuple[str, str]]] = {}
    for zone in sorted(all_zones()):
        region, _, place = zone.partition("/")
        groups.setdefault(region, []).append((zone, place.replace("_", " ").replace("/", " / ")))
    return sorted(groups.items())


def parse_place(value: str) -> tuple[str, float, float, str | None]:
    """A picked place from the search list, "label|lat|lon|zone" (older pages leave out the
    zone). Raises ValueError if it isn't one."""
    parts = value.split("|")
    if len(parts) == 3:
        parts.append("")
    if len(parts) != 4:
        raise ValueError(value)
    label, lat, lon, zone = parts
    return label, float(lat), float(lon), zone if valid(zone) else None


def set_system_zone(zone: str) -> bool:
    """Set this device's own clock zone. Only the wall device does this."""
    tool = shutil.which("timedatectl")
    if tool is None:
        return False
    try:
        result = subprocess.run([tool, "set-timezone", zone], capture_output=True, text=True, timeout=15, check=False)
    except subprocess.TimeoutExpired:
        return False
    if result.returncode != 0:
        log.warning("Couldn't set the device's time zone to %s: %s", zone, result.stderr.strip())
    return result.returncode == 0


def apply(settings, household, zone: str) -> bool:
    """Use this zone for the family (and the device's clock, on the wall device). True if it changed."""
    if not valid(zone) or household.timezone == zone:
        return False
    household.timezone = zone
    settings.timezone = zone  # what the app uses before the household is read (dates in lists)
    if settings.set_clock_zone:
        set_system_zone(zone)
    return True


def from_town(settings, household, zone: str | None) -> bool:
    """The weather town's zone becomes the family's on the wall device, or when nothing better is
    known (a box still on UTC). A computer keeps its own zone otherwise."""
    if zone and (settings.set_clock_zone or household.timezone == "UTC"):
        return apply(settings, household, zone)
    return False
