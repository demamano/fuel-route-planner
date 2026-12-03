"""Small vectorised geometry helpers (numpy)."""

import numpy as np

EARTH_RADIUS_MILES = 3958.7613
METERS_PER_MILE = 1609.344


def unit_vectors(lat, lon):
    """Lat/lon in degrees -> points on the unit sphere, shape (n, 3)."""
    lat = np.radians(np.asarray(lat, dtype=np.float64))
    lon = np.radians(np.asarray(lon, dtype=np.float64))
    cos_lat = np.cos(lat)
    return np.stack([cos_lat * np.cos(lon), cos_lat * np.sin(lon), np.sin(lat)], axis=-1)


def miles_from_dot(dot):
    """Great-circle miles between unit vectors, given their dot product."""
    half_chord_sq = np.clip((1.0 - dot) / 2.0, 0.0, 1.0)
    return 2.0 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(half_chord_sq))


def path_miles(lat, lon):
    """Cumulative great-circle miles along a path; first value is 0."""
    vectors = unit_vectors(lat, lon)
    steps = miles_from_dot(np.einsum("ij,ij->i", vectors[:-1], vectors[1:]))
    return np.concatenate([[0.0], np.cumsum(steps)])
