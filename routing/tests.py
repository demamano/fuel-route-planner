import random
from unittest import mock

import numpy as np
import polyline
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from routing.models import FuelStation
from routing.services import stations as stations_module
from routing.services.errors import LocationError, NoFeasiblePlan, RoutingError
from routing.services.geocoding import resolve_location
from routing.services.optimizer import Candidate, plan_fuel_stops
from routing.services.osrm import Route


def greedy_cost(stations, total, rng, mpg):
    """Independent reference: the textbook greedy, optimal when stops are free."""
    stations = sorted(stations, key=lambda c: c.mile)
    i, tank, cost = 0, 0.0, 0.0
    while True:
        here = stations[i]
        ahead = [k for k in range(i + 1, len(stations)) if stations[k].mile - here.mile <= rng]
        cheaper = next((k for k in ahead if stations[k].price < here.price), None)
        if cheaper is not None:
            nxt, buy = cheaper, max(0.0, stations[cheaper].mile - here.mile - tank)
        elif total - here.mile <= rng:
            return cost + max(0.0, total - here.mile - tank) * here.price / mpg
        else:
            nxt = min(ahead, key=lambda k: stations[k].price)
            buy = rng - tank
        cost += buy * here.price / mpg
        tank += buy - (stations[nxt].mile - here.mile)
        i = nxt


def random_stations(rnd, total):
    """One station at the start, one at least every 300 miles, plus random extras."""
    miles = [0.0] + [m + rnd.uniform(0, 50) for m in range(250, int(total), 300)]
    miles += [rnd.uniform(1, total) for _ in range(rnd.randint(5, 50))]
    return [Candidate(m, rnd.uniform(2.5, 4.5)) for m in miles if m < total]


class OptimizerTests(SimpleTestCase):
    def test_short_trip_buys_only_what_it_burns(self):
        purchases = plan_fuel_stops([Candidate(0, 3.0)], 120, 500, 10)
        self.assertEqual(len(purchases), 1)
        self.assertAlmostEqual(purchases[0].gallons, 12)
        self.assertAlmostEqual(purchases[0].cost, 36)

    def test_buys_just_enough_to_reach_cheaper_station(self):
        purchases = plan_fuel_stops([Candidate(0, 4.0), Candidate(100, 2.0)], 400, 500, 10)
        self.assertEqual([round(p.gallons, 6) for p in purchases], [10, 30])

    def test_fills_up_at_cheap_station_before_expensive_stretch(self):
        purchases = plan_fuel_stops([Candidate(0, 2.0), Candidate(450, 5.0)], 700, 500, 10)
        self.assertEqual([round(p.gallons, 6) for p in purchases], [50, 20])

    def test_never_exceeds_tank_and_buys_exactly_the_fuel_burned(self):
        rnd = random.Random(7)
        for _ in range(200):
            total = rnd.uniform(50, 3000)
            stations = random_stations(rnd, total)
            for penalty in (0.0, 5.0):
                purchases = plan_fuel_stops(stations, total, 500, 10, penalty)
                self.assertAlmostEqual(sum(p.gallons for p in purchases), total / 10, places=6)
                tank, at = 0.0, 0.0
                for p in purchases:
                    tank -= p.candidate.mile - at
                    self.assertGreaterEqual(tank, -1e-6)
                    tank += p.gallons * 10
                    self.assertLessEqual(tank, 500 + 1e-6)
                    at = p.candidate.mile
                self.assertGreaterEqual(tank - (total - at), -1e-6)

    def test_matches_reference_optimum_when_stops_are_free(self):
        rnd = random.Random(11)
        for _ in range(200):
            total = rnd.uniform(50, 3000)
            stations = random_stations(rnd, total)
            cost = sum(p.cost for p in plan_fuel_stops(stations, total, 500, 10))
            self.assertAlmostEqual(cost, greedy_cost(stations, total, 500, 10), places=6)

    def test_stop_penalty_reduces_stops_for_little_extra_cost(self):
        rnd = random.Random(3)
        stations = [Candidate(0, 3.2)] + [Candidate(m, rnd.uniform(2.9, 3.3)) for m in range(20, 2500, 12)]
        free = plan_fuel_stops(stations, 2500, 500, 10, 0.0)
        practical = plan_fuel_stops(stations, 2500, 500, 10, 5.0)
        self.assertLess(len(practical), len(free))
        extra = sum(p.cost for p in practical) - sum(p.cost for p in free)
        self.assertLessEqual(extra, 5.0 * (len(free) - len(practical)) + 1e-6)

    def test_gap_longer_than_range_is_reported(self):
        with self.assertRaisesMessage(NoFeasiblePlan, "after mile 100"):
            plan_fuel_stops([Candidate(0, 3.0), Candidate(100, 3.0)], 900, 500, 10)


