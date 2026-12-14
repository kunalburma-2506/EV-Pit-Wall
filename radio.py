"""radio.py - Team radio answered by Claude (Anthropic API).

Claude reads a summary of YOUR trip (roads, chargers, strategies, forecast) and answers
any question about it. For any "what if", Claude must call our simulator through the
run_whatif tool: the simulation does all the maths, Claude only explains it.
Needs ANTHROPIC_API_KEY in the environment; without it the app keeps the simple
keyword radio (whatif.py).
"""
import json
import os

from forecast import summary as forecast_summary
from model import CARS
from risk import fmt_hours, fmt_pct
from whatif import clamp

MODEL = "claude-opus-5-5"

SYSTEM = """You are the race engineer on the "EV Pit Wall" team radio. The driver is planning an \
electric-car road trip; charging stops are "pit stops". Answer their questions about THIS trip.

Rules:
- Use only the TRIP DATA below and results from the run_whatif tool. Never estimate energy, \
range, battery %, times or risk yourself: if the answer needs a number that is not in the data, \
call run_whatif (it runs the app's own simulation and Monte Carlo risk check).
- run_whatif never changes the driver's plan; compare its result with the base plan.
- Be honest about limits: the energy model is simplified, the risk check's random variation is \
an assumption, charger data comes from Open Charge Map and is incomplete (especially in India), \
and traffic is a snapshot. If something is unknown (prices, opening hours, a charger's \
current status), say so instead of guessing.
- Keep answers short and clear (2-6 sentences, or a short list). A little F1 radio flavour is \
fine ("Box, box"), but clarity first. Use km, km/h, minutes, % and kWh."""

TOOLS = [{
    "name": "run_whatif",
    "description": ("Re-run the app's trip planner with changed settings and return the new best "
                    "strategy, its typical time, the chance the battery stays above 10%, and the "
                    "stops. Use it for every what-if question (speed, starting battery, charger "
                    "queues, temperature, a different car). Leave out settings that don't change."),
    "eager_input_streaming": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "speed_kmh": {"type": "integer", "description": "Cruise speed, 50-130 km/h"},
            "start_battery_pct": {"type": "integer", "description": "Starting battery, 20-100 %"},
            "queue_min": {"type": "integer", "description": "Minutes of queue at every charger, 0-60"},
            "temp_change_c": {"type": "integer",
                              "description": "Degrees warmer (+) or colder (-) than now, -20 to 20"},
            "car": {"type": "string", "enum": list(CARS), "description": "A different car"},
        },
        "additionalProperties": False,
    },
}]


def available():
    """True if an Anthropic key is set (then the radio uses Claude)."""
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def plan_brief(plan):
    if plan is None:
        return None
    r, res = plan["risk"], plan["result"]
    return {
        "name": plan["name"], "description": plan["desc"], "recommended": plan["recommended"],
        "typical_time": fmt_hours(r["typical"]), "likely_range": f"{fmt_hours(r['fast'])} to {fmt_hours(r['slow'])}",
        "battery_stays_above_10pct": fmt_pct(r["p_safe"]),
        "arrive_with_pct": round(res["arrival_soc"] * 100),
        "stops": [{"charger": s["name"], "route_km": round(s["at_km"]), "charger_kw": s["kw"],
                   "arrive_after": fmt_hours(s["arrive_hours"]), "arrive_pct": round(s["arrive_soc"] * 100),
                   "charge_min": round(s["charge_min"]), "leave_pct": round(s["leave_soc"] * 100)}
                  for s in res["stops"]],
    }


def trip_data(trip, routes, base):
    """The trip facts Claude may use (built from the app's own results)."""
    params = base["params"]
    car = CARS[params["car"]]
    best = base["best"]
    road = routes[best["route_index"]] if best else routes[0]
    fc = forecast_summary(road, best, params, car, trip["temp"])
    return {
        "from": trip["from"], "to": trip["to"], "temperature_c": round(trip["temp"]),
        "settings": {"car": params["car"], "start_battery_pct": round(params["start_soc"] * 100),
                     "speed_kmh": params["speed"], "queue_min": params["queue_min"],
                     "temp_change_c": params["temp_shift"]},
        "car": {k: car[k] for k in ("battery_kwh", "base_kwh_km", "mass_kg", "max_dc_kw")},
        "roads": [{
            "km": round(r["km"]), "road_names": r.get("road") or "",
            "known_fast_chargers": [{"name": c["name"], "route_km": round(c["at_km"]), "kw": c["kw"]}
                                    for c in r["chargers"]],
            "all_known_chargers": len(r.get("all_chargers") or r["chargers"]),
            "charger_data": "Open Charge Map" if r["charger_source"] == "live" else "backup list",
            "live_traffic_delay_min": round(r["traffic"]["delay_min"]) if r.get("traffic") else "no live traffic data",
        } for r in routes],
        "strategies": [plan_brief(p) for p in base["plans"]],
        "roads_without_a_safe_plan": base["skipped"],
        "forecast_on_recommended_road": {
            "range_from_start_charge_km": round(fc["start_range_km"]),
            "energy_for_whole_trip_kwh": round(fc["energy_kwh"], 1),
            "average_use_kwh_per_100km": round(fc["use_per_100"], 1),
            "driving_time": fmt_hours(fc["drive_hours"]), "charging_time": fmt_hours(fc["charge_hours"]),
            "without_charging_battery_hits_10pct_at_km": round(fc["runs_out_km"]) if fc["runs_out_km"] else None,
        },
    }


