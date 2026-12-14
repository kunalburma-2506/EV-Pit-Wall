"""chargers.py - temperature and fast chargers along the route.

- Open-Meteo: current temperature (no key needed). Fallback 25 C.
- Open Charge Map: chargers (needs a free key in the OCM_KEY environment variable).
  If that fails, we use data/chargers_backup.json instead.
"""
import json
import os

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


def ocm_search(lat, lon, key):
    """Ask Open Charge Map for chargers near one point. Returns a list of chargers."""
    response = requests.get(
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
    response.raise_for_status()
    found = []
    for poi in response.json():
        info = poi.get("AddressInfo") or {}
        powers = [c.get("PowerKW") or 0 for c in (poi.get("Connections") or [])]
        kw = max(powers) if powers else 0
        if info.get("Latitude") is None or info.get("Longitude") is None:
            continue
        found.append({
            "name": info.get("Title") or "Charger",
            "kw": float(kw),
            "lat": info["Latitude"],
            "lon": info["Longitude"],
        })
    return found


def find_route_chargers(segments, key):
    """Every 40 km, find the fastest charger (25 kW or more) near the road."""
    chosen = {}
    next_check = CHECK_EVERY_KM
    for seg in segments:
        if seg["end_km"] < next_check:
            continue
        next_check += CHECK_EVERY_KM
        candidates = []
        for charger in ocm_search(seg["lat"], seg["lon"], key):
            if charger["kw"] < MIN_KW:
                continue
            snapped = snap_to_route(charger, segments)
            if snapped:
                candidates.append(snapped)
        if candidates:
            fastest = max(candidates, key=lambda c: c["kw"])
            # Two checks can find the same charger; keep one per route km.
            chosen[fastest["at_km"]] = fastest
    return sorted(chosen.values(), key=lambda c: c["at_km"])


def load_backup(segments):
    """Chargers from data/chargers_backup.json that lie on this route."""
    try:
        with open(BACKUP_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    on_route = {}
    for charger in data.get("chargers", []):
        snapped = snap_to_route(charger, segments)
        if snapped and snapped["kw"] >= MIN_KW:
            old = on_route.get(snapped["at_km"])
            if old is None or snapped["kw"] > old["kw"]:
                on_route[snapped["at_km"]] = snapped
    return sorted(on_route.values(), key=lambda c: c["at_km"])


def get_chargers(segments):
    """Returns (chargers, source). source is "live" or "backup"."""
    key = os.environ.get("OCM_KEY", "").strip()
    if key:
        try:
            live = find_route_chargers(segments, key)
            if live:
                return live, "live"
        except Exception:
            pass  # bad key, no internet, server down -> use the backup list
    return load_backup(segments), "backup"
