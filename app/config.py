"""App settings, read from environment variables (prefix FC_) or a .env file."""

import os
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# Windows names its timezones its own way; these are the ones a family is likely to be in.
# (Windows "Eastern Standard Time" means Eastern time, daylight saving included.)
WINDOWS_ZONES = {
    "Eastern Standard Time": "America/New_York",
    "US Eastern Standard Time": "America/Indiana/Indianapolis",
    "Central Standard Time": "America/Chicago",
    "Mountain Standard Time": "America/Denver",
    "US Mountain Standard Time": "America/Phoenix",
    "Pacific Standard Time": "America/Los_Angeles",
    "Alaskan Standard Time": "America/Anchorage",
    "Hawaiian Standard Time": "Pacific/Honolulu",
    "Atlantic Standard Time": "America/Halifax",
    "Newfoundland Standard Time": "America/St_Johns",
    "Canada Central Standard Time": "America/Regina",
    "Central Standard Time (Mexico)": "America/Mexico_City",
    "GMT Standard Time": "Europe/London",
    "Greenwich Standard Time": "Atlantic/Reykjavik",
    "W. Europe Standard Time": "Europe/Berlin",
    "Romance Standard Time": "Europe/Paris",
    "Central Europe Standard Time": "Europe/Budapest",
    "Central European Standard Time": "Europe/Warsaw",
    "E. Europe Standard Time": "Europe/Chisinau",
    "FLE Standard Time": "Europe/Kiev",
    "GTB Standard Time": "Europe/Bucharest",
    "AUS Eastern Standard Time": "Australia/Sydney",
    "E. Australia Standard Time": "Australia/Brisbane",
    "Cen. Australia Standard Time": "Australia/Adelaide",
    "W. Australia Standard Time": "Australia/Perth",
    "New Zealand Standard Time": "Pacific/Auckland",
    "India Standard Time": "Asia/Kolkata",
    "China Standard Time": "Asia/Shanghai",
    "Tokyo Standard Time": "Asia/Tokyo",
    "Singapore Standard Time": "Asia/Singapore",
    "South Africa Standard Time": "Africa/Johannesburg",
    "E. South America Standard Time": "America/Sao_Paulo",
    "UTC": "UTC",
}


def windows_timezone() -> str | None:
    """The zone Windows is set to (Settings → Time & language), as a name like America/New_York."""
    try:
        import winreg  # only on Windows
    except ImportError:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation") as key:
            name = winreg.QueryValueEx(key, "TimeZoneKeyName")[0]
    except OSError:
        return None
    return WINDOWS_ZONES.get(str(name).rstrip("\x00").strip())


def system_timezone() -> str:
    """This computer's timezone (as set in Linux / Raspberry Pi OS, or in Windows), or UTC if
    unknown. FC_TIMEZONE in .env wins over this."""
    candidates = []
    try:
        candidates.append(Path("/etc/timezone").read_text().strip())
    except OSError:
        pass
    target = os.path.realpath("/etc/localtime")
    if "zoneinfo/" in target:
        candidates.append(target.split("zoneinfo/", 1)[1])
    candidates.append(windows_timezone())
    for name in filter(None, candidates):
        try:
            ZoneInfo(name)
            return name
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return "UTC"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FC_", env_file=PROJECT_ROOT / ".env", extra="ignore")

    database_url: str = f"sqlite:///{PROJECT_ROOT / 'data' / 'family.db'}"
    household_name: str = "Our Family"
    # Defaults to this computer's timezone; set FC_TIMEZONE to override.
    timezone: str = Field(default_factory=system_timezone)
    # Parent portal locks itself after this many idle minutes.
    portal_idle_minutes_wall: int = 2
    portal_idle_minutes_other: int = 15

    # Google Calendar (see docs/google-setup.md). Sync is off until a client ID is set.
    google_client_id: str = ""
    google_client_secret: str = ""
    # The address Google sends people back to after they sign in. Must match the
    # redirect URI registered with Google: {public_url}/portal/google/callback
    public_url: str = "http://localhost:8000"
    google_sync_minutes: int = 5  # 0 turns off background sync (tests)
    # Send Google sign-in back through the fixed return page (app/google_client.py RELAY_URL).
    # On by itself for the built-in client; set FC_GOOGLE_USE_RELAY=1 to use it with your own.
    google_use_relay: bool = False
    # Other names this computer is reached by (comma-separated), beyond its own name, any
    # address like 192.168.1.20, *.local and Tailscale names. See app/guard.py.
    allowed_hosts: str = ""
    # Who may open the calendar at all, by network: empty lets every device on the home Wi-Fi
    # in; "tailscale" lets in only the family's Tailscale devices (and this computer itself).
    # Also takes address ranges, comma-separated, like "tailscale, 192.168.1.0/24". See app/guard.py.
    allowed_networks: str = ""

    # The wall device (deploy/radxa) joins Wi-Fi from its touchscreen: a new box opens on a Wi-Fi
    # step when it isn't online, and Parents -> App gets a Wi-Fi page. Leave off on a computer.
    wifi_setup: bool = False
    # The wall device also sets its own clock's time zone from the weather town (app/clock_zone.py).
    set_clock_zone: bool = False

    # Updates: "release" (the newest version) for families; "main" follows every change (developers).
    update_channel: str = "release"
    # Send Feedback (Parents -> App -> About) goes here; empty uses FEEDBACK_EMAIL in app/feedback.py.
    feedback_email: str = ""

    # Backups (see app/backup.py). Empty backup_dir means data/backups next to the database.
    backup_dir: str = ""
    backup_keep: int = 14  # nightly copies to keep; 0 turns nightly backups off
    backup_hour: int = 3  # 3 AM

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
