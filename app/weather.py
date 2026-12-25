"""Weather for the wall's header, from Open-Meteo (free, no account or key needed), plus
official warnings from the US National Weather Service for places in the US.

Only the household's chosen place (latitude and longitude) is sent. Results are kept for
30 minutes, and an old result is shown for a few hours if the service can't be reached.

Heads-ups ("Wear a Coat!") come from the forecast for the school-run hours of today and
tomorrow; the thresholds are the constants below, in °F and mph.
"""

import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import httpx2

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
ALERTS_URL = "https://api.weather.gov/alerts/active"
ALERTS_AGENT = "FamilyCalendar/1.0"  # the Weather Service asks for a User-Agent; nothing personal
ALERTS_FRESH_SECONDS = 10 * 60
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


# Heads-ups for getting out the door: what the morning (MORNING_HOURS) looks like.
MORNING_HOURS = range(7, 10)  # 7, 8 and 9 AM: breakfast, the bus, the walk to school
COLD_F = 40  # feels like this or colder
VERY_COLD_F = 20
HOT_F = 85  # the day's high
RAIN_PCT = 50  # chance of rain
WINDY_MPH = 25
HIGH_UV = 8  # the day's highest UV index
EVENING_HOUR = 17  # from 5 PM, look ahead to tomorrow morning
SNOW_CODES = {71, 73, 75, 77, 85, 86}
STORM_CODES = {95, 96, 99}
WET_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82} | STORM_CODES


def _f(temp: float, units: str) -> float:
    return temp if units == "F" else temp * 9 / 5 + 32


def morning_tips(hours: list[dict], high: float | None, uv: float | None, units: str) -> list[dict]:
    """[{"emoji", "text"}] for one morning. hours: the forecast's rows for MORNING_HOURS, each
    with feels, code, rain, wind and snow."""
    tips = []
    if not hours:
        return tips
    feels = [h["feels"] for h in hours if h.get("feels") is not None]
    codes = {h.get("code") for h in hours}
    rain = max((h.get("rain") or 0 for h in hours), default=0)
    wind = max((h.get("wind") or 0 for h in hours), default=0)
    wind_mph = wind if units == "F" else wind / 1.609
    coldest = _f(min(feels), units) if feels else None
    snow = bool(codes & SNOW_CODES) or any((h.get("snow") or 0) > 0 for h in hours)
    if coldest is not None and coldest < VERY_COLD_F:
        tips.append({"emoji": "🧤", "text": "Hat and Gloves!"})
    if coldest is not None and coldest < COLD_F:
        tips.append({"emoji": "🧥", "text": "Wear a Coat!"})
    if snow:
        tips.append({"emoji": "🥾", "text": "Snow Boots!"})
    if codes & STORM_CODES:
        tips.append({"emoji": "⛈️", "text": "Storms Around"})
    elif not snow and (rain >= RAIN_PCT or codes & WET_CODES):
        tips.append({"emoji": "☂️", "text": "Bring an Umbrella"})
    if wind_mph >= WINDY_MPH:
        tips.append({"emoji": "💨", "text": "Windy Out!"})
    if high is not None and _f(high, units) > HOT_F:
        tips.append({"emoji": "💧", "text": "Drink Water"})
    if uv is not None and uv >= HIGH_UV:
        tips.append({"emoji": "🧴", "text": "Sunscreen!"})
    return tips


def _mornings(data: dict) -> dict[str, list[dict]]:
    """{"2026-12-13": [hour rows for 7–9 AM], ...} from the hourly forecast."""
    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []
    col = lambda name: hourly.get(name) or []  # noqa: E731
    feels, codes, rain, wind, snow = (col("apparent_temperature"), col("weather_code"),
                                      col("precipitation_probability"), col("wind_speed_10m"), col("snowfall"))
    at = lambda xs, i: xs[i] if i < len(xs) else None  # noqa: E731
    out: dict[str, list[dict]] = {}
    for i, t in enumerate(times):
        if int(t[11:13]) in MORNING_HOURS:
            out.setdefault(t[:10], []).append({"feels": at(feels, i), "code": at(codes, i), "rain": at(rain, i),
                                               "wind": at(wind, i), "snow": at(snow, i)})
    return out


SEVERITY = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3}


