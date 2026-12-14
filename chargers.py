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

from route import distance_km

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
OCM_URL = "https://api.openchargemap.io/v3/poi/"
HEADERS = {"User-Agent": "EV-Pit-Wall-hackathon/1.0"}
BACKUP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "chargers_backup.json")

MIN_KW = 25          # ignore slow chargers
CHECK_EVERY_KM = 40  # look for chargers every 40 km along the route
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


def snap_to_route(charger, segments):
    """Give a charger an at_km (route km of the nearest segment end).

    Returns None if the charger is too far from the road or at the very start/end.
    """
    best = min(segments, key=lambda s: distance_km((s["lat"], s["lon"]), (charger["lat"], charger["lon"])))
    off_km = distance_km((best["lat"], best["lon"]), (charger["lat"], charger["lon"]))
    route_km = segments[-1]["end_km"]
    if off_km > MAX_OFF_ROUTE_KM:
        return None
    if best["end_km"] < 10 or best["end_km"] > route_km - 10:
        return None  # a stop at the start or finish is pointless
    snapped = dict(charger)
    snapped["at_km"] = best["end_km"]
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


def find_route_chargers(segments, key):
    """Every 40 km, look for chargers near the road.

    Returns (chosen, every): chosen = the fastest charger (25 kW or more) of each
    check, used by the planner; every = all chargers near the road, for the map.
    Checks are sent a few at a time, which is much faster than one by one.
    """
    checks = []
    next_check = CHECK_EVERY_KM
    for seg in segments:
        if seg["end_km"] >= next_check:
            checks.append(seg)
            next_check += CHECK_EVERY_KM
    # 4 at a time: fast, but gentle enough that the free server doesn't refuse us.
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda seg: ocm_search(seg["lat"], seg["lon"], key), checks))

    chosen, every = {}, {}
    for found in results:
        candidates = []
        for charger in found:
            snapped = snap_to_route(charger, segments)
            if not snapped:
                continue
            every[(snapped["lat"], snapped["lon"])] = snapped  # searches overlap: keep one
            if snapped["kw"] >= MIN_KW:
                candidates.append(snapped)
        if candidates:
            fastest = max(candidates, key=lambda c: c["kw"])
            # Two checks can find the same charger; keep one per route km.
            chosen[fastest["at_km"]] = fastest
    by_km = lambda c: c["at_km"]
    return sorted(chosen.values(), key=by_km), sorted(every.values(), key=by_km)


def load_backup(segments):
    """Chargers from data/chargers_backup.json that lie on this route.

    Returns (chosen, every), like find_route_chargers."""
    try:
        with open(BACKUP_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return [], []
    on_route, every = {}, []
    for charger in data.get("chargers", []):
        snapped = snap_to_route(charger, segments)
        if not snapped:
            continue
        every.append(snapped)
        if snapped["kw"] >= MIN_KW:
            old = on_route.get(snapped["at_km"])
            if old is None or snapped["kw"] > old["kw"]:
                on_route[snapped["at_km"]] = snapped
    by_km = lambda c: c["at_km"]
    return sorted(on_route.values(), key=by_km), sorted(every, key=by_km)


def get_chargers(segments):
    """Returns (chargers, source, every).

    chargers: the ones the planner may use. source: "live" or "backup".
    every: all chargers near the road (also slow ones), for the map."""
    key = os.environ.get("OCM_KEY", "").strip()
    if key:
        try:
            live, every = find_route_chargers(segments, key)
            if live:
                return live, "live", every
        except Exception:
            pass  # bad key, no internet, server down -> use the backup list
    chosen, every = load_backup(segments)
    return chosen, "backup", every