def whatif_params(args, base_params):
    """Check the tool input (it can arrive cut off) and turn it into planner settings.
    Returns (params, None) or (None, error text)."""
    if not isinstance(args, dict):
        return None, "input was not an object"
    p = dict(base_params)
    ints = {"speed_kmh": (50, 130), "start_battery_pct": (20, 100), "queue_min": (0, 60),
            "temp_change_c": (-20, 20)}
    for key, (low, high) in ints.items():
        if key in args:
            if not isinstance(args[key], (int, float)) or isinstance(args[key], bool):
                return None, f"{key} must be a number"
            value = clamp(int(args[key]), low, high)
            if key == "speed_kmh":
                p["speed"] = value
            elif key == "start_battery_pct":
                p["start_soc"] = value / 100
            elif key == "queue_min":
                p["queue_min"] = value
            else:
                p["temp_shift"] = value
    if "car" in args:
        if args["car"] not in CARS:
            return None, f"unknown car {args['car']!r}"
        p["car"] = args["car"]
    extra = set(args) - set(ints) - {"car"}
    if extra:
        return None, f"unknown settings {sorted(extra)}"
    return p, None


def ask(client, history, question, trip, routes, base, plan_fn):
    """Stream Claude's answer. Yields text pieces; appends the turn to `history`.

    history: list of API messages kept in st.session_state (full content blocks, so
    thinking blocks are passed back unchanged). plan_fn(params) runs our planner."""
    import anthropic  # only needed when the key is set

    system = [{"type": "text", "cache_control": {"type": "ephemeral"},
               "text": SYSTEM + "\n\nTRIP DATA (JSON):\n" + json.dumps(trip_data(trip, routes, base), indent=1)}]
    start = len(history)
    history.append({"role": "user", "content": question})
    for _ in range(4):  # at most a few tool rounds per question
        try:
            with client.beta.messages.stream(
                model=MODEL, max_tokens=8000, system=system, tools=TOOLS, messages=history,
                output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            ) as stream:
                for text in stream.text_stream:
                    yield text
                response = stream.get_final_message()
        except ValueError:
            yield "\n\n(The radio crackled; please ask again.)"
            del history[start:]  # forget the failed question, keep the chat valid
            return
        except anthropic.AuthenticationError:
            yield "The Anthropic API key was refused. Check ANTHROPIC_API_KEY."
            del history[start:]  # forget the failed question, keep the chat valid
            return
        except anthropic.RateLimitError:
            yield "Too many questions at once (rate limit). Try again in a minute."
            del history[start:]  # forget the failed question, keep the chat valid
            return
        except anthropic.APIConnectionError:
            yield "No connection to Claude right now. Check the internet."
            del history[start:]  # forget the failed question, keep the chat valid
            return
        except anthropic.APIStatusError as e:
            yield f"Claude is unavailable right now (error {e.status_code})."
            del history[start:]  # forget the failed question, keep the chat valid
            return

        history.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in response.content]})
        tool_uses = [b for b in response.content if b.type == "tool_use"]
        if response.stop_reason == "refusal":
            yield "\n\nI can't help with that one. Ask me about the trip."
            return
        if not tool_uses:
            return
        if response.stop_reason == "max_tokens":
            yield "\n\n(Answer cut off.)"
            return

        results = []
        for block in tool_uses:
            params, error = whatif_params(block.input, base["params"])
            if error:
                results.append({"type": "tool_result", "tool_use_id": block.id, "is_error": True,
                                "content": json.dumps({"INVALID_INPUT": error, "input": block.input})})
                continue
            yield "\n\n_Running the simulator..._\n\n"
            new = plan_fn(params)
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": json.dumps({
                "settings": {"car": params["car"], "speed_kmh": params["speed"],
                             "start_battery_pct": round(params["start_soc"] * 100),
                             "queue_min": params["queue_min"], "temp_change_c": params["temp_shift"]},
                "best_strategy": plan_brief(new["best"]),
                "all_strategies": [plan_brief(p) for p in new["plans"]],
                "roads_without_a_safe_plan": new["skipped"],
            })})
        history.append({"role": "user", "content": results})
    yield "\n\n(Stopped after several simulator runs.)"
