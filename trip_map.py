"""trip_map.py - the track map: dark tiles, the route coloured by battery level,
every charger near the road, and the pit stops with their details."""
import math

import folium

from planner import CHARGE_EFFICIENCY
from risk import fmt_hours
from route import distance_km

# Esri's dark map needs no key and shows no watermark.
ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/{}/MapServer/tile/{{z}}/{{y}}/{{x}}"
ESRI_CREDIT = "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors"


def battery_color(soc):
    if soc > 0.5:
        return "#00d26a"  # green
    if soc > 0.2:
        return "#ffd400"  # yellow
    return "#e10600"      # red


def power_color(kw):
    if kw >= 50:
        return "#00a3e0"  # fast (blue)
    if kw >= 25:
        return "#ffd400"  # medium (yellow)
    return "#8a8a99"      # slow (grey)


def route_runs(points, route_km, socs):
    """Split the detailed route line into runs of one colour.

    socs[i] = battery level at the end of segment i (60 equal segments)."""
    n = len(socs)
    run_km = [0.0]
    for a, b in zip(points, points[1:]):
        run_km.append(run_km[-1] + distance_km(a, b))
    scale = route_km / (run_km[-1] or 1)
    runs, current, color = [], [points[0]], None
    for point, km in zip(points[1:], run_km[1:]):
        seg = min(n - 1, int(km * scale / route_km * n))
        c = battery_color(socs[seg])
        if color is not None and c != color:
            runs.append((color, current))
            current = [current[-1]]
        color = c
        current.append(point)
    runs.append((color or battery_color(socs[0]), current))
    return runs


def segment_socs(segments, profile):
    """Battery level when reaching the end of each segment (before any charging)."""
    first = {}
    for km, soc, *_ in profile:
        first.setdefault(round(km, 6), soc)
    return [first.get(round(s["end_km"], 6), 0.0) for s in segments]


def charger_popup(c, car, pit=None):
    usable = min(c["kw"], car["max_dc_kw"])
    lines = [f"<b>{c['name']}</b>"]
    if c.get("address"):
        lines.append(c["address"])
    lines.append(f"{c['kw']:.0f} kW max · your car charges at up to {usable:.0f} kW")
    lines.append(f"Route km {c['at_km']:.0f} · {c.get('off_km', 0):.1f} km off the road")
    if c.get("points"):
        lines.append(f"{c['points']} charging point(s)")
    if c.get("cost"):
        lines.append(f"Cost: {c['cost']}")
    if c["kw"] < 25:
        lines.append("<i>Slow charger: only used when a road has no fast option</i>")
    if pit:
        lines.append("<hr style='margin:4px 0'><b>Your pit stop</b>")
        lines.append(f"Arrive after {fmt_hours(pit['arrive_hours'])} with {pit['arrive_soc'] * 100:.0f}%")
        lines.append(f"Charge {pit['charge_min']:.0f} min (about {usable * CHARGE_EFFICIENCY:.0f} kW average) "
                     f"to {pit['leave_soc'] * 100:.0f}%")
    return folium.Popup("<br>".join(lines), max_width=280)


def start_view(points, height_px=440, width_px=700):
    """Centre and zoom level that fit the whole route in the map box."""
    lats = [p[0] for p in points]
    lons = [p[1] for p in points]
    lat_span = max(0.05, (max(lats) - min(lats)) * 1.2 / math.cos(math.radians(sum(lats) / len(lats))))
    lon_span = max(0.05, (max(lons) - min(lons)) * 1.2)
    # At zoom z the whole world (360 degrees) is 256 * 2^z pixels wide.
    zoom = math.floor(math.log2(min(360 * height_px / (256 * lat_span), 360 * width_px / (256 * lon_span))))
    centre = [(max(lats) + min(lats)) / 2, (max(lons) + min(lons)) / 2]
    return centre, max(4, min(12, zoom))


