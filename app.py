"""app.py - EV Pit Wall. Run: streamlit run app.py"""
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from car3d import car_3d, model_for
import radio
from engine import (DEFAULT_PARAMS, load_trip, load_trip_cached, plan_trip, read_cached_trip, save_trip,
                    trip_routes)
from forecast import checkpoints
from forecast import summary as forecast_summary
from model import CARS, range_km
from risk import fmt_hours, fmt_pct
from trip_map import build_map, start_view
from whatif import HELP, compare, describe_stops, explain_plan, parse_whatif

st.set_page_config(page_title="EV Pit Wall", page_icon="🏁", layout="wide")

# Offline page: register the service worker (served by asgi_app.py). If the internet drops
# while the app is open, reload so the browser shows the saved "No signal" page.
st.html("""<script>
if (!window.evPitWallOffline) {
  window.evPitWallOffline = true;
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  window.addEventListener("offline", () => location.reload());
}
</script>""", unsafe_allow_javascript=True)

# ---------------- Sidebar ----------------
with st.sidebar:
    st.header(":material/sports_score: Race setup")
    CAR_NAME = st.selectbox("Car", list(CARS), index=list(CARS).index(DEFAULT_PARAMS["car"]))
    CAR = CARS[CAR_NAME]
    from_name = st.text_input("Start (grid)", "Delhi")
    to_name = st.text_input("Finish (chequered flag)", "Chandigarh")
    start_pct = st.slider("Starting battery (%)", 20, 100, int(DEFAULT_PARAMS["start_soc"] * 100), step=5)
    speed = st.slider("Cruise speed (km/h)", 60, 120, DEFAULT_PARAMS["speed"], step=5)
    demo_mode = st.checkbox("Demo mode (use saved route, no internet needed)")
    plan_clicked = st.button("Plan trip", type="primary", icon=":material/flag:", width="stretch")


@st.cache_data(ttl="6h", max_entries=100, show_spinner=False)
def load_trip_live(from_name, to_name):
    """The internet part, remembered for 6 hours: asking again for the same route is instant."""
    return load_trip(from_name, to_name)


@st.cache_resource
def claude_client():
    """One Anthropic client for the whole app (reads ANTHROPIC_API_KEY)."""
    import anthropic
    return anthropic.Anthropic()


@st.cache_data(max_entries=300, show_spinner=False)
def plan_trip_cached(trip, params):
    """The maths, remembered: the same trip and settings are not recalculated."""
    return plan_trip(trip, params)


def get_trip(from_name, to_name, demo_mode):
    """Returns (trip, message). Live first; the saved copy if the internet fails."""
    if demo_mode:
        return load_trip_cached(from_name, to_name), "Demo mode: using the saved route."
    try:
        trip = load_trip_live(from_name.strip(), to_name.strip())
        if read_cached_trip(from_name, to_name) is None:
            save_trip(trip, from_name, to_name)  # keep a copy for bad wifi (never overwrite the demo files)
        return trip, None
    except ValueError:
        raise  # place or route not found: show the real reason
    except Exception:
        trip = read_cached_trip(from_name, to_name)
        if trip is None:
            raise
        return trip, "Internet problem, so I used the saved copy of this route."


if plan_clicked:
    params = dict(DEFAULT_PARAMS, car=CAR_NAME, start_soc=start_pct / 100, speed=speed)
    with st.spinner("Pit wall is calculating the strategy..."):
        try:
            trip, message = get_trip(from_name, to_name, demo_mode)
            st.session_state.trip = trip
            st.session_state.message = message
            st.session_state.base = plan_trip_cached(trip, params)
            st.session_state.chat = []
            st.session_state.radio_history = []  # a new trip starts a new radio conversation
        except ValueError as e:
            st.error(str(e))
        except Exception as e:
            st.error(f"Could not load the route ({type(e).__name__}). Check the internet, "
                     "or tick Demo mode to use a saved route.")

# ---------------- Header ----------------
st.title(":red[EV] Pit Wall")
st.markdown(":red-badge[:material/sports_score: Race control] "
            "Plan charging like a pit stop, and see the risk.")

