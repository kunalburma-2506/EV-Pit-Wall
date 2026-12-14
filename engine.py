"""engine.py - glue: load a trip (internet part) and plan it (pure maths)."""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

from chargers import get_chargers, get_temperature
from model import CARS
from planner import make_plans
from risk import run_risk
from route import build_segments, geocode, get_elevations, get_routes, sample_points
from traffic import apply_traffic, get_traffic

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

MAX_STRATEGIES = 4  # show at most 4 strategies

DEFAULT_PARAMS = {
    "car": "Compact EV (40 kWh)",
    "start_soc": 0.9,
    "speed": 90,
    "queue_min": 0,
    "temp_shift": 0,
}


def load_road(route):
    """Heights, chargers and live traffic for one road (all fetched at the same time)."""
    points, km, hours = route["points"], route["km"], route["hours"]
    flat = build_segments(points, km, hours, heights=[0.0] * 61)  # road positions, no hills yet
    with ThreadPoolExecutor(max_workers=3) as pool:
        heights_job = pool.submit(get_elevations, sample_points(points, 60))
        chargers_job = pool.submit(get_chargers, flat, points)
        traffic_job = pool.submit(get_traffic, points, km)
        segments = build_segments(points, km, hours, heights=heights_job.result() or [0.0] * 61)
        chargers, source, every = chargers_job.result()
        traffic = traffic_job.result()
    apply_traffic(segments, traffic)
    step = max(1, len(points) // 400)  # keep ~400 points for the map (smaller file, faster map)
    return {
        "km": km, "hours": hours, "road": route.get("road", ""),
        "points": points[::step] + [points[-1]], "segments": segments,
        "chargers": chargers, "charger_source": source, "all_chargers": every,
        "flat_road": all(s["slope"] == 0 for s in segments), "traffic": traffic,
    }


def load_trip(from_name, to_name):
    """Everything that needs the internet. Returns a trip dict with up to 3 roads."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        start, end = pool.map(geocode, [from_name, to_name])
        mid = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        temp_job = pool.submit(get_temperature, *mid)
        roads = get_routes(start, end, alternatives=2)
        routes = list(pool.map(load_road, roads))
        temp = temp_job.result()
    return {
        "from": start[2], "to": end[2],
        "start": [start[0], start[1]], "end": [end[0], end[1]],
        "temp": temp, "routes": routes,
    }


def trip_routes(trip):
    """The trip's roads. Older saved files have one road stored at the top level."""
    if "routes" in trip:
        return trip["routes"]
    return [{
        "km": trip["km"], "hours": trip["hours"], "road": "", "points": trip["points"],
        "segments": trip["segments"], "chargers": trip["chargers"],
        "charger_source": trip["charger_source"],
        "all_chargers": trip.get("all_chargers") or trip["chargers"],
        "flat_road": trip.get("flat_road", False), "traffic": None,
    }]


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
    routes = trip_routes(trip)
    plans, skipped = make_plans(routes, params, car, trip["temp"])
    for plan in plans:
        segments = routes[plan["route_index"]]["segments"]
        plan["risk"] = run_risk(segments, plan["stops"], params, car, trip["temp"])
    plans.sort(key=lambda p: p["risk"]["typical"])
    plans = plans[:MAX_STRATEGIES]
    for letter, plan in zip("ABCDEF", plans):
        plan["name"] = f"Strategy {letter}"  # A = quickest typical time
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
