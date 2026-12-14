"""app.py - EV Pit Wall. Run: streamlit run app.py"""
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from car3d import car_3d
from engine import DEFAULT_PARAMS, load_trip, load_trip_cached, plan_trip, read_cached_trip, save_trip
from model import CARS, range_km
from risk import fmt_hours, fmt_pct
from trip_map import build_map, start_view, timeline_rows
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
        car_3d(CAR_NAME, CAR["model"], CAR["battery_kwh"], start_pct / 100)
        st.caption("Gauge and glow show the starting charge. Car model: Kenney Car Kit (CC0).")

if "base" not in st.session_state:
    st.info("Set your route on the left and press **Plan trip**.", icon=":material/flag:")
    st.stop()

base = st.session_state.base
best = base["best"]

if st.session_state.get("message"):
    st.warning(st.session_state.message)

source = "Open Charge Map" if trip["charger_source"] == "live" else "backup list"
road = "flat (elevation unavailable)" if trip.get("flat_road") else "with hills"
st.caption(f"{base['params']['car']} · {trip['from']} → {trip['to']} · {trip['km']:.0f} km {road} · "
           f"{trip['temp']:.0f} °C · {len(trip['chargers'])} fast chargers on route ({source})")

# ---------------- Headline numbers ----------------
if best is None:
    st.error("No strategy keeps the battery above 10% on this route. Try more starting charge or a slower speed.")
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

# ---------------- Track map ----------------
st.subheader(":material/route: Track map")
car = CARS[base["params"]["car"]]
centre, zoom = start_view(trip["points"])
st_folium(build_map(trip, best, car), height=460, use_container_width=True, returned_objects=[],
          center=centre, zoom=zoom, key=f"map_{trip['from']}_{trip['to']}")
every = trip.get("all_chargers") or trip["chargers"]
st.caption(f"Route colour = battery level on the recommended plan (green above 50%, yellow 20–50%, red below 20%). "
           f"Dots = {len(every)} chargers near the road: blue 50 kW+, yellow 25–50 kW, grey slower. "
           "Click any charger for details; switch map style with the layers button.")

if best:
    st.markdown("**Race timeline** (recommended plan, no queues)")
    st.dataframe(
        pd.DataFrame(timeline_rows(trip, best)), hide_index=True,
        column_config={
            "Battery in": st.column_config.ProgressColumn("Battery in", format="%.0f%%", min_value=0, max_value=100),
            "Battery out": st.column_config.ProgressColumn("Battery out", format="%.0f%%", min_value=0, max_value=100),
        },
    )

# ---------------- Strategy cards ----------------
st.subheader(":material/flag: Pit strategies")
if base["plans"]:
    cols = st.columns(len(base["plans"]))
    for col, plan in zip(cols, base["plans"]):
        with col.container(border=True, height="stretch"):
            st.markdown(f"#### {plan['name']} · {plan['stop_count']}-stop")
            if plan["recommended"]:
                st.badge("Recommended", icon=":material/check:", color="green")
            for i, s in enumerate(plan["stops"], 1):
                st.caption(f"Pit {i}: {s['name']} · km {s['at_km']:.0f} · {s['kw']:.0f} kW")
            if not plan["stops"]:
                st.caption("No pit stop: one stint to the flag")
            st.metric("Race time (typical)", fmt_hours(plan["risk"]["typical"]))
            st.write(f"Battery stays above 10%: **{fmt_pct(plan['risk']['p_safe'])}**")
            st.write(f"Arrive with: {plan['result']['arrival_soc'] * 100:.0f}%")
for note in base["skipped"]:
    st.caption(":material/close: " + note)

st.info(explain_plan(best, base["plans"]), title="Why this plan", icon=":material/psychology:")

# ---------------- Battery "tyre wear" ----------------
if base["plans"]:
    st.subheader(":material/battery_horiz_050: Battery \"tyre wear\"")
    rows = []
    for plan in base["plans"]:
        for km, soc in plan["result"]["profile"]:
            rows.append({"km": km, "battery %": soc * 100, "strategy": plan["name"]})
    st.line_chart(pd.DataFrame(rows), x="km", y="battery %", color="strategy")

# ---------------- Team radio ----------------
st.subheader(":material/headset_mic: Team radio")
st.caption("Ask your race engineer a what-if. The base plan stays the same; each answer is compared with it. " + HELP)
AVATARS = {"user": ":material/sports_motorsports:", "assistant": ":material/headset_mic:"}
for role, text in st.session_state.chat:
    st.chat_message(role, avatar=AVATARS[role]).markdown(text)

question = st.chat_input("Radio the pit wall, e.g. what if I drive 10 km/h faster?")
if question:
    new_params, changes = parse_whatif(question, base["params"])
    if not changes:
        answer = "Sorry, I didn't catch that. " + HELP
    else:
        new = plan_trip_cached(trip, new_params)
        answer = f"If you {', '.join(changes)}: {compare(best, new['best'])}"
        if new["best"]:
            answer += f"\n\nBest plan then: **{new['best']['name']}**, {describe_stops(new['best'])}."
            if new["best"]["risk"]["p_safe"] < 0.90:
                answer += "\n\n⚠️ Box, box: no strategy reaches 90% confidence with that change."
    st.session_state.chat += [("user", question), ("assistant", answer)]
    st.rerun()

st.divider()
st.caption("Honest note: the energy model is simplified, and the random variation used in the risk check "
           "(energy ±8%, speed ±5%, temperature ±2 °C, 30% chance of a ~10 min queue) is an assumption, "
           "not measured data.")
