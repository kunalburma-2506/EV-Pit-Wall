"""planner.py - drive the trip segment by segment and build pit-stop strategies.

A strategy = a road + the chargers you stop at. For every road we look for:
- the FASTEST plan: the fewest minutes spent charging, battery never below 10%;
- an EXTRA BUFFER plan: reach every charger (and the finish) with at least 25%,
  which usually means one more, shorter stop, so bad luck hurts less.
Roads where no plan keeps the battery above 10% are dropped, with the reason.
"""
from model import kwh_per_km
from traffic import STOP_GO_EXTRA, STOP_GO_SPEED

CHARGE_TO = 0.80        # charge up to 80% at every stop
CHARGE_EFFICIENCY = 0.75  # real average power is 75% of the max (charging slows down)
STOP_OVERHEAD_MIN = 5   # parking, plugging in, paying
MIN_SAFE_SOC = 0.10     # never plan to go below 10%
BUFFER_SOC = 0.25       # the "extra buffer" strategy arrives everywhere with 25%+
REF_SPEED = 90          # OSRM's driving time is treated as cruising at 90 km/h


def segment_drive(seg, speed, trip_temp, car, energy_mult=1.0):
    """(kWh used, hours) for one road segment, including live traffic if we have it."""
    drive_speed = min(speed, seg.get("traffic_speed") or speed)
    per_km = kwh_per_km(drive_speed, trip_temp, seg["slope"], car)
    if drive_speed < STOP_GO_SPEED:
        per_km *= 1 + STOP_GO_EXTRA  # stop-and-go traffic
    hours = seg["hours"] * REF_SPEED / speed + seg.get("traffic_delay_h", 0.0)
    return per_km * seg["km"] * energy_mult, hours


def charge_minutes(arrive_soc, charger, car):
    if arrive_soc >= CHARGE_TO:
        return 0.0
    power = min(charger["kw"], car["max_dc_kw"]) * CHARGE_EFFICIENCY
    return (CHARGE_TO - arrive_soc) * car["battery_kwh"] / power * 60


def nearest_segment(segments, at_km):
    return min(range(len(segments)), key=lambda k: abs(segments[k]["end_km"] - at_km))


def simulate_trip(segments, stops, params, car, temp,
                  energy_mult=1.0, speed_mult=1.0, temp_add=0.0, queues=None):
    """Drive the whole route once.

    stops: list of chargers (each has at_km and kw) where we charge.
    energy_mult, speed_mult, temp_add, queues: random changes used by risk.py.
    Returns hours, lowest battery level, arrival level, the battery profile
    [(km, battery level, hours from start), ...] and what happens at each stop.
    """
    battery = car["battery_kwh"]
    soc = params["start_soc"]  # state of charge, 0.0 to 1.0
    speed = params["speed"] * speed_mult
    trip_temp = temp + params["temp_shift"] + temp_add

    stop_at_segment = {}
    for i, stop in enumerate(stops):
        stop_at_segment[nearest_segment(segments, stop["at_km"])] = i

    hours = 0.0
    lowest = soc
    profile = [(0.0, soc, 0.0)]
    stop_log = []

    for k, seg in enumerate(segments):
        energy, seg_hours = segment_drive(seg, speed, trip_temp, car, energy_mult)
        soc -= energy / battery
        hours += seg_hours
        lowest = min(lowest, soc)
        profile.append((seg["end_km"], soc, hours))

        if k in stop_at_segment:
            i = stop_at_segment[k]
            stop = stops[i]
            arrive_soc, arrive_hours = soc, hours
            minutes = charge_minutes(soc, stop, car)
            soc = max(soc, CHARGE_TO)
            queue = params["queue_min"] + (queues[i] if queues else 0.0)
            hours += (minutes + STOP_OVERHEAD_MIN + queue) / 60
            profile.append((seg["end_km"], soc, hours))
            stop_log.append({"name": stop["name"], "at_km": stop["at_km"], "kw": stop["kw"],
                             "lat": stop.get("lat"), "lon": stop.get("lon"),
                             "arrive_hours": arrive_hours, "arrive_soc": arrive_soc,
                             "charge_min": minutes, "queue_min": queue, "leave_soc": soc})

    return {"hours": hours, "lowest_soc": lowest, "arrival_soc": soc,
            "profile": profile, "stops": stop_log}