def parse_alerts(data: dict) -> list[dict]:
    """The Weather Service's active alerts, worst first: [{"event", "severity", "headline", "text"}]."""
    out = []
    for f in (data.get("features") or [])[:8]:
        p = f.get("properties") or {}
        if not p.get("event") or p.get("status", "Actual") != "Actual":
            continue
        text = "\n\n".join(x.strip() for x in (p.get("description"), p.get("instruction")) if x and x.strip())
        out.append({"event": p["event"][:80], "severity": p.get("severity") or "Unknown",
                    "headline": (p.get("headline") or "")[:200], "text": text[:3000]})
    out.sort(key=lambda a: SEVERITY.get(a["severity"], 4))
    return out


def in_us(lat: float, lon: float) -> bool:
    """Roughly: the US, Alaska, Hawaii, Puerto Rico and the Pacific territories."""
    return (15 <= lat <= 72 and -180 <= lon <= -64) or (13 <= lat <= 21 and 144 <= lon <= 146)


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
    # The forecast view (tap the weather circle). Empty when the service didn't send them.
    feels: int | None = None
    wind: int | None = None
    sunrise: str = ""
    sunset: str = ""
    hours: list[dict] = field(default_factory=list)  # next 12 hours: time, emoji, temp, rain
    days: list[dict] = field(default_factory=list)  # next 7 days: name, emoji, high, low, rain
    # Heads-ups by date ("2026-12-13"): [{"emoji", "text"}] for that morning.
    tips_by_day: dict[str, list[dict]] = field(default_factory=dict)

    def heads_up(self, now: datetime) -> list[dict]:
        """Today's and tomorrow's heads-ups, [{"day", "emoji", "text"}]. From EVENING_HOUR, just
        tomorrow's, so the family can get ready the night before."""
        today = now.date()
        days = [("Tomorrow", today + timedelta(days=1))]
        if now.hour < EVENING_HOUR:
            days.insert(0, ("Today", today))
        out, seen = [], set()
        for label, d in days:
            for t in self.tips_by_day.get(d.isoformat(), []):
                if label == "Tomorrow" and t["text"] in seen:
                    continue  # already on today's list
                seen.add(t["text"])
                out.append({"day": label, **t})
        return out

    def as_json(self, now: datetime | None = None) -> dict:
        later = f"Up to {self.high}° today" if self.is_day else f"Down to {self.low}° tonight"
        hint = tip(self.kind, self.temp, self.units)
        return {
            "ok": True,
            "temp": self.temp,
            "emoji": self.emoji,
            "kind": self.kind,
            "word": self.word,
            "headline": f"{self.temp}° and {self.word}",
            "detail": f"{hint} {later}".strip(),
            "tip": hint,
            "high": self.high,
            "low": self.low,
            "feels": self.feels,
            "wind": self.wind,
            "wind_unit": "mph" if self.units == "F" else "km/h",
            "sunrise": self.sunrise,
            "sunset": self.sunset,
            "hours": self.hours,
            "days": self.days,
            "heads_up": self.heads_up(now) if now else [],
        }


def _clock(stamp: str, minutes: bool = True) -> str:
    """"2026-12-13T15:00" → "3 PM"; with minutes, "7:42 AM"."""
    t = datetime.fromisoformat(stamp)
    hour = (t.hour % 12) or 12
    mins = f":{t.minute:02d}" if minutes and t.minute else ""
    return f"{hour}{mins} {'AM' if t.hour < 12 else 'PM'}"


def _hours(data: dict, now: str) -> list[dict]:
    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []
    this_hour = now[:13]  # "2026-12-13T15"
    start = next((i for i, t in enumerate(times) if t[:13] >= this_hour), None)
    if start is None:
        return []
    rain = hourly.get("precipitation_probability") or []
    out = []
    for i in range(start, min(start + 12, len(times))):
        _, _, emoji = describe(int(hourly["weather_code"][i]), bool(hourly.get("is_day", [1] * len(times))[i]))
        out.append({
            "time": "Now" if i == start else _clock(times[i], minutes=False),
            "emoji": emoji,
            "temp": round(hourly["temperature_2m"][i]),
            "rain": rain[i] if i < len(rain) and rain[i] is not None else None,
        })
    return out


