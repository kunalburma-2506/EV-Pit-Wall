"""forecast.py - the detailed trip forecast: what happens along the road at your
starting battery and cruise speed (checkpoints, energy, range left, traffic)."""
from model import kwh_per_km
from planner import MIN_SAFE_SOC, segment_drive, simulate_trip
from risk import fmt_hours


def summary(route, plan, params, car, temp):
    """Headline numbers for the forecast."""
    trip_temp = temp + params["temp_shift"]
    per_km_flat = kwh_per_km(params["speed"], trip_temp, 0, car)
    energy = sum(segment_drive(s, params["speed"], trip_temp, car)[0] for s in route["segments"])
    result = plan["result"] if plan else simulate_trip(route["segments"], [], params, car, temp)
    charge_min = sum(s["charge_min"] + 5 + s["queue_min"] for s in result["stops"])
    traffic = route.get("traffic")
    return {
        "start_range_km": max(0.0, (params["start_soc"] - MIN_SAFE_SOC) * car["battery_kwh"] / per_km_flat),
        "energy_kwh": energy,
        "use_per_100": energy / route["km"] * 100,
        "drive_hours": result["hours"] - charge_min / 60,
        "charge_hours": charge_min / 60,
        "traffic_min": traffic["delay_min"] if traffic else None,
        "runs_out_km": runs_out(route, params, car, temp),
    }


def runs_out(route, params, car, temp):
    """Route km where the battery would reach 10% with NO charging (None if it never does)."""
    profile = simulate_trip(route["segments"], [], params, car, temp)["profile"]
    for km, soc, _ in profile:
        if soc < MIN_SAFE_SOC:
            return km
    return None


def checkpoints(route, plan, params, car, temp, count=12):
    """Rows for the forecast table: about `count` points along the road, plus every pit stop."""
    result = plan["result"] if plan else simulate_trip(route["segments"], [], params, car, temp)
    per_km = kwh_per_km(params["speed"], temp + params["temp_shift"], 0, car)
    step = nice_step(route["km"] / count)
    kms = [km for km, _, _ in result["profile"]]
    # Which profile km each pit stop happens at (the segment end nearest the charger).
    stop_at = {min(kms, key=lambda k: abs(k - s["at_km"])): s for s in result["stops"]}
    jams = (route.get("traffic") or {}).get("sections", [])

    rows, next_mark, last_km, seen_stop = [], 0.0, -1.0, set()
    for km, soc, hours in result["profile"]:
        if km in stop_at and km in seen_stop:
            continue  # the "after charging" point of a stop: already described
        is_stop = km in stop_at
        is_end = km == kms[-1]
        if not (km >= next_mark - 1e-6 or is_stop or is_end):
            continue
        if km >= next_mark - 1e-6:
            next_mark = (km // step + 1) * step
        event = ""
        for sec in jams:
            if last_km < sec["from_km"] <= km:
                event = f"Traffic ({sec['kind']}) around km {sec['from_km']:.0f}: about {sec['delay_min']:.0f} min slower"
        if is_stop:
            seen_stop.add(km)
            s = stop_at[km]
            event = (f"Pit stop: {s['name']}, charge {s['charge_min']:.0f} min "
                     f"({min(s['kw'], car['max_dc_kw']):.0f} kW) to {s['leave_soc'] * 100:.0f}%")
        if soc < MIN_SAFE_SOC:
            event = "Battery below 10%: you need a charger before this point"
        rows.append({
            "Route km": round(km),
            "Time from start": fmt_hours(hours),
            "Battery": max(0.0, soc * 100),
            "Energy left": f"{max(0.0, soc) * car['battery_kwh']:.1f} kWh",
            "Range left": f"{max(0.0, (soc - MIN_SAFE_SOC) * car['battery_kwh'] / per_km):.0f} km",
            "What happens": event,
        })
        last_km = km
    if rows:
        rows[0]["What happens"] = rows[0]["What happens"] or "Start"
        rows[-1]["What happens"] = rows[-1]["What happens"] or "Finish"
    return rows


def nice_step(raw):
    for step in (10, 20, 25, 50, 100, 200):
        if raw <= step:
            return step
    return 250