# ---------------- The car ----------------
trip = st.session_state.get("trip")
temp = trip["temp"] if trip else 25.0
with st.container(border=True):
    st.subheader(":material/electric_car: Your car")
    details, model_view = st.columns([1, 1], vertical_alignment="center")
    with details:
        st.markdown(f"**{CAR_NAME}**")
        a, b = st.columns(2)
        a.metric("Battery capacity", f"{CAR['battery_kwh']} kWh")
        b.metric("Charge at start", f"{CAR['battery_kwh'] * start_pct / 100:.0f} kWh",
                 help=f"{start_pct}% of {CAR['battery_kwh']} kWh")
        a.metric("Full-battery range", f"{range_km(CAR, speed, temp):.0f} km",
                 help=f"100% to 0% on a flat road at {speed} km/h and {temp:.0f} °C. A rough guide.")
        b.metric("Use at 80 km/h", f"{CAR['base_kwh_km'] * 100:.0f} kWh/100 km")
        a.metric("Fastest charging", f"{CAR['max_dc_kw']} kW DC")
        b.metric("Weight", f"{CAR['mass_kg']:,} kg")
        if not CAR_NAME.startswith("Compact EV"):
            st.caption("Approximate public figures; energy use is our own estimate.")
    with model_view:
        car_3d(CAR_NAME, CAR, start_pct / 100)
        _, real, credit, credit_url = model_for(CAR)
        model_credit = f"[{credit}]({credit_url})" if credit_url else credit
        st.caption(f"Gauge and glow show the starting charge. 3D model: {model_credit}.")

if "base" not in st.session_state:
    st.info("Set your route on the left and press **Plan trip**.", icon=":material/flag:")
    st.stop()

base = st.session_state.base
best = base["best"]
routes = trip_routes(trip)
route_i = best["route_index"] if best else 0
route = routes[route_i]
car = CARS[base["params"]["car"]]
params = base["params"]

if st.session_state.get("message"):
    st.warning(st.session_state.message)

source = "Open Charge Map" if route["charger_source"] == "live" else "backup list"
hills = "flat (elevation unavailable)" if route.get("flat_road") else "with hills"
traffic_note = (f"live traffic +{route['traffic']['delay_min']:.0f} min" if route.get("traffic")
                else "no live traffic data")
st.caption(f"{params['car']} · {trip['from']} → {trip['to']} · {len(routes)} road(s) checked · "
           f"this road {route['km']:.0f} km {hills} · {trip['temp']:.0f} °C · {traffic_note} · "
           f"{len(route['chargers'])} fast chargers known ({source})")

# ---------------- Headline numbers ----------------
if best is None:
    st.error("No road has enough known chargers for this car. See \"Why no plan\" below: the trip "
             "forecast shows where the battery would run out.", icon=":material/ev_station:")
else:
    r = best["risk"]
    c1, c2, c3 = st.columns(3)
    with c1.container(border=True):
        st.metric(":material/timer: Race time (typical)", fmt_hours(r["typical"]))
    with c2.container(border=True):
        st.metric(":material/battery_charging_full: Battery stays above 10%", fmt_pct(r["p_safe"]))
        st.progress(r["p_safe"])
    with c3.container(border=True):
        st.metric(":material/speed: Likely time range", f"{fmt_hours(r['fast'])} – {fmt_hours(r['slow'])}")

# ---------------- Trip forecast ----------------
st.subheader(":material/query_stats: Trip forecast")
fc = forecast_summary(route, best, params, car, trip["temp"])
f1, f2, f3, f4 = st.columns(4)
f1.metric("Range on your start charge", f"{fc['start_range_km']:.0f} km",
          help=f"From {params['start_soc'] * 100:.0f}% down to 10% at {params['speed']} km/h, flat road.")
f2.metric("Energy for the trip", f"{fc['energy_kwh']:.0f} kWh",
          help=f"Your battery holds {car['battery_kwh']} kWh. Includes hills, temperature and traffic.")
f3.metric("Average use", f"{fc['use_per_100']:.1f} kWh/100 km")
f4.metric("Driving / charging", f"{fmt_hours(fc['drive_hours'])} / {fmt_hours(fc['charge_hours'])}",
          help="Planned, without random queues.")
if fc["runs_out_km"]:
    st.caption(f"Without charging, the battery would reach 10% at about km {fc['runs_out_km']:.0f} "
               f"of {route['km']:.0f}.")
else:
    st.caption("You can reach the finish without charging.")
st.dataframe(
    pd.DataFrame(checkpoints(route, best, params, car, trip["temp"])), hide_index=True,
    column_config={"Battery": st.column_config.ProgressColumn("Battery", format="%.0f%%", min_value=0, max_value=100)},
)

# ---------------- Track map ----------------
st.subheader(":material/route: Track map")
centre, zoom = start_view([p for rd in routes for p in rd["points"]])
st_folium(build_map(trip, routes, route_i, best, car), height=460, use_container_width=True,
          returned_objects=[], center=centre, zoom=zoom, key=f"map_{trip['from']}_{trip['to']}")
