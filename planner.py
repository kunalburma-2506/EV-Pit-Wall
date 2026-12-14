"""planner.py - drive the trip segment by segment and compare pit-stop strategies."""
from model import kwh_per_km

CHARGE_TO = 0.80        # charge up to 80% at every stop
CHARGE_EFFICIENCY = 0.75  # real average power is 75% of the max (charging slows down)
STOP_OVERHEAD_MIN = 5   # parking, plugging in, paying
MIN_SAFE_SOC = 0.10     # never plan to go below 10%
MIN_GAP_KM = 40         # two stops must be at least 40 km apart
REF_SPEED = 90          # OSRM's driving time is treated as cruising at 90 km/h


def simulate_trip(segments, stops, params, car, temp,
                  energy_mult=1.0, speed_mult=1.0, temp_add=0.0, queues=None):
    """Drive the whole route once.

    stops: list of chargers (each has at_km and kw) where we charge.
    energy_mult, speed_mult, temp_add, queues: random changes used by risk.py.
    Returns hours, lowest battery level, arrival level and the battery profile.
    """
    battery = car["battery_kwh"]
    soc = params["start_soc"]  # state of charge, 0.0 to 1.0
    speed = params["speed"] * speed_mult
    trip_temp = temp + params["temp_shift"] + temp_add

    # Which segment does each stop belong to? (the one ending closest to it)
    stop_at_segment = {}
    for i, stop in enumerate(stops):
        nearest = min(range(len(segments)), key=lambda k: abs(segments[k]["end_km"] - stop["at_km"]))
        stop_at_segment[nearest] = i

    hours = 0.0
    lowest = soc
    profile = [(0.0, soc)]  # (km, battery level) points for the "tyre wear" chart
    stop_log = []

    for k, seg in enumerate(segments):
        energy = kwh_per_km(speed, trip_temp, seg["slope"], car) * seg["km"] * energy_mult
        soc -= energy / battery
        hours += seg["hours"] * REF_SPEED / speed
        lowest = min(lowest, soc)
        profile.append((seg["end_km"], soc))

        if k in stop_at_segment:
            i = stop_at_segment[k]
            stop = stops[i]
            arrive_soc = soc
            arrive_hours = hours
            charge_min = 0.0
            if soc < CHARGE_TO:
                power = min(stop["kw"], car["max_dc_kw"]) * CHARGE_EFFICIENCY
                charge_min = (CHARGE_TO - soc) * battery / power * 60
                soc = CHARGE_TO
            queue = params["queue_min"] + (queues[i] if queues else 0.0)
            hours += (charge_min + STOP_OVERHEAD_MIN + queue) / 60
            profile.append((seg["end_km"], soc))
            stop_log.append({"name": stop["name"], "at_km": stop["at_km"], "kw": stop["kw"],
                             "lat": stop.get("lat"), "lon": stop.get("lon"),
                             "arrive_hours": arrive_hours, "arrive_soc": arrive_soc,
                             "charge_min": charge_min, "queue_min": queue, "leave_soc": soc})

    return {"hours": hours, "lowest_soc": lowest, "arrival_soc": soc,
            "profile": profile, "stops": stop_log}


def make_plans(segments, chargers, params, car, temp):
    """Try 0, 1 and 2 stops. Keep the fastest safe plan of each stop count.

    Returns (plans, skipped). skipped explains stop counts with no safe plan.
    """
    options = {0: [[]], 1: [[c] for c in chargers], 2: []}
    for i in range(len(chargers)):
        for j in range(i + 1, len(chargers)):
            if abs(chargers[j]["at_km"] - chargers[i]["at_km"]) >= MIN_GAP_KM:
                options[2].append([chargers[i], chargers[j]])

    plans, skipped = [], []
    for count, letter in zip((0, 1, 2), "ABC"):
        name = f"Strategy {letter}"  # fixed: A = no stop, B = 1 stop, C = 2 stops
        label = f"{name} ({count} stop{'s' if count != 1 else ''})"
        best, closest = None, None
        for stops in options[count]:
            result = simulate_trip(segments, stops, params, car, temp)
            if closest is None or result["lowest_soc"] > closest:
                closest = result["lowest_soc"]
            if result["lowest_soc"] < MIN_SAFE_SOC:
                continue  # unsafe: battery would drop under 10%
            if best is None or result["hours"] < best["result"]["hours"]:
                best = {"stops": stops, "result": result}
        if best:
            best["stop_count"] = count
            best["name"] = name
            plans.append(best)
        elif closest is None:
            skipped.append(f"{label}: not enough chargers on this route.")
        else:
            skipped.append(f"{label}: not safe, the battery would drop to {closest * 100:.0f}%.")
    return plans, skipped
