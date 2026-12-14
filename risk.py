"""risk.py - Monte Carlo: drive each plan 1,000 times with random bad/good luck.

The amounts of randomness below are ASSUMPTIONS, not measured data.
"""
import math

import numpy as np

from planner import MIN_SAFE_SOC, simulate_trip

RUNS = 1000
SEED = 42  # fixed, so the same plan always gets the same answer


def run_risk(segments, stops, params, car, temp, runs=RUNS):
    rng = np.random.default_rng(SEED)
    hours, safe = [], 0
    for _ in range(runs):
        energy_mult = rng.normal(1, 0.08)   # traffic, wind, driving style
        speed_mult = rng.normal(1, 0.05)    # you drive a bit faster or slower
        temp_add = rng.normal(0, 2)         # weather forecast error
        # Each stop has a 30% chance of a queue, average 10 minutes.
        queues = [rng.exponential(10) if rng.random() < 0.3 else 0.0 for _ in stops]
        result = simulate_trip(segments, stops, params, car, temp,
                               energy_mult, speed_mult, temp_add, queues)
        hours.append(result["hours"])
        if result["lowest_soc"] >= MIN_SAFE_SOC:
            safe += 1
    fast, typical, slow = np.percentile(hours, [10, 50, 90])
    return {"p_safe": safe / runs, "fast": float(fast), "typical": float(typical), "slow": float(slow)}


def fmt_pct(p):
    """0.899 -> '89%'. Rounds DOWN, so a plan shown as 90% really is 90% or more."""
    return f"{math.floor(p * 100 + 1e-9)}%"


def fmt_hours(h):
    """4.58 -> '4 h 35 min'"""
    total = int(round(h * 60))
    return f"{total // 60} h {total % 60:02d} min"
