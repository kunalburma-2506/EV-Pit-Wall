"""chargers.py - temperature and fast chargers along the route.

- Open-Meteo: current temperature (no key needed). Fallback 25 C.
- Open Charge Map: chargers (needs a free key in the OCM_KEY environment variable).
  If that fails, we use data/chargers_backup.json instead.
"""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from route import distance_km, encode_polyline, route_index, sample_points

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
OCM_URL = "https://api.openchargemap.io/v3/poi/"
HEADERS = {"User-Agent": "EV-Pit-Wall-hackathon/1.0"}
BACKUP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "chargers_backup.json")

MIN_KW = 25          # "fast" chargers: the planner uses these first
SLOW_MIN_KW = 7      # slower AC chargers: only used when a road has no fast option
CHECK_EVERY_KM = 40  # old method: look for chargers every 40 km along the route
SEARCH_RADIUS_KM = 20
MAX_OFF_ROUTE_KM = 5  # a charger further than this from the road is a detour


def get_temperature(lat, lon):
    """Current temperature in C at a place. Returns 25 if the service fails."""
    try:
        response = requests.get(
            WEATHER_URL,
            params={"latitude": lat, "longitude": lon, "current": "temperature_2m"},
            headers=HEADERS,
            timeout=10,
        )
        response.raise_for_status()
        return float(response.json()["current"]["temperature_2m"])
    except Exception:
        return 25.0


def snap_to_route(charger, segments, index=None):
    """Give a charger an at_km: how far along the road it is.

    index: [(lat, lon, km), ...] points every ~1.5 km (route.route_index). Without it the
    segment ends are used, which is rough on long routes (they can be 20 km apart).
    Returns None if the charger is too far from the road or at the very start/end.
    """
    places = index or [(s["lat"], s["lon"], s["end_km"]) for s in segments]
    here = (charger["lat"], charger["lon"])
    lat, lon, at_km = min(places, key=lambda p: distance_km((p[0], p[1]), here))
    off_km = distance_km((lat, lon), here)
    route_km = segments[-1]["end_km"]
    if off_km > MAX_OFF_ROUTE_KM:
        return None
    if at_km < 10 or at_km > route_km - 10:
        return None  # a stop at the start or finish is pointless
    snapped = dict(charger)
    snapped["at_km"] = round(at_km, 1)
    snapped["off_km"] = round(off_km, 1)
    return snapped


def ocm_search(lat, lon, key, tries=3):
    """Ask Open Charge Map for chargers near one point. Returns a list of chargers.

    If the server says "too many requests" (429), wait a moment and try again."""
    for attempt in range(tries):
        response = _ocm_get(lat, lon, key)
        if response.status_code != 429 or attempt == tries - 1:
            break
        time.sleep(1.5 * (attempt + 1))
    try:
        response.raise_for_status()
    except requests.HTTPError:
        # The error text would contain the address with the key in it: hide the key.
        raise RuntimeError(f"Open Charge Map error {response.status_code}") from None
    return parse_ocm(response.json())


def _ocm_get(lat, lon, key):
    return requests.get(
        OCM_URL,
        params={
            "output": "json",
            "latitude": lat,
            "longitude": lon,
            "distance": SEARCH_RADIUS_KM,
            "distanceunit": "KM",
            "maxresults": 50,
            "compact": "true",
            "verbose": "false",
            "key": key,
        },
        headers=HEADERS,
        timeout=15,
    )


def parse_ocm(pois):
    """Turn Open Charge Map's answer into our simple charger dicts."""
    found = []
    for poi in pois:
        info = poi.get("AddressInfo") or {}
        powers = [c.get("PowerKW") or 0 for c in (poi.get("Connections") or [])]
        kw = max(powers) if powers else 0
        if info.get("Latitude") is None or info.get("Longitude") is None:
            continue
        address = ", ".join(x for x in (info.get("AddressLine1"), info.get("Town")) if x)
        found.append({
            "name": info.get("Title") or "Charger",
            "kw": float(kw),
            "lat": info["Latitude"],
            "lon": info["Longitude"],
            "address": address,
            "points": poi.get("NumberOfPoints") or len(powers) or 1,
            "cost": poi.get("UsageCost") or "",
        })
    return found


def ocm_along(points, key):
    """ONE Open Charge Map call for chargers within 10 km of the whole road."""
    response = requests.get(
        OCM_URL,
        params={"output": "json", "polyline": encode_polyline(sample_points(points, 150)),
                "distance": 10, "distanceunit": "KM", "maxresults": 2000,
                "compact": "true", "verbose": "false", "key": key},
        headers=HEADERS, timeout=30,
    )
    if not response.ok:
        raise RuntimeError(f"Open Charge Map error {response.status_code}")  # no key in the text
    return parse_ocm(response.json())


def split_chargers(found, segments, index=None):
    """Snap chargers to the road. Returns (fast, every): fast = 25 kW+ for the planner
    (one per spot), every = all of them for the map."""
    every = {}
    for charger in found:
        snapped = snap_to_route(charger, segments, index)
        if snapped:
            every[(round(snapped["lat"], 4), round(snapped["lon"], 4))] = snapped  # drop duplicates
    fast = {}
    for c in every.values():
        if c["kw"] >= MIN_KW:
            spot = round(c["at_km"])  # several chargers at one place: keep the fastest
            if spot not in fast or c["kw"] > fast[spot]["kw"]:
                fast[spot] = c
    by_km = lambda c: c["at_km"]
    return sorted(fast.values(), key=by_km), sorted(every.values(), key=by_km)


def find_route_chargers(segments, key, points=None):
    """Chargers near the road. Returns (fast, every), see split_chargers.

    With the road's points: one search along the whole road. Otherwise (or if that
    fails): a search every 40 km, a few at a time.
    """
    index = route_index(points, segments[-1]["end_km"]) if points else None
    if points:
        try:
            return split_chargers(ocm_along(points, key), segments, index)
        except Exception:
            pass  # fall back to searching point by point
    checks = []
    next_check = CHECK_EVERY_KM
    for seg in segments:
        if seg["end_km"] >= next_check:
            checks.append(seg)
            next_check += CHECK_EVERY_KM
    # 4 at a time: fast, but gentle enough that the free server doesn't refuse us.
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda seg: ocm_search(seg["lat"], seg["lon"], key), checks))
    return split_chargers([c for found in results for c in found], segments, index)


def backup_list():
    try:
        with open(BACKUP_FILE, encoding="utf-8") as f:
            return json.load(f).get("chargers", [])
    except (OSError, ValueError):
        return []


def load_backup(segments, points=None):
    """Chargers from data/chargers_backup.json that lie on this route. Returns (fast, every)."""
    index = route_index(points, segments[-1]["end_km"]) if points else None
    return split_chargers(backup_list(), segments, index)


def get_chargers(segments, points=None):
    """Returns (fast, source, every).

    fast: chargers of 25 kW+ the planner may use. source: "live" or "backup".
    every: all chargers near the road (also slow ones), for the map.
    Live results are topped up with our checked backup list for this road."""
    key = os.environ.get("OCM_KEY", "").strip()
    if key:
        try:
            _, live_every = find_route_chargers(segments, key, points)
            if live_every:
                index = route_index(points, segments[-1]["end_km"]) if points else None
                fast, every = split_chargers(live_every + backup_list(), segments, index)
                return fast, "live", every
        except Exception:
            pass  # bad key, no internet, server down -> use the backup list
    fast, every = load_backup(segments, points)
    return fast, "backup", every