def best_stops(segments, chargers, params, car, temp, floor=MIN_SAFE_SOC):
    """The chargers that cost the fewest minutes of stopping while the battery never
    drops below `floor`. Returns a list of chargers (maybe empty), or None if impossible.

    How: walk through the chargers from start to finish and remember, for each one,
    the cheapest way to get there ("dynamic programming"). Every stop charges to 80%.
    """
    battery = car["battery_kwh"]
    trip_temp = temp + params["temp_shift"]
    used = [0.0]  # kWh used from the start to the end of each segment
    for seg in segments:
        used.append(used[-1] + segment_drive(seg, params["speed"], trip_temp, car)[0])

    # Nodes: the start (position 0), then each charger (end of its segment).
    nodes = [{"pos": 0, "charger": None}]
    for c in sorted(chargers, key=lambda c: c["at_km"]):
        nodes.append({"pos": nearest_segment(segments, c["at_km"]) + 1, "charger": c})
    finish = len(segments)

    inf = float("inf")
    cost = [inf] * len(nodes)  # cheapest minutes of stopping to reach each node
    came_from = [None] * len(nodes)
    cost[0] = 0.0
    best_finish, finish_from = inf, None

    for i, node in enumerate(nodes):
        if cost[i] == inf:
            continue
        leave = params["start_soc"] if i == 0 else CHARGE_TO
        pos, peak = node["pos"], used[node["pos"]]
        j = i + 1
        for k in range(pos + 1, finish + 1):
            peak = max(peak, used[k])  # downhill gives energy back, so track the worst point
            if leave - (peak - used[pos]) / battery < floor:
                break  # the battery can't get further from this node
            while j < len(nodes) and nodes[j]["pos"] <= k:
                if nodes[j]["pos"] == k:
                    arrive = leave - (used[k] - used[pos]) / battery
                    c = cost[i] + charge_minutes(arrive, nodes[j]["charger"], car) + STOP_OVERHEAD_MIN
                    if c < cost[j]:
                        cost[j], came_from[j] = c, i
                j += 1
            if k == finish and cost[i] < best_finish:
                best_finish, finish_from = cost[i], i

    if finish_from is None:
        return None
    stops, i = [], finish_from
    while i:  # walk back to the start
        stops.append(nodes[i]["charger"])
        i = came_from[i]
    return stops[::-1]


def one_charge_km(car, params, temp):
    """How far 80% -> 10% gets you on a flat road at this speed and temperature."""
    per_km = kwh_per_km(params["speed"], temp + params["temp_shift"], 0, car)
    return (CHARGE_TO - MIN_SAFE_SOC) * car["battery_kwh"] / per_km


def longest_gap(route):
    """(length, from_km, to_km) of the longest stretch with no known charger."""
    marks = [0.0] + [c["at_km"] for c in route.get("all_chargers") or route["chargers"]] + [route["km"]]
    return max((b - a, a, b) for a, b in zip(marks, marks[1:]))


def road_label(route, routes):
    via = f" ({route['road']})" if route.get("road") else ""
    if route is routes[0]:
        return "Main road" + via
    extra = route["km"] - routes[0]["km"]
    return f"Other road{via}, {extra:+.0f} km"


def slow_pool(route):
    """Fast chargers plus 7-25 kW ones: a last resort for roads with too few fast chargers."""
    slow = [c for c in route.get("all_chargers") or [] if 7 <= c["kw"] < 25]
    return sorted(route["chargers"] + slow, key=lambda c: c["at_km"]) if slow else []


def make_plans(routes, params, car, temp):
    """All sensible strategies over all roads. Returns (plans, skipped)."""
    plans, skipped, seen = [], [], set()
    for r, route in enumerate(routes):
        label = road_label(route, routes)
        found = False
        for pool, slow in ((route["chargers"], False), (slow_pool(route), True)):
            if found or (slow and not pool):
                continue
            for kind, floor in (("fastest", MIN_SAFE_SOC), ("extra buffer", BUFFER_SOC)):
                stops = best_stops(route["segments"], pool, params, car, temp, floor)
                if stops is None:
                    continue
                key = (r, tuple(round(s["at_km"]) for s in stops))
                if key in seen:
                    continue  # same stops as the fastest plan: not a real alternative
                seen.add(key)
                result = simulate_trip(route["segments"], stops, params, car, temp)
                if result["lowest_soc"] < MIN_SAFE_SOC:
                    continue
                found = True
                n = len(stops)
                desc = f"{label} · {n} stop{'s' if n != 1 else ''} · {kind}"
                if slow:
                    desc += " · needs slow AC chargers"
                plans.append({"route_index": r, "road": label, "kind": kind, "stops": stops,
                              "stop_count": n, "result": result, "desc": desc, "slow": slow})
        if not found:
            gap, a, b = longest_gap(route)
            known = len(route.get("all_chargers") or route["chargers"])
            skipped.append(
                f"{label}: no safe plan. The longest stretch with no known charger is {gap:.0f} km "
                f"(km {a:.0f} to {b:.0f}), but one charge (80% down to 10%) only covers about "
                f"{one_charge_km(car, params, temp):.0f} km. Open Charge Map lists {known} "
                f"charger{'s' if known != 1 else ''} near this road.")
    return plans, skipped
