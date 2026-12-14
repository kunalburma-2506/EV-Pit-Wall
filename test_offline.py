"""Offline tests on a made-up 300 km route. Run: python test_offline.py"""
import os

from engine import DEFAULT_PARAMS, pick_best, plan_trip
from model import CARS, kwh_per_km, range_km
from planner import simulate_trip
from risk import fmt_hours, run_risk
from whatif import compare, explain_plan, parse_whatif

CAR = CARS[DEFAULT_PARAMS["car"]]


def synthetic_trip(km=300, n=60):
    seg_km = km / n
    segments = []
    for i in range(n):
        slope = 0.01 if 20 <= i < 25 else (-0.01 if 25 <= i < 30 else 0.0)  # one hill
        segments.append({"km": seg_km, "end_km": seg_km * (i + 1), "slope": slope,
                         "lat": 27.0 + i * 0.02, "lon": 76.0, "hours": seg_km / 70})
    chargers = [{"name": f"Charger {k}", "at_km": k, "kw": kw, "lat": 0, "lon": 0}
                for k, kw in [(100, 60), (150, 30), (200, 50)]]
    return {"segments": segments, "chargers": chargers, "temp": 25.0}


def test_model_numbers():
    assert abs(kwh_per_km(80, 22, 0, CAR) - 0.16) < 1e-9          # the base case
    assert kwh_per_km(100, 22, 0, CAR) > kwh_per_km(80, 22, 0, CAR)  # faster uses more
    assert abs(kwh_per_km(80, 12, 0, CAR) - 0.16 * 1.10) < 1e-9    # 10 C colder: +10%
    up = kwh_per_km(80, 22, 0.01, CAR) - 0.16
    down = 0.16 - kwh_per_km(80, 22, -0.01, CAR)
    assert abs(down - 0.6 * up) < 1e-9                             # downhill gets 60% back
    assert abs(range_km(CAR, 80, 22) - 250) < 1e-9                 # 40 kWh / 0.16 kWh per km


def test_simulate_and_charging():
    trip = synthetic_trip()
    no_stop = simulate_trip(trip["segments"], [], DEFAULT_PARAMS, CAR, 25)
    assert no_stop["lowest_soc"] < 0.10        # 300 km is too far without charging
    one = simulate_trip(trip["segments"], [trip["chargers"][0]], DEFAULT_PARAMS, CAR, 25)
    assert one["hours"] > no_stop["hours"]     # charging costs time
    assert len(one["stops"]) == 1
    assert one["profile"][0] == (0.0, 0.9)


def test_plans_and_risk():
    trip = synthetic_trip()
    result = plan_trip(trip, DEFAULT_PARAMS)
    counts = [p["stop_count"] for p in result["plans"]]
    assert 0 not in counts and 1 in counts and 2 in counts
    assert any("0 stops" in s for s in result["skipped"])
    for p in result["plans"]:
        assert p["result"]["lowest_soc"] >= 0.10
        r = p["risk"]
        assert 0 <= r["p_safe"] <= 1 and r["fast"] <= r["typical"] <= r["slow"]
    assert result["best"] is not None
    # Same seed, same answer.
    stops = result["best"]["stops"]
    a = run_risk(trip["segments"], stops, DEFAULT_PARAMS, CAR, 25)
    b = run_risk(trip["segments"], stops, DEFAULT_PARAMS, CAR, 25)
    assert a == b


def test_every_car():
    needed = {"battery_kwh", "base_kwh_km", "mass_kg", "max_dc_kw"}
    trip = synthetic_trip()
    here = os.path.dirname(os.path.abspath(__file__))
    for name, car in CARS.items():
        assert needed <= set(car) and all(car[k] > 0 for k in needed), name
        assert os.path.exists(os.path.join(here, "static", "models", car["model"] + ".glb")), name
        result = plan_trip(trip, dict(DEFAULT_PARAMS, car=name))
        assert result["params"]["car"] == name
    # A bigger battery should never need more stops than a smaller one.
    small = plan_trip(trip, dict(DEFAULT_PARAMS, car="Tata Tiago EV (24 kWh)"))["best"]
    big = plan_trip(trip, dict(DEFAULT_PARAMS, car="Hyundai Ioniq 5 (72.6 kWh)"))["best"]
    assert big["stop_count"] <= (small["stop_count"] if small else 99)


def test_pick_best():
    fast_risky = {"risk": {"p_safe": 0.80, "typical": 4.0}}
    slow_safe = {"risk": {"p_safe": 0.95, "typical": 5.0}}
    slower_safe = {"risk": {"p_safe": 0.99, "typical": 5.5}}
    assert pick_best([fast_risky, slow_safe, slower_safe]) is slow_safe
    assert pick_best([fast_risky, {"risk": {"p_safe": 0.85, "typical": 6}}])["risk"]["p_safe"] == 0.85
    assert pick_best([]) is None


def test_whatif_parsing():
    base = dict(DEFAULT_PARAMS)
    p, c = parse_whatif("What if I drive 10 km/h faster?", base)
    assert p["speed"] == 100 and c
    p, _ = parse_whatif("start at 70%", base)
    assert p["start_soc"] == 0.7
    p, _ = parse_whatif("what about a 20 minute queue", base)
    assert p["queue_min"] == 20
    p, _ = parse_whatif("8 degrees colder", base)
    assert p["temp_shift"] == -8
    p, _ = parse_whatif("drive at 300 km/h", base)
    assert p["speed"] == 130  # clamped
    _, c = parse_whatif("hello", base)
    assert c == []
    assert base == DEFAULT_PARAMS  # the base plan is never changed


def test_texts():
    old = {"risk": {"p_safe": 0.96, "typical": 5.0}}
    new = {"risk": {"p_safe": 0.88, "typical": 4.8}}
    assert compare(old, new) == "You would arrive about 12 min sooner, and confidence goes from 96% to 88%."
    assert "no strategy" in compare(old, None).lower()
    assert fmt_hours(4.58) == "4 h 35 min"
    result = plan_trip(synthetic_trip(), DEFAULT_PARAMS)
    assert result["best"]["name"] in explain_plan(result["best"], result["plans"])


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for test in tests:
        test()
        print("PASS", test.__name__)
    print(f"All {len(tests)} offline tests passed.")
