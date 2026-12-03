"""Turn a start/finish input into coordinates.

Order of attempts, cheapest first:
1. "lat,lon"            -> used as is, no lookup
2. "City, ST"           -> bundled US cities file, no network
3. anything else        -> Nominatim (free OpenStreetMap geocoder), one call

So the common cases need zero geocoding API calls.
"""

import csv
import re
from dataclasses import asdict, dataclass
from functools import lru_cache

import requests
from django.conf import settings

from .errors import LocationError

LAT_LON_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")
ABBREVIATIONS = {"st": "saint", "st.": "saint", "ft": "fort", "ft.": "fort", "mt": "mount", "mt.": "mount"}

# (south, west, north, east): lower 48 states, Alaska.
US_BOXES = [(24.3, -125.0, 49.5, -66.9), (51.0, -170.0, 71.5, -129.9)]


@dataclass(frozen=True)
class Location:
    query: str
    name: str
    lat: float
    lon: float

    def as_dict(self):
        return asdict(self)


def _normalize_city(name):
    words = name.lower().replace("-", " ").split()
    if words and words[0] in ABBREVIATIONS:
        words[0] = ABBREVIATIONS[words[0]]
    return " ".join(words)


class CityIndex:
    """In-memory "city, state" -> (lat, lon) table built from the bundled CSV."""

    def __init__(self, csv_path):
        self._coords = {}
        self._state_codes = {}
        with open(csv_path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                code = row["STATE_CODE"]
                self._state_codes[row["STATE_NAME"].lower()] = code
                self._state_codes[code.lower()] = code
                key = (_normalize_city(row["CITY"]), code)
                self._coords.setdefault(key, (float(row["LATITUDE"]), float(row["LONGITUDE"])))

    def is_us_state(self, state):
        return state.strip().lower() in self._state_codes

    def state_code(self, state):
        return self._state_codes.get(state.strip().lower())

    def lookup(self, city, state):
        code = self.state_code(state)
        if code is None:
            return None
        return self._coords.get((_normalize_city(city), code))


@lru_cache(maxsize=1)
def city_index():
    return CityIndex(settings.US_CITIES_CSV)


def in_usa(lat, lon):
    return any(s <= lat <= n and w <= lon <= e for s, w, n, e in US_BOXES)


@lru_cache(maxsize=2048)
def _nominatim(query):
    try:
        response = requests.get(
            f"{settings.NOMINATIM_BASE_URL}/search",
            params={"q": query, "format": "jsonv2", "limit": 1, "countrycodes": "us"},
            headers={"User-Agent": settings.EXTERNAL_API_USER_AGENT},
            timeout=settings.EXTERNAL_API_TIMEOUT,
        )
        response.raise_for_status()
        results = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise LocationError(f"Could not look up '{query}' ({exc.__class__.__name__}).") from exc
    if not results:
        return None
    return results[0]["display_name"], float(results[0]["lat"]), float(results[0]["lon"])


def resolve_location(text):
    """Return (Location, number_of_external_calls_made)."""
    query = " ".join(str(text).split())
    if not query:
        raise LocationError("Location is empty.")

    match = LAT_LON_RE.match(query)
    if match:
        lat, lon = float(match.group(1)), float(match.group(2))
        if not in_usa(lat, lon):
            raise LocationError(f"'{query}' is not inside the USA.")
        return Location(query, f"{lat:.5f}, {lon:.5f}", lat, lon), 0

    parts = [p.strip() for p in query.split(",")]
    if parts[-1].lower() in ("usa", "us", "united states"):
        parts = parts[:-1]
    if len(parts) == 2:
        coords = city_index().lookup(parts[0], parts[1])
        if coords:
            state = city_index().state_code(parts[1])
            return Location(query, f"{parts[0].title()}, {state}", *coords), 0

    misses_before = _nominatim.cache_info().misses
    found = _nominatim(query.lower())
    calls = _nominatim.cache_info().misses - misses_before
    if found is None or not in_usa(found[1], found[2]):
        raise LocationError(
            f"Could not find '{query}' in the USA. Use 'City, ST' (e.g. 'Dallas, TX') or 'lat,lon'."
        )
    return Location(query, *found), calls