def build_map(trip, routes, route_i, best, car):
    """routes: all roads; route_i: the road of the recommended plan (or the main road)."""
    route = routes[route_i]
    centre, zoom = start_view([p for r in routes for p in r["points"]])
    m = folium.Map(location=centre, zoom_start=zoom, tiles=None, control_scale=True)
    folium.TileLayer(ESRI.format("World_Dark_Gray_Base"), attr=ESRI_CREDIT, name="Dark", max_zoom=16).add_to(m)
    folium.TileLayer("OpenStreetMap", name="Street map", show=False).add_to(m)
    folium.TileLayer(ESRI.format("World_Dark_Gray_Reference"), attr=ESRI_CREDIT, name="Place names",
                     overlay=True, max_zoom=16).add_to(m)

    # Other roads: grey, so you can see the options.
    if len(routes) > 1:
        others = folium.FeatureGroup(name="Other roads")
        for i, r in enumerate(routes):
            if i != route_i:
                folium.PolyLine(r["points"], color="#8a8a99", weight=5, opacity=0.7, dash_array="8 8",
                                tooltip=f"Other road: {r['km']:.0f} km").add_to(others)
        others.add_to(m)

    # The chosen road, coloured by the battery level of the recommended strategy.
    line = folium.FeatureGroup(name="Your road (battery level)")
    if best:
        socs = segment_socs(route["segments"], best["result"]["profile"])
        for color, part in route_runs(route["points"], route["km"], socs):
            folium.PolyLine(part, color=color, weight=6, opacity=0.9).add_to(line)
    else:
        folium.PolyLine(route["points"], color="#e10600", weight=6).add_to(line)
    line.add_to(m)

    # Live traffic (TomTom): jams drawn on top of the road.
    traffic = route.get("traffic")
    if traffic and traffic["sections"]:
        jams = folium.FeatureGroup(name="Live traffic")
        for sec in traffic["sections"]:
            slow = (sec["speed"] or 99) < 20
            folium.PolyLine(sec["points"], color="#ff2a2a" if slow else "#ff8c00", weight=9, opacity=0.85,
                            tooltip=f"Traffic ({sec['kind']}): +{sec['delay_min']:.0f} min, "
                                    f"about {sec['speed'] or '?'} km/h").add_to(jams)
        jams.add_to(m)

    folium.Marker(trip["start"], tooltip="Start: " + trip["from"],
                  icon=folium.Icon(color="blue", icon="play")).add_to(m)
    folium.Marker(trip["end"], tooltip="Finish: " + trip["to"],
                  icon=folium.Icon(color="black", icon="flag")).add_to(m)

    # Every known charger near the chosen road.
    pits = {(s["lat"], s["lon"]) for s in best["stops"]} if best else set()
    every = folium.FeatureGroup(name="All chargers on your road")
    for c in route.get("all_chargers") or route["chargers"]:
        if (c["lat"], c["lon"]) in pits:
            continue
        folium.CircleMarker([c["lat"], c["lon"]], radius=7, color=power_color(c["kw"]), weight=2,
                            fill=True, fill_opacity=0.7, tooltip=f"{c['name']} · {c['kw']:.0f} kW",
                            popup=charger_popup(c, car)).add_to(every)
    every.add_to(m)

    pit_group = folium.FeatureGroup(name="Your pit stops")
    # best["stops"] = the chargers; best["result"]["stops"] = what happens there.
    stops = zip(best["stops"], best["result"]["stops"]) if best else []
    for i, (charger, pit) in enumerate(stops, 1):
        folium.Marker([charger["lat"], charger["lon"]], tooltip=f"PIT {i}: {charger['name']}",
                      popup=charger_popup(charger, car, pit=pit),
                      icon=folium.Icon(color="green", icon="flash")).add_to(pit_group)
    pit_group.add_to(m)

    folium.LayerControl(collapsed=True).add_to(m)
    return m


def timeline_rows(trip, route, best):
    """Start, each pit stop and the finish, for the race timeline table."""
    if not best:
        return []
    result = best["result"]
    rows = [{"Point": "Start: " + trip["from"], "Route km": 0, "Time from start": "0 min",
             "Battery in": None, "Charging": "", "Battery out": result["profile"][0][1] * 100}]
    for i, s in enumerate(result["stops"], 1):
        rows.append({"Point": f"Pit {i}: {s['name']}", "Route km": round(s["at_km"]),
                     "Time from start": fmt_hours(s["arrive_hours"]),
                     "Battery in": s["arrive_soc"] * 100,
                     "Charging": f"{s['charge_min']:.0f} min + 5 min stop",
                     "Battery out": s["leave_soc"] * 100})
    rows.append({"Point": "Finish: " + trip["to"], "Route km": round(route["km"]),
                 "Time from start": fmt_hours(result["hours"]),
                 "Battery in": result["arrival_soc"] * 100, "Charging": "", "Battery out": None})
    return rows
