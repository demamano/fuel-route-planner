# Fuel Route Planner

A Django API that takes a start and a finish location in the USA and returns:

- the driving route (map line + a ready-made map page),
- the cheapest places to fuel up along it, for a vehicle with a 500-mile range,
- the total fuel cost at 10 miles per gallon.

Built with Django 6.1 and Django REST Framework.

## Run it

```sh
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py import_stations   # loads the fuel price CSV (takes ~1 second)
python manage.py runserver
```

Tests: `python manage.py test`

## Use it

```
GET  /api/route/?start=New York, NY&finish=Los Angeles, CA
POST /api/route/        {"start": "Chicago, IL", "finish": "Houston, TX"}
GET  /api/route/map/?start=New York, NY&finish=Los Angeles, CA     (map page)
```

`start` and `finish` accept `City, ST`, `lat,lon`, or a free-form address.
Add `geometry=geojson` to get the route and stops as GeoJSON instead of an encoded polyline.

A Postman collection is included: `postman_collection.json`.

Example response (shortened):

```json
{
  "start":  {"query": "New York, NY", "name": "New York, NY", "lat": 40.71, "lon": -74.0},
  "finish": {"query": "Los Angeles, CA", "name": "Los Angeles, CA", "lat": 34.05, "lon": -118.24},
  "route": {"distance_miles": 2800.6, "duration_hours": 49.88, "polyline": "…", "polyline_precision": 5},
  "fuel": {"total_cost": 857.12, "total_gallons": 280.06, "average_price_per_gallon": 3.06, "stops_count": 7},
  "stops": [
    {"order": 1, "name": "7-ELEVEN #40084", "city": "Palisades Park", "state": "NJ",
     "price_per_gallon": 3.099, "gallons": 39.2, "cost": 121.48, "route_mile": 0.0, "miles_off_route": 6.8,
     "lat": 40.84, "lon": -73.99}
  ],
  "map_url": "http://127.0.0.1:8000/api/route/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA",
  "meta": {"routing_api_calls": 1, "geocoding_api_calls": 0, "served_from_cache": false, "elapsed_ms": 310}
}
```

## How it works

1. **Find the two locations.** `City, ST` is looked up in a bundled US cities file and `lat,lon` is used as is, so neither needs an API call. Only a free-form address calls a geocoder (Nominatim).
2. **Get the route: one call** to the free OSRM routing API (OpenStreetMap data, no key).
3. **Find stations on the route.** All stations sit in memory as numpy arrays. Stations whose city is within 10 miles of the route are kept, each with its mile position along the route.
4. **Choose the stops** with an exact dynamic programme (`routing/services/optimizer.py`).
5. **Cache the plan** for an hour, so a repeat request and the map page make no external call.

### External API calls per request

| Input                        | Routing calls | Geocoding calls |
|------------------------------|---------------|-----------------|
| `City, ST` or `lat,lon`      | 1             | 0               |
| Free-form address            | 1             | 1 per address   |
| Same trip again (cached)     | 0             | 0               |

### Speed

Measured locally: our own work (matching 6,600 stations to the route and choosing stops) takes about 40 ms for New York → Los Angeles. The rest of the response time is the single routing call (0.2–1 s). A cached request answers in under 20 ms.

### The fuel-stop algorithm

In a cheapest plan, at each stop you either buy just enough to reach the next, cheaper stop, or fill the tank because the next stop is not cheaper. That leaves few possible tank levels at each station, so a dynamic programme over (station, tank level on arrival) finds the true minimum. The tests check it against an independent reference solution on random routes.

A small cost of $5 per stop (`FUEL_STOP_PENALTY_USD`) is added while choosing, so the plan does not pull over 20 times to save a few cents. It is not part of the reported total. New York → Los Angeles: 7 stops for $857.12, versus 18 stops for $849.30 with the setting at 0.

## Assumptions

- **The trip starts with an empty tank and a fill-up near the start** (cheapest station within 25 miles), and ends with an empty tank. So fuel bought equals fuel burned (distance ÷ 10 mpg) and the total covers the whole trip.
- **Station locations are their city's coordinates.** The price file has no coordinates, only city and state. Geocoding 6,600 addresses through a free API on every start-up would be slow, so stations are placed at the city centre once, at import.
- **A station listed several times** uses its lowest listed price.
- **Canadian stations are skipped** (620 rows), as both ends of the trip are in the USA. 15 US rows with a city missing from the cities file are also skipped.
- The short drive off the route to a station is not added to the distance.

## Layout

```
config/                      Django project (settings hold the vehicle and tuning values)
routing/models.py            FuelStation
routing/management/commands/import_stations.py
routing/services/geocoding.py   input -> coordinates
routing/services/osrm.py        the one routing API call
routing/services/stations.py    in-memory station index, route matching
routing/services/optimizer.py   fuel-stop optimiser
routing/services/planner.py     ties the steps together, caching
routing/views.py, serializers.py, urls.py
routing/templates/routing/map.html   Leaflet map page
data/                        fuel prices CSV, US cities CSV
```

## Data and services used

- Routing: [OSRM](https://project-osrm.org/) public demo server. Set `OSRM_BASE_URL` to use your own.
- Map tiles and address lookup: OpenStreetMap / Nominatim.
- City coordinates: [kelvins/US-Cities-Database](https://github.com/kelvins/US-Cities-Database).
