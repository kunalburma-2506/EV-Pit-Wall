"""route.py - turn place names into a driving route split into ~60 pieces.

Free services used (no key needed):
- Open-Meteo geocoding: place name -> latitude/longitude
- OSRM demo server: driving route
- Open-Meteo elevation: height of the road, to find hills
"""
import math

import requests

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
OSRM_URL = "https://router.project-osrm.org/route/v1/driving/"
ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
HEADERS = {"User-Agent": "EV-Pit-Wall-hackathon/1.0"}


def geocode(name):
    """Return (lat, lon, label) for a place name, or raise ValueError."""
    response = requests.get(
        GEOCODE_URL,
        params={"name": name, "count": 1, "language": "en", "format": "json"},
        headers=HEADERS,
        timeout=10,
    )
    response.raise_for_status()
    results = response.json().get("results") or []
    if not results:
        raise ValueError(f"Could not find the place '{name}'. Try a city name.")
    place = results[0]
    label = place["name"]
    if place.get("admin1"):
        label += ", " + place["admin1"]
    return place["latitude"], place["longitude"], label


def get_route(start, end):
    """Driving route between two (lat, lon, ...) places.

    Returns {"km": ..., "hours": ..., "points": [(lat, lon), ...]}.
    """
    # OSRM wants longitude first, then latitude.
    coords = f"{start[1]},{start[0]};{end[1]},{end[0]}"
    response = requests.get(
        OSRM_URL + coords,
        params={"overview": "full", "geometries": "geojson"},
        headers=HEADERS,
        timeout=20,
    )
    response.raise_for_status()
    data = response.json()
    if data.get("code") != "Ok" or not data.get("routes"):
        raise ValueError("No driving route found between these places.")
    route = data["routes"][0]
    points = [(lat, lon) for lon, lat in route["geometry"]["coordinates"]]
    return {
        "km": route["distance"] / 1000,
        "hours": route["duration"] / 3600,
        "points": points,
    }


def distance_km(a, b):
    """Straight-line distance between two (lat, lon) points (haversine formula)."""
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(h))


def get_elevations(points):
    """Height in metres for each (lat, lon). Returns None if the service fails."""
    try:
        response = requests.get(
            ELEVATION_URL,
            params={
                "latitude": ",".join(f"{p[0]:.5f}" for p in points),
                "longitude": ",".join(f"{p[1]:.5f}" for p in points),
            },
            headers=HEADERS,
            timeout=10,
        )
        response.raise_for_status()
        heights = response.json()["elevation"]
        if len(heights) != len(points):
            return None
        return heights
    except Exception:
        return None


def sample_points(points, n):
    """Pick n+1 points spread evenly along the route line."""
    # Running distance along the line at each point.
    running = [0.0]
    for i in range(1, len(points)):
        running.append(running[-1] + distance_km(points[i - 1], points[i]))
    total = running[-1]

    samples = []
    j = 0
    for k in range(n + 1):
        target = total * k / n
        # Move forward until the target lies between point j and j+1.
        while j < len(points) - 2 and running[j + 1] < target:
            j += 1
        gap = running[j + 1] - running[j]
        t = 0.0 if gap == 0 else min(1.0, max(0.0, (target - running[j]) / gap))
        lat = points[j][0] + t * (points[j + 1][0] - points[j][0])
        lon = points[j][1] + t * (points[j + 1][1] - points[j][1])
        samples.append((lat, lon))
    return samples


def build_segments(points, route_km, route_hours=None, n=60, heights=None):
    """Split the route into n equal segments.

    Each segment: km, slope, end_km, lat, lon (of its end), hours (driving time).
    heights: n+1 road heights if you already have them; otherwise they are fetched.
    If the elevation call fails, the road is treated as flat (slope 0).
    """
    samples = sample_points(points, n)
    if heights is None:
        heights = get_elevations(samples)
    if heights is None:
        heights = [0.0] * len(samples)  # fallback: flat road

    seg_km = route_km / n
    if route_hours is None:
        route_hours = route_km / 80  # guess 80 km/h if we don't know

    segments = []
    for i in range(n):
        segments.append({
            "km": seg_km,
            "end_km": seg_km * (i + 1),
            "slope": (heights[i + 1] - heights[i]) / (seg_km * 1000),
            "lat": samples[i + 1][0],
            "lon": samples[i + 1][1],
            "hours": route_hours / n,
        })
    return segments
