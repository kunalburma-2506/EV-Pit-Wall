"""traffic.py - live traffic along the route from TomTom (free key in TOMTOM_KEY).

We send TomTom our own road (as "supporting points") so it checks the SAME road.
It answers with traffic sections: where the jams are, how slow, and how many
minutes they add. Without a key, or if TomTom fails, the trip has no traffic info.
"""
import os

import requests

from route import distance_km, sample_points

TOMTOM_URL = "https://api.tomtom.com/routing/1/calculateRoute/{}/json"
HEADERS = {"User-Agent": "EV-Pit-Wall-hackathon/1.0"}

# Stop-and-go driving wastes energy (braking, speeding up). ASSUMPTION: +10% when
# traffic is slower than 40 km/h. Not measured data.
STOP_GO_SPEED = 40
STOP_GO_EXTRA = 0.10


def get_traffic(points, route_km, key=None):
    """Live traffic on this road, or None. Returns
    {"delay_min": ..., "sections": [{"from_km", "to_km", "speed", "delay_min", "kind", "points"}]}"""
    key = (key or os.environ.get("TOMTOM_KEY", "")).strip()
    if not key:
        return None
    try:
        start, end = points[0], points[-1]
        support = sample_points(points, 150)
        response = requests.post(
            TOMTOM_URL.format(f"{start[0]},{start[1]}:{end[0]},{end[1]}"),
            params={"key": key, "traffic": "true", "sectionType": "traffic",
                    "routeRepresentation": "polyline", "computeTravelTimeFor": "all"},
            json={"supportingPoints": [{"latitude": la, "longitude": lo} for la, lo in support]},
            headers=HEADERS, timeout=20,
        )
        if not response.ok:
            return None
        return read_traffic(response.json(), route_km)
    except Exception:
        return None  # traffic is a bonus: never break the planner


def read_traffic(data, route_km):
    """Turn TomTom's answer into our traffic sections (km along OUR road)."""
    route = data["routes"][0]
    tt_points = [(p["latitude"], p["longitude"]) for leg in route["legs"] for p in leg["points"]]
    running = [0.0]
    for a, b in zip(tt_points, tt_points[1:]):
        running.append(running[-1] + distance_km(a, b))
    scale = route_km / (running[-1] or 1)  # TomTom's length can differ a little from OSRM's
    sections = []
    for sec in route.get("sections", []):
        if sec.get("sectionType") != "TRAFFIC":
            continue
        i, j = sec["startPointIndex"], sec["endPointIndex"]
        sections.append({
            "from_km": running[i] * scale,
            "to_km": running[j] * scale,
            "speed": sec.get("effectiveSpeedInKmh"),
            "delay_min": (sec.get("delayInSeconds") or 0) / 60,
            "kind": (sec.get("simpleCategory") or "JAM").replace("_", " ").lower(),
            "points": tt_points[i:j + 1],
        })
    summary = route.get("summary", {})
    return {"delay_min": (summary.get("trafficDelayInSeconds") or 0) / 60, "sections": sections}


def apply_traffic(segments, traffic):
    """Copy the traffic onto the road segments: traffic_speed (km/h) and traffic_delay_h.

    A section's delay is shared out by how much of it falls in each segment."""
    for seg in segments:
        seg.pop("traffic_speed", None)
        seg.pop("traffic_delay_h", None)
    if not traffic:
        return segments
    for sec in traffic["sections"]:
        length = max(sec["to_km"] - sec["from_km"], 0.01)
        for seg in segments:
            start = seg["end_km"] - seg["km"]
            overlap = min(seg["end_km"], sec["to_km"]) - max(start, sec["from_km"])
            if overlap <= 0:
                continue
            seg["traffic_delay_h"] = seg.get("traffic_delay_h", 0) + sec["delay_min"] / 60 * overlap / length
            if sec["speed"] and overlap >= 0.3 * seg["km"]:
                seg["traffic_speed"] = min(seg.get("traffic_speed", 999), sec["speed"])
    return segments
