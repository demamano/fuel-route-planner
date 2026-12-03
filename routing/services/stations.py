"""All fuel stations held in memory as numpy arrays for fast route matching."""

from functools import lru_cache

import numpy as np

from routing.models import FuelStation

from .geo import miles_from_dot, unit_vectors


class StationIndex:
    def __init__(self, rows):
        # Stations in one city share one coordinate, so only the cheapest one in
        # each city can ever be the best choice. Keep just that one.
        cheapest = {}
        for row in rows:
            key = (row["latitude"], row["longitude"])
            if key not in cheapest or row["price"] < cheapest[key]["price"]:
                cheapest[key] = row
        self.rows = list(cheapest.values())
        self.lat = np.array([r["latitude"] for r in self.rows], dtype=np.float64)
        self.lon = np.array([r["longitude"] for r in self.rows], dtype=np.float64)
        self.price = np.array([float(r["price"]) for r in self.rows], dtype=np.float64)
        self.vectors = unit_vectors(self.lat, self.lon) if self.rows else np.zeros((0, 3))

    def __len__(self):
        return len(self.rows)

    def miles_from(self, lat, lon):
        """Distance in miles from one point to every station."""
        return miles_from_dot(self.vectors @ unit_vectors([lat], [lon])[0])

    def near_path(self, path_lat, path_lon, max_miles):
        """Stations within `max_miles` of a path.

        Returns (station_indexes, nearest_path_point_index, miles_off_path).
        """
        # Cheap bounding-box cut first, then exact distances for what is left.
        margin = max_miles / 50.0  # degrees; generous at any US latitude
        candidates = np.flatnonzero(
            (self.lat >= path_lat.min() - margin)
            & (self.lat <= path_lat.max() + margin)
            & (self.lon >= path_lon.min() - margin)
            & (self.lon <= path_lon.max() + margin)
        )
        if candidates.size == 0:
            empty = np.array([], dtype=int)
            return empty, empty, np.array([])

        path_vectors = unit_vectors(path_lat, path_lon)
        nearest = np.empty(candidates.size, dtype=int)
        best_dot = np.empty(candidates.size)
        for start in range(0, candidates.size, 512):  # chunked to bound memory
            chunk = slice(start, start + 512)
            dots = self.vectors[candidates[chunk]] @ path_vectors.T
            nearest[chunk] = dots.argmax(axis=1)
            best_dot[chunk] = dots.max(axis=1)

        miles_off = miles_from_dot(best_dot)
        keep = miles_off <= max_miles
        return candidates[keep], nearest[keep], miles_off[keep]


@lru_cache(maxsize=1)
def station_index():
    """Built once per process, on first use."""
    return StationIndex(
        list(
            FuelStation.objects.values(
                "opis_id", "name", "address", "city", "state", "price", "latitude", "longitude"
            )
        )
    )
