"""Weather for the wall's header, from Open-Meteo (free, no account or key needed).

Only the household's chosen place (latitude and longitude) is sent. Results are kept for
30 minutes, and an old result is shown for a few hours if the service can't be reached.
"""

import threading
import time
from dataclasses import dataclass

import httpx2

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FRESH_SECONDS = 30 * 60
STALE_SECONDS = 3 * 3600  # still show an old reading this long if Open-Meteo is unreachable
RETRY_SECONDS = 5 * 60  # after a failure, wait this long before asking again


class WeatherError(Exception):
    """Something friendly to show a parent."""


# WMO weather codes, grouped: (word, emoji by day, emoji by night)
_KINDS = [
    ({0}, "clear", "sunny", "☀️", "🌙"),
    ({1, 2}, "partly", "partly cloudy", "⛅", "☁️"),
    ({3}, "cloudy", "cloudy", "☁️", "☁️"),
    ({45, 48}, "fog", "foggy", "🌫️", "🌫️"),
    ({51, 53, 55, 56, 57}, "drizzle", "drizzly", "🌦️", "🌧️"),
    ({61, 63, 65, 66, 67, 80, 81, 82}, "rain", "rainy", "🌧️", "🌧️"),
    ({71, 73, 75, 77, 85, 86}, "snow", "snowy", "❄️", "❄️"),
    ({95, 96, 99}, "storm", "stormy", "⛈️", "⛈️"),
]


def describe(code: int, is_day: bool) -> tuple[str, str, str]:
    """(kind, adjective, emoji) for a weather code."""
    for codes, kind, word, day_icon, night_icon in _KINDS:
        if code in codes:
            if kind == "clear" and not is_day:
                return kind, "clear", night_icon
            return kind, word, day_icon if is_day else night_icon
    return "cloudy", "cloudy", "☁️"


def tip(kind: str, temp: float, units: str) -> str:
    f = temp if units == "F" else temp * 9 / 5 + 32
    if kind == "snow":
        return "Bundle up!"
    if kind == "storm":
        return "A cozy day inside!"
    if kind in ("rain", "drizzle"):
        return "Grab an umbrella!"
    if f <= 40:
        return "Wear a warm coat!"
    if f >= 88:
        return "Stay cool and drink water!"
    if kind == "clear" and 60 <= f <= 85:
        return "A great day to play outside!"
    return ""


@dataclass
class Reading:
    temp: int
    high: int
    low: int
    kind: str
    word: str
    emoji: str
    is_day: bool
    units: str

    def as_json(self) -> dict:
        later = f"Up to {self.high}° today" if self.is_day else f"Down to {self.low}° tonight"
        hint = tip(self.kind, self.temp, self.units)
        return {
            "ok": True,
            "temp": self.temp,
            "emoji": self.emoji,
            "kind": self.kind,
            "headline": f"{self.temp}° and {self.word}",
            "detail": f"{hint} {later}".strip(),
        }


class WeatherService:
    def __init__(self, http: httpx2.Client):
        self.http = http
        self._lock = threading.Lock()
        self._cache: dict[tuple, tuple[float, Reading]] = {}
        self._failed_at: dict[tuple, float] = {}

    def current(self, lat: float, lon: float, units: str, timezone: str) -> Reading | None:
        key = (round(lat, 3), round(lon, 3), units)
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(key)
            if cached and now - cached[0] < FRESH_SECONDS:
                return cached[1]
            if now - self._failed_at.get(key, -RETRY_SECONDS) < RETRY_SECONDS:
                return cached[1] if cached and now - cached[0] < STALE_SECONDS else None
        try:
            reading = self._fetch(lat, lon, units, timezone)
        except (httpx2.HTTPError, ValueError, KeyError, TypeError, IndexError):
            with self._lock:
                self._failed_at[key] = now
            return cached[1] if cached and now - cached[0] < STALE_SECONDS else None
        with self._lock:
            self._cache[key] = (now, reading)
            self._failed_at.pop(key, None)
        return reading

    def _fetch(self, lat: float, lon: float, units: str, timezone: str) -> Reading:
        resp = self.http.get(
            FORECAST_URL,
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,weather_code,is_day",
                "daily": "temperature_2m_max,temperature_2m_min",
                "temperature_unit": "fahrenheit" if units == "F" else "celsius",
                "timezone": timezone,
                "forecast_days": 1,
            },
            timeout=6,
        )
        resp.raise_for_status()
        data = resp.json()
        cur = data["current"]
        is_day = bool(cur.get("is_day", 1))
        kind, word, emoji = describe(int(cur["weather_code"]), is_day)
        return Reading(
            temp=round(cur["temperature_2m"]),
            high=round(data["daily"]["temperature_2m_max"][0]),
            low=round(data["daily"]["temperature_2m_min"][0]),
            kind=kind, word=word, emoji=emoji, is_day=is_day, units=units,
        )

    def search(self, name: str) -> list[dict]:
        """Places matching a name, for the parent portal: [{"label", "lat", "lon"}]."""
        try:
            resp = self.http.get(GEOCODE_URL, params={"name": name, "count": 6, "language": "en", "format": "json"}, timeout=6)
            resp.raise_for_status()
            results = resp.json().get("results") or []
        except (httpx2.HTTPError, ValueError) as e:
            raise WeatherError("Couldn't reach the weather service. Check the internet connection and try again.") from e
        places = []
        for r in results:
            parts = [r.get("name"), r.get("admin1"), r.get("country")]
            label = ", ".join(p for i, p in enumerate(parts) if p and p not in parts[:i])
            places.append({"label": label[:120], "lat": float(r["latitude"]), "lon": float(r["longitude"])})
        return places