def _days(daily: dict) -> list[dict]:
    times = daily.get("time") or []
    codes = daily.get("weather_code") or []
    rain = daily.get("precipitation_probability_max") or []
    out = []
    for i, day in enumerate(times[:7]):
        if i >= len(codes):
            break
        _, word, emoji = describe(int(codes[i]), True)
        out.append({
            "name": "Today" if i == 0 else date.fromisoformat(day).strftime("%a"),
            "emoji": emoji,
            "word": word,
            "high": round(daily["temperature_2m_max"][i]),
            "low": round(daily["temperature_2m_min"][i]),
            "rain": rain[i] if i < len(rain) and rain[i] is not None else None,
        })
    return out


class WeatherService:
    def __init__(self, http: httpx2.Client):
        self.http = http
        self._lock = threading.Lock()
        self._cache: dict[tuple, tuple[float, Reading]] = {}
        self._failed_at: dict[tuple, float] = {}
        self._alerts: dict[tuple, tuple[float, list[dict]]] = {}

    def alerts(self, lat: float, lon: float) -> list[dict]:
        """Active official warnings for the place, from the US Weather Service. An empty list
        outside the US, or when it can't be reached (an older answer is kept for a while)."""
        if not in_us(lat, lon):
            return []
        key = (round(lat, 4), round(lon, 4))
        now = time.monotonic()
        with self._lock:
            cached = self._alerts.get(key)
            if cached and now - cached[0] < ALERTS_FRESH_SECONDS:
                return cached[1]
        try:
            resp = self.http.get(ALERTS_URL, params={"point": f"{key[0]},{key[1]}"}, timeout=5,
                                 headers={"User-Agent": ALERTS_AGENT, "Accept": "application/geo+json"})
            resp.raise_for_status()
            found = parse_alerts(resp.json())
        except (httpx2.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            stale = cached[1] if cached and now - cached[0] < STALE_SECONDS else []
            with self._lock:  # try again in RETRY_SECONDS, not on every request
                self._alerts[key] = (now - ALERTS_FRESH_SECONDS + RETRY_SECONDS, stale)
            return stale
        with self._lock:
            self._alerts[key] = (now, found)
        return found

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
                "current": "temperature_2m,weather_code,is_day,apparent_temperature,wind_speed_10m",
                "hourly": "temperature_2m,weather_code,precipitation_probability,is_day,"
                          "apparent_temperature,wind_speed_10m,snowfall",
                "daily": "temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max,"
                         "sunrise,sunset,uv_index_max",
                "temperature_unit": "fahrenheit" if units == "F" else "celsius",
                "wind_speed_unit": "mph" if units == "F" else "kmh",
                "timezone": timezone,
                "forecast_days": 7,
            },
            timeout=6,
        )
        resp.raise_for_status()
        data = resp.json()
        cur = data["current"]
        is_day = bool(cur.get("is_day", 1))
        kind, word, emoji = describe(int(cur["weather_code"]), is_day)
        daily = data["daily"]
        sunrise, sunset = (daily.get("sunrise") or [""])[0], (daily.get("sunset") or [""])[0]
        hours = _hours(data, cur.get("time") or "")
        if hours:  # "Now" matches the circle, not the hour's average
            hours[0].update(emoji=emoji, temp=round(cur["temperature_2m"]))
        highs, uvs = daily.get("temperature_2m_max") or [], daily.get("uv_index_max") or []
        tips_by_day = {}
        for i, day in enumerate((daily.get("time") or [])[:2]):
            rows = _mornings(data).get(day, [])
            tips_by_day[day] = morning_tips(rows, highs[i] if i < len(highs) else None,
                                            uvs[i] if i < len(uvs) else None, units)
        return Reading(
            tips_by_day=tips_by_day,
            temp=round(cur["temperature_2m"]),
            high=round(daily["temperature_2m_max"][0]),
            low=round(daily["temperature_2m_min"][0]),
            kind=kind, word=word, emoji=emoji, is_day=is_day, units=units,
            feels=round(cur["apparent_temperature"]) if cur.get("apparent_temperature") is not None else None,
            wind=round(cur["wind_speed_10m"]) if cur.get("wind_speed_10m") is not None else None,
            sunrise=_clock(sunrise) if sunrise else "",
            sunset=_clock(sunset) if sunset else "",
            hours=hours,
            days=_days(daily),
        )

    def search(self, name: str) -> list[dict]:
        """Places matching a name, for the parent portal: [{"label", "lat", "lon", "tz"}]."""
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
            places.append({"label": label[:120].replace("|", "/"), "lat": float(r["latitude"]),
                           "lon": float(r["longitude"]), "tz": r.get("timezone") or ""})
        return places
