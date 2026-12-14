"""whatif.py - read "what if" questions (simple keyword rules) and explain plans."""
import re

from risk import fmt_hours, fmt_pct

HELP = ("I can answer things like: \"10 km/h faster\", \"drive at 100 km/h\", \"start at 70%\", "
        "\"20 minute queue\", \"8 degrees colder\".")


def clamp(value, low, high):
    return max(low, min(high, value))


def parse_whatif(text, base_params):
    """Returns (new_params, changes). changes is an empty list if nothing was understood."""
    t = text.lower()
    p = dict(base_params)
    changes = []

    m = re.search(r"(\d+)\s*(?:km/?h|kmph|kph)\s*(faster|slower)", t)
    if m:
        delta = int(m.group(1)) * (1 if m.group(2) == "faster" else -1)
        p["speed"] = clamp(p["speed"] + delta, 50, 130)
        changes.append(f"cruise at {p['speed']:.0f} km/h")
    else:
        m = re.search(r"(?:at|drive|cruise|speed)\D{0,10}(\d+)\s*(?:km/?h|kmph|kph)", t)
        if m:
            p["speed"] = clamp(int(m.group(1)), 50, 130)
            changes.append(f"cruise at {p['speed']:.0f} km/h")

    m = re.search(r"(?:start|begin|leave)\D{0,20}(\d+)\s*%", t)
    if m:
        p["start_soc"] = clamp(int(m.group(1)) / 100, 0.2, 1.0)
        changes.append(f"start with {p['start_soc'] * 100:.0f}% battery")

    m = re.search(r"(\d+)\s*(?:min|mins|minute|minutes)\D{0,10}(?:queue|wait|line)", t) or \
        re.search(r"(?:queue|wait|line)\D{0,15}(\d+)\s*(?:min|mins|minute|minutes)", t)
    if m:
        p["queue_min"] = clamp(int(m.group(1)), 0, 60)
        changes.append(f"wait {p['queue_min']:.0f} min at every charger")

    m = re.search(r"(\d+)\s*(?:degrees?|deg|°\s*c?|c\b)\s*(colder|cooler|hotter|warmer)", t)
    if m:
        delta = int(m.group(1)) * (-1 if m.group(2) in ("colder", "cooler") else 1)
        p["temp_shift"] = clamp(p["temp_shift"] + delta, -20, 20)
        changes.append(f"{abs(delta)} degrees {m.group(2)}")

    return p, changes


def compare(old_best, new_best):
    """One sentence comparing the base plan with the what-if plan."""
    if new_best is None:
        return "With that change, no strategy keeps the battery above 10%. Don't do it!"
    if old_best is None:
        return f"That makes the trip possible: about {fmt_hours(new_best['risk']['typical'])}."
    diff = (new_best["risk"]["typical"] - old_best["risk"]["typical"]) * 60
    if abs(diff) < 1:
        timing = "You would arrive at about the same time"
    elif diff < 0:
        timing = f"You would arrive about {abs(diff):.0f} min sooner"
    else:
        timing = f"You would arrive about {diff:.0f} min later"
    old_p = fmt_pct(old_best["risk"]["p_safe"])
    new_p = fmt_pct(new_best["risk"]["p_safe"])
    return f"{timing}, and confidence goes from {old_p} to {new_p}."


def describe_stops(plan):
    if not plan["stops"]:
        return "no pit stop"
    parts = [f"{s['name']} (km {s['at_km']:.0f}, {s['kw']:.0f} kW)" for s in plan["stops"]]
    if len(parts) > 1:
        return "stop at " + ", ".join(parts[:-1]) + " and " + parts[-1]
    return "stop at " + parts[0]


def explain_plan(best, plans):
    """The "Why this plan" text."""
    if best is None:
        return ("No road has known chargers close enough together for this car, so no plan keeps the "
                "battery above 10%. A car with a bigger battery, a different route, or more charger data "
                "would be needed; slower driving only helps a little.")
    r = best["risk"]
    text = (f"**{best['name']}** ({best.get('desc', '')}): {describe_stops(best)}. "
            f"Typical arrival time {fmt_hours(r['typical'])}, arriving with "
            f"{best['result']['arrival_soc'] * 100:.0f}% battery. "
            f"In 1,000 simulated trips with random traffic, weather and charger queues, "
            f"the battery stayed above 10% in {fmt_pct(r['p_safe'])} of them. ")
    if r["p_safe"] >= 0.90:
        text += "It is the fastest strategy with at least 90% confidence."
    else:
        text += "No strategy reaches 90% confidence, so this is the safest one."
    faster = [p for p in plans if p is not best and p["risk"]["typical"] < r["typical"]]
    if faster:
        f = faster[0]
        text += (f" {f['name']} is about {(r['typical'] - f['risk']['typical']) * 60:.0f} min faster, "
                 f"but only {fmt_pct(f['risk']['p_safe'])} safe.")
    return text
