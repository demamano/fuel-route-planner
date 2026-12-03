"""The single external routing call: OSRM (free, OpenStreetMap data, no API key)."""

from dataclasses import dataclass

import numpy as np
import polyline
import requests
from django.conf import settings

from .errors import RoutingError
from .geo import METERS_PER_MILE


_session = requests.Session()  # keeps the HTTPS connection open between requests


@dataclass(frozen=True)
class Route:
    encoded_polyline: str  # precision 5, as returned by OSRM
    lat: np.ndarray
    lon: np.ndarray
    distance_miles: float
    duration_hours: float


def fetch_route(start, finish):
    """One HTTP request: driving route with full geometry between two Locations."""
    url = (
        f"{settings.OSRM_BASE_URL}/route/v1/driving/"
        f"{start.lon:.6f},{start.lat:.6f};{finish.lon:.6f},{finish.lat:.6f}"
    )
    try:
        response = _session.get(
            url,
            params={"overview": "full", "geometries": "polyline", "steps": "false"},
            headers={"User-Agent": settings.EXTERNAL_API_USER_AGENT},
            timeout=settings.EXTERNAL_API_TIMEOUT,
        )
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RoutingError(f"Routing service is unavailable ({exc.__class__.__name__}).") from exc

    if data.get("code") != "Ok" or not data.get("routes"):
        raise RoutingError(f"No driving route found ({data.get('message') or data.get('code')}).")

    best = data["routes"][0]
    points = np.asarray(polyline.decode(best["geometry"]), dtype=np.float64)
    return Route(
        encoded_polyline=best["geometry"],
        lat=points[:, 0],
        lon=points[:, 1],
        distance_miles=best["distance"] / METERS_PER_MILE,
        duration_hours=best["duration"] / 3600.0,
    )
