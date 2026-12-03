"""Ties everything together: locations -> route -> stations on route -> fuel plan."""

import time

import numpy as np
from django.conf import settings
from django.core.cache import cache

from .errors import NoFeasiblePlan
from .geo import path_miles
from .geocoding import resolve_location
from .optimizer import Candidate, plan_fuel_stops
from .osrm import fetch_route
from .stations import station_index


def plan_trip(start_text, finish_text):
    """Return the full trip plan as a JSON-ready dict."""
    started = time.perf_counter()
    start, start_calls = resolve_location(start_text)
    finish, finish_calls = resolve_location(finish_text)

    cache_key = f"plan:{start.lat:.4f},{start.lon:.4f}:{finish.lat:.4f},{finish.lon:.4f}"
    plan = cache.get(cache_key)
    cached = plan is not None
    route_calls = 0
    if not cached:
        route = fetch_route(start, finish)  # the one routing API call
        route_calls = 1
        plan = _build_plan(route, start, finish)
        cache.set(cache_key, plan)

    return {
        "start": start.as_dict(),
        "finish": finish.as_dict(),
        **plan,
        "meta": {
            "routing_api_calls": route_calls,
            "geocoding_api_calls": start_calls + finish_calls,
            "served_from_cache": cached,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        },
    }


def _build_plan(route, start, finish):
    index = station_index()
    if len(index) == 0:
        raise NoFeasiblePlan("No fuel stations loaded. Run: python manage.py import_stations")

    range_miles = settings.VEHICLE_RANGE_MILES
    mpg = settings.VEHICLE_MPG
    total_miles = route.distance_miles

    # Mile marker of every route point, scaled so the last one equals OSRM's distance.
    miles = path_miles(route.lat, route.lon)
    if miles[-1] > 0:
        miles *= total_miles / miles[-1]

    # ~1 point per mile is plenty for matching stations and keeps it fast.
    wanted = np.arange(0.0, total_miles + 1.0, 1.0)
    sample = np.unique(np.clip(np.searchsorted(miles, wanted), 0, len(miles) - 1))

    origin = _origin_station(index, start)
    candidates = [Candidate(0.0, float(index.price[origin["i"]]), origin)]

    station_ids, nearest, miles_off = index.near_path(
        route.lat[sample], route.lon[sample], settings.ROUTE_CORRIDOR_MILES
    )
    for i, point, off in zip(station_ids, nearest, miles_off):
        mile = float(miles[sample[point]])
        # Stations right next to the start are already covered by the origin fill-up.
        if mile < settings.ORIGIN_SEARCH_RADIUS_MILES or i == origin["i"]:
            continue
        candidates.append(Candidate(mile, float(index.price[i]), {"i": int(i), "off": float(off)}))

    purchases = plan_fuel_stops(
        candidates, total_miles, range_miles, mpg, settings.FUEL_STOP_PENALTY_USD
    )

    stops = []
    for order, purchase in enumerate(purchases, start=1):
        ref = purchase.candidate.ref
        row = index.rows[ref["i"]]
        stops.append(
            {
                "order": order,
                "opis_id": row["opis_id"],
                "name": row["name"],
                "address": row["address"],
                "city": row["city"],
                "state": row["state"],
                "lat": row["latitude"],
                "lon": row["longitude"],
                "price_per_gallon": round(purchase.candidate.price, 3),
                "gallons": round(purchase.gallons, 2),
                "cost": round(purchase.cost, 2),
                "route_mile": round(purchase.candidate.mile, 1),
                "miles_off_route": round(ref["off"], 1),
            }
        )

    total_gallons = sum(p.gallons for p in purchases)
    total_cost = sum(p.cost for p in purchases)
    return {
        "route": {
            "distance_miles": round(total_miles, 1),
            "duration_hours": round(route.duration_hours, 2),
            "polyline": route.encoded_polyline,
            "polyline_precision": 5,
        },
        "fuel": {
            "total_cost": round(total_cost, 2),
            "total_gallons": round(total_gallons, 2),
            "average_price_per_gallon": round(total_cost / total_gallons, 3) if total_gallons else 0,
            "stops_count": len(stops),
            "mpg": mpg,
            "max_range_miles": range_miles,
            "candidate_stations_on_route": len(candidates),
        },
        "stops": stops,
    }


def _origin_station(index, start):
    """Where the trip's first fill-up happens: cheapest station near the start.

    Falls back to the single nearest station if none is within the search radius.
    """
    distance = index.miles_from(start.lat, start.lon)
    nearby = np.flatnonzero(distance <= settings.ORIGIN_SEARCH_RADIUS_MILES)
    if nearby.size:
        i = int(nearby[index.price[nearby].argmin()])
    else:
        i = int(distance.argmin())
    return {"i": i, "off": float(distance[i])}