class GeocodingTests(SimpleTestCase):
    def test_city_state_is_resolved_offline(self):
        location, calls = resolve_location("st. louis, missouri")
        self.assertEqual((location.name, calls), ("St. Louis, MO", 0))
        self.assertAlmostEqual(location.lat, 38.63, places=1)

    def test_lat_lon(self):
        location, calls = resolve_location("40.7128, -74.0060")
        self.assertEqual((location.lat, location.lon, calls), (40.7128, -74.006, 0))

    def test_point_outside_usa_is_rejected(self):
        with self.assertRaises(LocationError):
            resolve_location("48.8566, 2.3522")


def straight_route(points, miles):
    lat, lon = np.array([p[0] for p in points]), np.array([p[1] for p in points])
    return Route(polyline.encode(points), lat, lon, miles, miles / 60)


class RouteApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        def station(opis_id, city, state, price, lat, lon):
            return FuelStation(opis_id=opis_id, name=f"Stop {opis_id}", address="I-40", city=city,
                               state=state, price=price, latitude=lat, longitude=lon)

        FuelStation.objects.bulk_create([
            station(1, "Oklahoma City", "OK", "3.50", 35.4676, -97.5164),
            station(2, "Oklahoma City", "OK", "3.20", 35.4676, -97.5164),  # cheaper, same city
            station(3, "Shamrock", "TX", "2.50", 35.2142, -100.2490),      # on the route
            station(4, "Amarillo", "TX", "3.90", 35.2220, -101.8313),      # at the finish
            station(5, "Denver", "CO", "1.00", 39.7392, -104.9903),        # cheap but far away
        ])

    def setUp(self):
        cache.clear()
        stations_module.station_index.cache_clear()
        self.addCleanup(stations_module.station_index.cache_clear)
        # Oklahoma City -> Amarillo, roughly along I-40.
        points = [(35.4676, -97.5164), (35.5, -98.5), (35.2142, -100.2490), (35.2220, -101.8313)]
        patcher = mock.patch("routing.services.planner.fetch_route", return_value=straight_route(points, 260.0))
        self.fetch_route = patcher.start()
        self.addCleanup(patcher.stop)

    def test_plan(self):
        response = self.client.get("/api/route/", {"start": "Oklahoma City, OK", "finish": "Amarillo, TX"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual([s["opis_id"] for s in body["stops"]], [2, 3])
        self.assertAlmostEqual(body["fuel"]["total_gallons"], 26.0, places=1)
        self.assertAlmostEqual(sum(s["cost"] for s in body["stops"]), body["fuel"]["total_cost"], places=1)
        self.assertEqual(body["meta"]["routing_api_calls"], 1)
        self.assertEqual(body["meta"]["geocoding_api_calls"], 0)
        self.assertIn("/api/route/map/?start=", body["map_url"])

    def test_second_request_makes_no_external_call(self):
        params = {"start": "Oklahoma City, OK", "finish": "Amarillo, TX"}
        self.client.get("/api/route/", params)
        body = self.client.post("/api/route/", params, content_type="application/json").json()
        self.assertTrue(body["meta"]["served_from_cache"])
        self.assertEqual(self.fetch_route.call_count, 1)

    def test_geojson_and_map_page(self):
        params = {"start": "Oklahoma City, OK", "finish": "Amarillo, TX"}
        body = self.client.get("/api/route/", {**params, "geometry": "geojson"}).json()
        kinds = [f["properties"]["kind"] for f in body["route"]["geojson"]["features"]]
        self.assertEqual(kinds, ["route", "fuel_stop", "fuel_stop"])
        page = self.client.get("/api/route/map/", params)
        self.assertContains(page, "Fuel stops")

    def test_errors(self):
        self.assertEqual(self.client.get("/api/route/", {"start": "Dallas, TX"}).status_code, 400)
        outside = self.client.get("/api/route/", {"start": "48.85,2.35", "finish": "Dallas, TX"})
        self.assertEqual(outside.status_code, 400)
        self.fetch_route.side_effect = RoutingError("down")
        failed = self.client.get("/api/route/", {"start": "Dallas, TX", "finish": "Austin, TX"})
        self.assertEqual((failed.status_code, failed.json()), (502, {"error": "down"}))