every = route.get("all_chargers") or route["chargers"]
st.caption(f"Your road is coloured by battery level (green above 50%, yellow 20–50%, red below 20%); "
           f"other roads are grey dashes. Dots = {len(every)} known chargers: blue 50 kW+, yellow 25–50 kW, "
           "grey slower. Orange/red bands = live traffic. Click anything for details; the layers button "
           "switches map style.")

# ---------------- Strategy cards ----------------
st.subheader(":material/flag: Pit strategies")
if base["plans"]:
    cols = st.columns(len(base["plans"]))
    for col, plan in zip(cols, base["plans"]):
        with col.container(border=True, height="stretch"):
            st.markdown(f"#### {plan['name']}")
            st.caption(plan["desc"])
            if plan["recommended"]:
                st.badge("Recommended", icon=":material/check:", color="green")
            st.metric("Race time (typical)", fmt_hours(plan["risk"]["typical"]))
            st.write(f"Battery stays above 10%: **{fmt_pct(plan['risk']['p_safe'])}**")
            st.write(f"Arrive with: {plan['result']['arrival_soc'] * 100:.0f}%")
            with st.expander(f"{plan['stop_count']} pit stop{'s' if plan['stop_count'] != 1 else ''}"):
                for i, s in enumerate(plan["result"]["stops"], 1):
                    st.caption(f"Pit {i}: {s['name']} · km {s['at_km']:.0f} · {s['kw']:.0f} kW · "
                               f"arrive {s['arrive_soc'] * 100:.0f}% · charge {s['charge_min']:.0f} min")
                if not plan["stops"]:
                    st.caption("No pit stop: one stint to the flag")
if base["skipped"]:
    st.markdown("**Why no plan**" if not base["plans"] else "**Roads left out**")
    for note in base["skipped"]:
        st.caption(":material/close: " + note)

st.info(explain_plan(best, base["plans"]), title="Why this plan", icon=":material/psychology:")

# ---------------- Battery "tyre wear" ----------------
if base["plans"]:
    st.subheader(":material/battery_horiz_050: Battery \"tyre wear\"")
    rows = []
    for plan in base["plans"]:
        for km, soc, _ in plan["result"]["profile"]:
            rows.append({"km": km, "battery %": soc * 100, "strategy": plan["name"]})
    st.line_chart(pd.DataFrame(rows), x="km", y="battery %", color="strategy")

# ---------------- Team radio ----------------
st.subheader(":material/headset_mic: Team radio")
use_claude = radio.available()
if use_claude:
    st.caption("Ask your race engineer anything about this trip. Answers come from Claude, using this "
               "trip's data; every what-if is calculated by the app's own simulator, never guessed.")
else:
    st.caption("Ask your race engineer a what-if. " + HELP +
               " (Set ANTHROPIC_API_KEY to let Claude answer any trip question.)")
AVATARS = {"user": ":material/sports_motorsports:", "assistant": ":material/headset_mic:"}
for role, text in st.session_state.chat:
    st.chat_message(role, avatar=AVATARS[role]).markdown(text)

question = st.chat_input("Radio the pit wall, e.g. are there any chargers I can stop at?")
if question:
    st.chat_message("user", avatar=AVATARS["user"]).markdown(question)
    if use_claude:
        with st.chat_message("assistant", avatar=AVATARS["assistant"]):
            answer = st.write_stream(radio.ask(
                claude_client(), st.session_state.setdefault("radio_history", []), question,
                trip, routes, base, lambda p: plan_trip_cached(trip, p)))
    else:
        new_params, changes = parse_whatif(question, params)
        if not changes:
            answer = "Sorry, I didn't catch that. " + HELP
        else:
            new = plan_trip_cached(trip, new_params)
            answer = f"If you {', '.join(changes)}: {compare(best, new['best'])}"
            if new["best"]:
                answer += f"\n\nBest plan then: **{new['best']['name']}** ({new['best']['desc']}), {describe_stops(new['best'])}."
                if new["best"]["risk"]["p_safe"] < 0.90:
                    answer += "\n\n⚠️ Box, box: no strategy reaches 90% confidence with that change."
    st.session_state.chat += [("user", question), ("assistant", answer if isinstance(answer, str) else str(answer))]
    st.rerun()

st.divider()
st.caption("Honest note: the energy model is simplified; the random variation in the risk check "
           "(energy ±8%, speed ±5%, temperature ±2 °C, 30% chance of a ~10 min queue) and the +10% "
           "stop-and-go traffic penalty are assumptions, not measured data. Charger data comes from "
           "Open Charge Map and is incomplete in many places.")
