"""engine.py - glue: load a trip (internet part) and plan it (pure maths)."""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

from chargers import get_chargers, get_temperature
from model import CARS
from planner import make_plans
from risk import run_risk
from route import build_segments, geocode, get_elevations, get_route, sample_points

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

DEFAULT_PARAMS = {
    "car": "Compact EV (40 kWh)",
    "start_soc": 0.9,
    "speed": 90,
    "queue_min": 0,
    "temp_shift": 0,
}


def load_trip(from_name, to_name):
    """Everything that needs the internet. Returns a trip dict."""
    # Calls that don't depend on each other run at the same time (faster).
    with ThreadPoolExecutor(max_workers=4) as pool:
        start, end = pool.map(geocode, [from_name, to_name])
        route = get_route(start, end)
        points, km, hours = route["points"], route["km"], route["hours"]
        # Road positions are known now; heights, weather and chargers are fetched together.
        flat = build_segments(points, km, hours, heights=[0.0] * 61)
        middle = flat[len(flat) // 2]
        heights_job = pool.submit(get_elevations, sample_points(points, 60))
        temp_job = pool.submit(get_temperature, middle["lat"], middle["lon"])
        chargers_job = pool.submit(get_chargers, flat)
        segments = build_segments(points, km, hours, heights=heights_job.result() or [0.0] * 61)
        temp = temp_job.result()
        chargers, charger_source, all_chargers = chargers_job.result()

    # Keep at most ~400 points for the map (smaller cache file, faster map).
    step = max(1, len(route["points"]) // 400)
    points = route["points"][::step] + [route["points"][-1]]

    return {
        "from": start[2], "to": end[2],
        "start": [start[0], start[1]], "end": [end[0], end[1]],
        "km": route["km"], "hours": route["hours"], "points": points,
        "segments": segments, "temp": temp,
        "chargers": chargers, "charger_source": charger_source, "all_chargers": all_chargers,
        "flat_road": all(s["slope"] == 0 for s in segments),
    }


def cache_path(from_name, to_name):
    def slug(text):
        return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return os.path.join(DATA_DIR, f"trip_{slug(from_name)}_{slug(to_name)}.json")


def save_trip(trip, from_name, to_name):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(cache_path(from_name, to_name), "w", encoding="utf-8") as f:
        json.dump(trip, f)


def read_cached_trip(from_name, to_name):
    """The saved trip, or None if we never saved this route."""
    path = cache_path(from_name, to_name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_trip_cached(from_name, to_name):
    """Demo mode: use the saved file if we have one (no internet needed).

    If not, load it live once and save it for next time.
    """
    trip = read_cached_trip(from_name, to_name)
    if trip is not None:
        return trip
    trip = load_trip(from_name, to_name)
    save_trip(trip, from_name, to_name)
    return trip


def plan_trip(trip, params):
    """Pure maths: build strategies, run the risk check, pick the best one."""
    car = CARS[params["car"]]
    plans, skipped = make_plans(trip["segments"], trip["chargers"], params, car, trip["temp"])
    for plan in plans:
        plan["risk"] = run_risk(trip["segments"], plan["stops"], params, car, trip["temp"])
    best = pick_best(plans)
    for plan in plans:
        plan["recommended"] = plan is best
    return {"plans": plans, "skipped": skipped, "best": best, "params": dict(params)}


def pick_best(plans):
    """Fastest plan with at least 90% confidence; otherwise the safest plan."""
    if not plans:
        return None
    confident = [p for p in plans if p["risk"]["p_safe"] >= 0.90]
    if confident:
        return min(confident, key=lambda p: p["risk"]["typical"])
    return max(plans, key=lambda p: p["risk"]["p_safe"])
